"""Combine reference spotting, quote matching and paraphrase matching into ranked,
de-duplicated suggestions with a single confidence score."""
from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass, field

from .bible import Bible, Verse
from .quotes import QuoteMatcher
from .references import Reference, ReferenceSpotter

AGREEMENT_BONUS = 0.05  # per extra signal pointing at the same verse
CHAPTER_CONTEXT_BONUS = 0.10  # quote/paraphrase inside the chapter just announced


@dataclass
class Suggestion:
    key: str  # e.g. "43003016" or "43003016-43003018" or "ch:43003"
    reference: str  # "John 3:16"
    text: str
    confidence: float
    sources: list[str]  # reference | quote | paraphrase
    book: int
    chapter: int
    verse_start: int
    verse_end: int
    trigger: str = ""  # the speech that caused it
    chapter_only: bool = False
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


def _from_verses(verses: list[Verse], conf: float, source: str, trigger: str,
                 label: str | None = None, chapter_only: bool = False) -> Suggestion:
    first, last = verses[0], verses[-1]
    ref = label or (first.reference if first.id == last.id else f"{first.reference}-{last.verse}")
    key = f"ch:{first.book}:{first.chapter}" if chapter_only else (
        str(first.id) if first.id == last.id else f"{first.id}-{last.id}")
    return Suggestion(
        key=key, reference=ref, text=" ".join(v.text for v in verses),
        confidence=round(min(1.0, conf), 3), sources=[source], book=first.book,
        chapter=first.chapter, verse_start=first.verse, verse_end=last.verse,
        trigger=trigger, chapter_only=chapter_only,
    )


class Detector:
    def __init__(self, bible: Bible, quotes: QuoteMatcher | None = None, semantic=None,
                 *, suggest_threshold: float = 0.6, cooldown: float = 20.0,
                 quote_context_words: int = 40, reference_context_words: int = 14,
                 semantic_context_words: int = 25, semantic_top_k: int = 5,
                 semantic_min_margin: float = 0.0):
        self.bible = bible
        self.quotes = quotes or QuoteMatcher(bible)
        self.semantic = semantic
        self.spotter = ReferenceSpotter()
        self.suggest_threshold = suggest_threshold
        self.cooldown = cooldown
        self.quote_context_words = quote_context_words
        self.semantic_top_k = semantic_top_k
        self.semantic_min_margin = semantic_min_margin
        self.reference_context_words = reference_context_words
        self.semantic_context_words = semantic_context_words
        self.recent_words: deque[str] = deque(maxlen=quote_context_words)
        self._last_emitted: dict[str, tuple[float, float]] = {}  # key -> (time, conf)
        self._context_chapter: tuple[int, int, float] | None = None  # book, chapter, when

    @classmethod
    def from_settings(cls, bible: Bible, s, semantic=None, *,
                      suggest_threshold: float | None = None) -> "Detector":
        """The detector as configured in app/config.py. One place, so the server,
        transcribe_file.py and evaluate.py always detect the same way."""
        return cls(bible, QuoteMatcher(bible, s.quote_min_score, s.quote_min_words), semantic,
                   suggest_threshold=(s.auto_suggest_threshold if suggest_threshold is None
                                      else suggest_threshold),
                   cooldown=s.suggestion_cooldown_seconds, semantic_top_k=s.semantic_top_k,
                   semantic_min_margin=s.semantic_min_margin)

    def fresh(self) -> "Detector":
        """A new detector with the same Bible/matchers/settings and empty state (for
        the post-service pass, so it doesn't disturb the live one)."""
        return Detector(self.bible, self.quotes, self.semantic,
                        suggest_threshold=self.suggest_threshold, cooldown=self.cooldown,
                        quote_context_words=self.quote_context_words,
                        reference_context_words=self.reference_context_words,
                        semantic_context_words=self.semantic_context_words,
                        semantic_top_k=self.semantic_top_k,
                        semantic_min_margin=self.semantic_min_margin)

    def reset(self) -> None:
        self.spotter.reset()
        self.recent_words.clear()
        self._last_emitted.clear()
        self._context_chapter = None

    # ------------------------------------------------------------------ signals

    def _reference_suggestions(self, text: str, context: str, now: float) -> list[Suggestion]:
        out = []
        for r in self.spotter.find(text, context):
            self._context_chapter = (r.book.id, r.chapter, now)
            if r.verse_start is None:
                verses = self.bible.chapter(r.book.id, r.chapter)[:1]
                if verses:
                    out.append(_from_verses(verses, r.confidence, "reference", r.matched_text,
                                            label=f"{r.book.name} {r.chapter}", chapter_only=True))
                continue
            verses = self.bible.passage(r.book.id, r.chapter, r.verse_start, r.verse_end)
            if not verses:  # verse number past end of chapter: probably mis-heard
                continue
            out.append(_from_verses(verses, r.confidence, "reference", r.matched_text,
                                    label=r.label if len(verses) > 1 else None))
        return out

    def _in_context_chapter(self, v: Verse, now: float) -> bool:
        c = self._context_chapter
        return bool(c and c[0] == v.book and c[1] == v.chapter and now - c[2] < 300)

    def _quote_suggestions(self, now: float) -> list[Suggestion]:
        text = " ".join(self.recent_words)
        out = []
        for m in self.quotes.match(text):
            conf = m.confidence + (CHAPTER_CONTEXT_BONUS if self._in_context_chapter(m.verse, now) else 0)
            out.append(_from_verses([m.verse], conf, "quote", text[-200:]))
        return out

    def _semantic_suggestions(self, text: str, now: float) -> list[Suggestion]:
        if not self.semantic:
            return []
        # Only the best verse, and only when it stands clearly ahead of the next one. Generic
        # church talk ("praise the Lord, give thanks") is about as close to a dozen psalms at
        # once; a real paraphrase of one verse is much closer to that verse than to any other.
        matches = self.semantic.match(text, k=max(2, self.semantic_top_k))
        if not matches:
            return []
        best = matches[0]
        runner_up = matches[1].similarity if len(matches) > 1 else 0.0
        if best.similarity - runner_up < self.semantic_min_margin:
            return []
        conf = best.confidence + (CHAPTER_CONTEXT_BONUS if self._in_context_chapter(best.verse, now) else 0)
        return [_from_verses([best.verse], conf, "paraphrase", text)]

    # --------------------------------------------------------------------- main

    def feed(self, text: str, now: float | None = None) -> list[Suggestion]:
        """Feed *new* transcribed words (already de-duplicated against the previous
        window); return new suggestions above threshold.

        Each signal looks at a tail of the running transcript so a reference or quote
        split across two windows is still seen whole. Repeats are suppressed by the
        cooldown.
        """
        now = time.time() if now is None else now
        text = text.strip()
        if not text:
            return []
        new_words = text.split()
        self.recent_words.extend(new_words)
        words = list(self.recent_words)
        ref_context = " ".join(words[-(self.reference_context_words + len(new_words)):-len(new_words)])
        sem_text = " ".join(words[-self.semantic_context_words:])

        merged: dict[str, Suggestion] = {}
        for s in (
            self._reference_suggestions(text, ref_context, now)
            + self._quote_suggestions(now)
            + self._semantic_suggestions(sem_text, now)
        ):
            if s.key in merged:
                m = merged[s.key]
                if s.sources[0] not in m.sources:
                    m.sources.append(s.sources[0])
                    m.confidence = max(m.confidence, s.confidence)
                    m.confidence = round(min(1.0, m.confidence + AGREEMENT_BONUS), 3)
                else:
                    m.confidence = max(m.confidence, s.confidence)
            else:
                merged[s.key] = s

        # A single-verse hit also confirms a passage reference that contains it.
        for s in merged.values():
            if "-" in s.key and "reference" in s.sources:
                for o in merged.values():
                    if o is not s and "-" not in o.key and not o.chapter_only and \
                            o.book == s.book and o.chapter == s.chapter and \
                            s.verse_start <= o.verse_start <= s.verse_end:
                        s.confidence = round(min(1.0, s.confidence + AGREEMENT_BONUS), 3)

        results = []
        for s in sorted(merged.values(), key=lambda x: x.confidence, reverse=True):
            if s.confidence < self.suggest_threshold:
                continue
            last = self._last_emitted.get(s.key)
            if last and now - last[0] < self.cooldown and s.confidence <= last[1] + 0.05:
                continue
            self._last_emitted[s.key] = (now, s.confidence)
            results.append(s)
        return results

    def lookup(self, book: int, chapter: int, start: int, end: int | None = None) -> Suggestion | None:
        """Manual lookup for the operator panel."""
        verses = self.bible.passage(book, chapter, start, end)
        if not verses:
            return None
        return _from_verses(verses, 1.0, "manual", "")

    def parse_manual(self, text: str) -> Suggestion | None:
        """Operator types 'John 3:16' or 'rom 8 28-30'."""
        refs: list[Reference] = ReferenceSpotter().find(text)
        if not refs:
            return None
        r = refs[0]
        return self.lookup(r.book.id, r.chapter, r.verse_start or 1, r.verse_end)
