"""Spot explicit scripture references in transcribed speech.

Handles written forms Whisper tends to produce ("John 3:16", "Romans 8:28-30") and
spoken forms ("turn with me to first Corinthians chapter thirteen verse four",
"John three sixteen", "Psalm one hundred and nineteen"). Also remembers the last
book/chapter so a later "verse twelve" or "look at verse 5" resolves.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .books import _TENS, _UNITS, ALIAS_TO_BOOK, Book, book_pattern


@dataclass(frozen=True)
class Reference:
    book: Book
    chapter: int
    verse_start: int | None = None
    verse_end: int | None = None
    confidence: float = 0.95
    matched_text: str = ""

    @property
    def label(self) -> str:
        s = f"{self.book.name} {self.chapter}"
        if self.verse_start:
            s += f":{self.verse_start}"
            if self.verse_end and self.verse_end != self.verse_start:
                s += f"-{self.verse_end}"
        return s


# ------------------------------------------------------------- normalisation

def _numberise(text: str) -> str:
    """Turn spoken number words into digits, keeping separate numbers separate.

    'three sixteen' -> '3 16'; 'twenty three' -> '23';
    'one hundred and nineteen' -> '119'; 'one nineteen' -> '1 19'.
    """
    toks = text.split()
    out: list[str] = []
    i = 0

    def unit(t: str) -> int | None:
        return _UNITS.get(t) if t not in ("oh", "zero") else None

    while i < len(toks):
        t = toks[i]
        if t in _TENS:
            n = _TENS[t]
            if i + 1 < len(toks) and (u := unit(toks[i + 1])) is not None and 1 <= u <= 9:
                n += u
                i += 1
            out.append(str(n))
            i += 1
            continue
        u = unit(t)
        if u is not None:
            n = u
            # "one oh five" -> 105
            if (
                1 <= u <= 9 and i + 2 < len(toks) and toks[i + 1] == "oh"
                and (u2 := unit(toks[i + 2])) is not None and 1 <= u2 <= 9
            ):
                out.append(str(u * 100 + u2))
                i += 3
                continue
            if i + 1 < len(toks) and toks[i + 1] == "hundred":
                n *= 100
                i += 2
                if i < len(toks) and toks[i] == "and" and i + 1 < len(toks) and (
                    toks[i + 1] in _TENS or unit(toks[i + 1]) is not None
                ):
                    i += 1
                if i < len(toks) and toks[i] in _TENS:
                    n += _TENS[toks[i]]
                    i += 1
                    if i < len(toks) and (u2 := unit(toks[i])) is not None and 1 <= u2 <= 9:
                        n += u2
                        i += 1
                elif i < len(toks) and (u2 := unit(toks[i])) is not None:
                    n += u2
                    i += 1
                out.append(str(n))
                continue
            out.append(str(n))
            i += 1
            continue
        out.append(t)
        i += 1
    return " ".join(out)


def normalise(text: str) -> str:
    t = text.lower()
    t = re.sub(r"(\d)\s*:\s*(\d)", r"\1:\2", t)
    t = re.sub(r"(\d)\s*[-–—]\s*(\d)", r"\1 to \2", t)
    t = re.sub(r"[^\w:\s]", " ", t)
    t = t.replace("_", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return _numberise(t)


# ------------------------------------------------------------------ patterns

_BOOK = book_pattern()
_RANGE = r"(?:\s+(?:to|through|thru|and)\s+(?:verse\s+)?(?P<ve>\d{1,3}))?"
_REF_RE = re.compile(
    rf"\b(?P<book>{_BOOK})\s+(?:chapter\s+)?(?P<ch>\d{{1,3}})"
    rf"(?:(?::|\s+(?:verses?|v|vs)\s+|\s+)(?P<v>\d{{1,3}}){_RANGE})?\b"
)
_VERSE_ONLY_RE = re.compile(rf"\b(?:verses?)\s+(?P<v>\d{{1,3}}){_RANGE}\b")
_CHAPTER_ONLY_RE = re.compile(rf"\bchapter\s+(?P<ch>\d{{1,3}})(?:\s+(?:verses?|v)\s+(?P<v>\d{{1,3}}){_RANGE})?\b")


class ReferenceSpotter:
    """Stateful: remembers the last book and chapter for 'verse 12' follow-ups."""

    def __init__(self) -> None:
        self.last_book: Book | None = None
        self.last_chapter: int | None = None

    def reset(self) -> None:
        self.last_book = self.last_chapter = None

    def find(self, text: str, context: str = "") -> list[Reference]:
        """Find references in `text`. `context` is earlier speech (already seen):
        it is used so a reference split across two chunks is recognised, but a
        reference lying entirely inside `context` is not returned again."""
        boundary = len(normalise(context)) if context else 0
        norm = normalise(f"{context} {text}" if context else text)
        # Collect matches of all three kinds, then walk them in order of position so
        # "verse 12" binds to whichever book/chapter was named *before* it.
        found: list[tuple[int, int, int, re.Match]] = []  # start, end, kind, match
        for kind, rx in enumerate((_REF_RE, _CHAPTER_ONLY_RE, _VERSE_ONLY_RE)):
            for m in rx.finditer(norm):
                found.append((m.start(), m.end(), kind, m))
        found.sort(key=lambda f: (f[0], f[2]))

        refs: list[Reference] = []
        covered_until = -1
        for start, end, kind, m in found:
            if start < covered_until:
                continue
            ref = self._resolve(kind, m, norm)
            if ref and end <= boundary:
                covered_until = end  # seen before; state updated, don't re-emit
                continue
            if ref:
                refs.append(ref)
                covered_until = end
        return refs

    def _resolve(self, kind: int, m: re.Match, norm: str) -> Reference | None:
        v = int(m.group("v")) if m.group("v") else None
        ve = int(m.group("ve")) if m.group("ve") else v
        if v is not None and ve is not None and ve < v:
            ve = v

        if kind == 0:  # Book chapter[:verse]
            book = ALIAS_TO_BOOK[re.sub(r"\s+", " ", m.group("book"))]
            ch = int(m.group("ch"))
            if not 1 <= ch <= book.chapters:
                return None
            if v is None:
                conf = 0.80  # chapter only: "turn to John 3"
            else:
                sep = norm[m.end("ch"): m.start("v")]
                conf = 0.99 if (":" in sep or "verse" in sep) else 0.92
            self.last_book, self.last_chapter = book, ch
            return Reference(book, ch, v, ve, conf, m.group(0))

        if kind == 1:  # "chapter 5 [verse 3]" with remembered book
            if not self.last_book:
                return None
            ch = int(m.group("ch"))
            if not 1 <= ch <= self.last_book.chapters:
                return None
            self.last_chapter = ch
            return Reference(self.last_book, ch, v, ve, 0.85 if v else 0.70, m.group(0))

        # "verse 12" with remembered book + chapter
        if not (self.last_book and self.last_chapter):
            return None
        return Reference(self.last_book, self.last_chapter, v, ve, 0.80, m.group(0))
