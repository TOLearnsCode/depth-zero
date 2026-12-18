"""Transcript formatting shared by the live pipeline and post-service transcription.

A transcript is a list of Segment(start, end, text), times in seconds from the start
of the service / recording. From it we produce:
  * plain text in paragraphs with [MM:SS] markers and inline scripture tags
  * SRT and WebVTT subtitles (short cues, ~2 lines each)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable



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
            paragraph_seconds: float = 60.0, timestamps: bool = True,
            title: str | None = None) -> str:
    """Paragraphs of roughly `paragraph_seconds`, broken at sentence ends, each
    starting with [MM:SS]. Scripture markers are inserted as [John 3:16] after the
    segment in which they were detected."""
    segs = [s for s in segments if s.text.strip()]
    pending = sorted(markers, key=lambda m: m.t)
    paras: list[str] = []
    cur: list[str] = []
    para_start: float | None = None

    def flush():
        nonlocal cur, para_start
        if cur:
            body = " ".join(cur)
            paras.append(f"[{fmt_elapsed(para_start)}] {body}" if timestamps else body)
        cur, para_start = [], None

    prev_end = None
    for s in segs:
        if prev_end is not None and s.start - prev_end > 10:  # long pause: new paragraph
            flush()
        prev_end = s.end
        if para_start is None:
            para_start = s.start
        cur.append(s.text.strip())
        tags = []
        while pending and pending[0].t <= s.end + 0.5:
            ref = pending.pop(0).reference
            if ref not in tags:
                tags.append(ref)
        if tags:
            cur.append(" ".join(f"[{r}]" for r in tags))
        if s.end - para_start >= paragraph_seconds and re.search(r"[.?!][\"')\]]?$", s.text.strip()):
            flush()
        elif s.end - para_start >= paragraph_seconds * 2:
            flush()
    flush()
    head = f"{title}\n\n" if title else ""
    return head + "\n\n".join(paras) + ("\n" if paras else "")
