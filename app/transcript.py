"""Transcript formatting shared by the live pipeline and post-service transcription.

A transcript is a list of Segment(start, end, text), times in seconds from the start
of the service / recording. From it we produce:
  * plain text in paragraphs with [MM:SS] markers and inline scripture tags
  * SRT and WebVTT subtitles (short cues, ~2 lines each)
"""
from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from typing import Iterable

WIDTH = 78  # characters to a line in the text files
QUOTE_MIN_CONFIDENCE = 0.72  # default of settings.document_quote_min_confidence


def fmt_elapsed(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


@dataclass
class Segment:
    start: float
    end: float
    text: str

    def to_dict(self) -> dict:
        return {"start": round(self.start, 2), "end": round(self.end, 2), "text": self.text}


@dataclass
class Marker:
    """A scripture mention to tag inline in the text transcript. The service document
    uses the rest: only `confident` ones appear, with their verse `text` listed at the
    end of the part. Plain Marker(t, reference) counts as confident, with no text."""
    t: float
    reference: str
    text: str = ""
    confident: bool = True  # said aloud, quoted or sent live (not a paraphrase guess)
    chapter_only: bool = False
    book: int = 0
    chapter: int = 0
    # how it was found; all empty in files saved before these were carried through
    sources: list[str] = field(default_factory=list)  # reference | quote | paraphrase | manual
    confidence: float = 1.0
    live: bool = False  # sent to the screen


def is_sure(m: Marker, quote_min: float = QUOTE_MIN_CONFIDENCE) -> bool:
    """Fit to print as certain: not a paraphrase guess, nor only a weak likeness to a verse."""
    if not m.confident:
        return False
    return m.live or set(m.sources) != {"quote"} or m.confidence >= quote_min


# -------------------------------------------------------------------- reading layout

PARA_MIN, PARA_AIM, PARA_MAX = 60, 95, 130  # words
LONG_PAUSE = 8.0  # seconds: a paragraph should not run across a silence like this
BREAK_PAUSE = 30.0  # ... and never across one like this, however short that leaves it
_END = re.compile(r"[.?!…][\"'”’)\]]*$")
_ABBREVIATION = re.compile(r"^(mr|mrs|ms|dr|st|bro|sis|rev|vs|pr|pst)\.$", re.I)


@dataclass
class Sentence:
    text: str
    start: float
    end: float
    pause: float = 0.0  # silence before it
    last: float = 0.0  # when its last word starts

    @property
    def words(self) -> int:
        return len(self.text.split())


def sentences(segments: Iterable[Segment]) -> list[Sentence]:
    """The words regrouped into sentences. Word times inside a segment are spread evenly.
    Only a sentence longer than a whole paragraph is cut, at a comma or a segment's end."""
    words: list[tuple[str, float, float, float, bool]] = []  # word, start, end, pause, seg end
    prev_end = None
    for s in segments:
        toks = s.text.split()
        if not toks:
            continue
        step = max(0.0, s.end - s.start) / len(toks)
        pause = 0.0 if prev_end is None else max(0.0, s.start - prev_end)
        prev_end = s.end
        words += [(w, s.start + i * step, s.start + (i + 1) * step, pause if i == 0 else 0.0,
                   i == len(toks) - 1) for i, w in enumerate(toks)]

    out: list[Sentence] = []
    cur: list[tuple] = []

    def flush(upto: int | None = None):
        nonlocal cur
        take, cur = cur[:upto], cur[upto:] if upto is not None else []
        if take:
            out.append(Sentence(" ".join(w[0] for w in take), take[0][1], take[-1][2],
                                take[0][3], take[-1][1]))

    for w in words:
        if cur and w[3] >= LONG_PAUSE:
            flush()
        cur.append(w)
        if _END.search(w[0]) and not _ABBREVIATION.match(w[0]):
            flush()
        elif len(cur) >= PARA_MAX:  # no sentence end in sight
            cuts = [i + 1 for i, x in enumerate(cur[:-1])
                    if PARA_MIN // 2 <= i <= PARA_AIM and (x[4] or x[0].endswith((",", ";", ":")))]
            flush(cuts[-1] if cuts else PARA_AIM)
    flush()
    return out


def spoken_at(segments: list[Segment], t: float) -> float:
    """When the last word of the segment being spoken at `t` starts: a scripture found in
    a segment is shown after the sentence that finishes it."""
    for s in reversed(segments):
        if s.start <= t + 0.06 and s.text.split():  # saved times are rounded to 0.1 s
            return s.start + (s.end - s.start) * (1 - 1 / len(s.text.split()))
    return t


def sentence_at(sents: list[Sentence], t: float) -> int:
    i = next((i for i, s in enumerate(sents) if s.last >= t - 0.01), len(sents) - 1)
    while i + 1 < len(sents) and sents[i + 1].last <= t + 0.01:  # several at the same moment
        i += 1
    return i


def paragraphs(sents: list[Sentence], starts: Iterable[float] = ()) -> list[list[Sentence]]:
    """Whole sentences in paragraphs of about 60-130 words, broken at pauses where possible.
    `starts`: times whose sentence should preferably open a paragraph."""
    wanted = {sentence_at(sents, t) for t in starts}
    n = len(sents)
    best: list[float] = [0.0] + [float("inf")] * n
    back = [0] * (n + 1)
    for j in range(1, n + 1):
        words, inside = 0, 0.0  # inside: cost of what a paragraph i..j-1 runs across
        for i in range(j - 1, -1, -1):
            words += sents[i].words
            if i < j - 1 and (words > PARA_MAX * 2 or sents[i + 1].pause >= BREAK_PAUSE):
                break
            if words < PARA_MIN:
                size = 4 + (PARA_MIN - words) / 8 + (20 if words < 20 else 0)
            elif words > PARA_MAX:
                size = 4 + (words - PARA_MAX) / 8
            else:
                size = ((words - PARA_AIM) / 35) ** 2
            # a break is cheaper where the speaker paused
            cut = 1.0 - min(sents[i].pause, 3.0) / 3.0 if i else 0.0
            cost = best[i] + size + cut + inside
            if cost < best[j]:
                best[j], back[j] = cost, i
            inside += (6 if sents[i].pause >= LONG_PAUSE else 0) + (3 if i in wanted else 0)
    out: list[list[Sentence]] = []
    j = n
    while j:
        out.append(sents[back[j]:j])
        j = back[j]
    return out[::-1]


def wrap(text: str, width: int = WIDTH, indent: str = "", first: str | None = None) -> str:
    return textwrap.fill(text, width, initial_indent=indent if first is None else first,
                         subsequent_indent=indent, break_long_words=False,
                         break_on_hyphens=False)


# --------------------------------------------------------------------- subtitles

def make_cues(segments: Iterable[Segment], max_words: int = 14, max_seconds: float = 6.0,
              ) -> list[Segment]:
    """Split/merge segments into subtitle-sized cues. Word times inside a segment are
    interpolated linearly (good enough for captions)."""
    words: list[tuple[float, float, str]] = []
    for s in segments:
        toks = s.text.split()
        if not toks:
            continue
        step = max(0.01, (s.end - s.start) / len(toks))
        words += [(s.start + i * step, s.start + (i + 1) * step, w) for i, w in enumerate(toks)]

    def ends_sentence(w: str) -> bool:
        return bool(re.search(r"[.?!][\"')\]]?$", w))

    cues: list[Segment] = []
    cur: list[tuple[float, float, str]] = []

    def flush():
        nonlocal cur
        if cur:
            cues.append(Segment(cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)))
            cur = []

    for i, w in enumerate(words):
        if cur:
            gap = w[0] - cur[-1][1] > 1.5
            too_long = w[1] - cur[0][0] > max_seconds
            # At the word limit, run on up to 3 words if that finishes the sentence
            # (avoids one-word orphan cues like "God.").
            full = len(cur) >= max_words and not (
                len(cur) < max_words + 3 and any(ends_sentence(x[2]) for x in words[i:i + 3]))
            if gap or too_long or full:
                flush()
        cur.append(w)
        if ends_sentence(w[2]) and len(cur) >= 3:
            flush()
    flush()
    return cues


def _wrap(text: str, width: int = 42) -> str:
    """Break a cue into at most two balanced lines."""
    if len(text) <= width:
        return text
    words = text.split()
    best, best_diff = 1, 10**9
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if abs(len(a) - len(b)) < best_diff:
            best, best_diff = i, abs(len(a) - len(b))
    return " ".join(words[:best]) + "\n" + " ".join(words[best:])


def _ts(seconds: float, sep: str) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(segments: Iterable[Segment]) -> str:
    out = []
    for i, c in enumerate(make_cues(segments), 1):
        out.append(f"{i}\n{_ts(c.start, ',')} --> {_ts(c.end, ',')}\n{_wrap(c.text)}\n")
    return "\n".join(out)


def to_vtt(segments: Iterable[Segment]) -> str:
    out = ["WEBVTT\n"]
    for c in make_cues(segments):
        out.append(f"{_ts(c.start, '.')} --> {_ts(c.end, '.')}\n{_wrap(c.text)}\n")
    return "\n".join(out)


# -------------------------------------------------------------------- plain text

def to_text(segments: Iterable[Segment], markers: Iterable[Marker] = (),
            timestamps: bool = True, title: str | None = None,
            quote_min: float = QUOTE_MIN_CONFIDENCE) -> str:
    """Everything that was said, in paragraphs (with [MM:SS]) wrapped to a readable width.
    Certain scriptures are tagged [John 3:16] after the sentence where they came up."""
    segs = [s for s in segments if s.text.strip()]
    sents = sentences(segs)
    tags: dict[int, list[str]] = {}
    shown: dict[str, float] = {}
    for m in sorted((m for m in markers if is_sure(m, quote_min)), key=lambda m: m.t):
        if not sents or m.t - shown.get(m.reference, -1e9) < 60:
            continue
        shown[m.reference] = m.t
        at = sentence_at(sents, spoken_at(segs, m.t))
        tags.setdefault(at, []).append(f"[{m.reference}]")
    paras, i = [], 0
    for para in paragraphs(sents):
        body = []
        for s in para:
            body += [s.text, *tags.get(i, [])]
            i += 1
        stamp = f"[{fmt_elapsed(para[0].start)}] " if timestamps else ""
        paras.append(wrap(" ".join(body), indent=" " * len(stamp), first=stamp))
    head = f"{title}\n\n" if title else ""
    return head + "\n\n".join(paras) + ("\n" if paras else "")
