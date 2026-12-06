"""Score the detector on labelled service transcripts and sweep the threshold.

Inputs, per service:
  * a transcript JSONL from `transcribe_file.py --live-sim` ({"t": seconds, "text": "..."})
  * a labels CSV with the verses that *should* have been shown:
        time_seconds,reference
        754,John 3:16
        1210,Romans 8:28-30
    (time = roughly when the preacher started reading/quoting it)

    python scripts/evaluate.py recordings/a.transcript.jsonl recordings/a.labels.csv \
                               [more pairs...] [--semantic] [--window 30]

A suggestion is a hit if it overlaps a labelled passage (same book/chapter, verse
ranges intersect) and appears within --window seconds after the label time (or 5 s
before). Reports precision / recall / F1 / median latency per threshold and the
threshold that maximises F1. Put the winner in .env as SCRIPTURE_AUTO_SUGGEST_THRESHOLD.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.bible import Bible  # noqa: E402
from app.config import settings  # noqa: E402
from app.detector import Detector  # noqa: E402
from app.quotes import QuoteMatcher  # noqa: E402
from app.references import ReferenceSpotter  # noqa: E402


@dataclass
class Label:
    t: float
    book: int
    chapter: int
    start: int
    end: int
    text: str


def load_labels(path: Path) -> list[Label]:
    out = []
    with path.open() as f:
        for row in csv.DictReader(f):
            refs = ReferenceSpotter().find(row["reference"])
            if not refs or refs[0].verse_start is None:
                raise SystemExit(f"Can't parse label reference: {row['reference']!r}")
            r = refs[0]
            out.append(Label(float(row["time_seconds"]), r.book.id, r.chapter,
                             r.verse_start, r.verse_end or r.verse_start, row["reference"]))
    return out


def load_transcript(path: Path) -> list[tuple[float, str]]:
    return [(d["t"], d["text"]) for d in map(json.loads, path.read_text().splitlines()) if d]


def run(detector: Detector, transcript: list[tuple[float, str]]) -> list[tuple[float, dict]]:
    detector.reset()
    hits = []
    for t, text in transcript:
        for s in detector.feed(text, now=t):
            hits.append((t, s.to_dict()))
    return hits


def overlaps(s: dict, lab: Label) -> bool:
    return (s["book"] == lab.book and s["chapter"] == lab.chapter and not s["chapter_only"]
            and s["verse_start"] <= lab.end and lab.start <= s["verse_end"])


def score(hits, labels, threshold, window):
    kept = [(t, s) for t, s in hits if s["confidence"] >= threshold and not s["chapter_only"]]
    tp_sugg = 0
    found: dict[int, float] = {}
    for t, s in kept:
        match = None
        for i, lab in enumerate(labels):
            if overlaps(s, lab) and lab.t - 5 <= t <= lab.t + window:
                match = i
                break
        if match is not None:
            tp_sugg += 1
            found.setdefault(match, t - labels[match].t)
    precision = tp_sugg / len(kept) if kept else 1.0
    recall = len(found) / len(labels) if labels else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    latency = statistics.median(found.values()) if found else float("nan")
    misses = [lab.text for i, lab in enumerate(labels) if i not in found]
    return precision, recall, f1, latency, len(kept), misses


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", type=Path, help="transcript.jsonl labels.csv pairs")
    ap.add_argument("--semantic", action="store_true", help="include paraphrase matching")
    ap.add_argument("--window", type=float, default=30.0)
    args = ap.parse_args()
    if len(args.files) % 2:
        raise SystemExit("Pass transcript/labels in pairs")

    bible = Bible(settings.db_path)
    semantic = None
    if args.semantic:
        from app.semantic import SemanticMatcher
        semantic = SemanticMatcher.from_settings(bible, settings)
    det = Detector(bible, QuoteMatcher(bible, settings.quote_min_score, settings.quote_min_words),
                   semantic, suggest_threshold=0.0, cooldown=settings.suggestion_cooldown_seconds)

    all_hits, all_labels = [], []
    offset = 0.0
    for tr_path, lab_path in zip(args.files[::2], args.files[1::2]):
        transcript, labels = load_transcript(tr_path), load_labels(lab_path)
        hits = run(det, transcript)
        # shift each service onto its own time range so they can be pooled
        all_hits += [(t + offset, s) for t, s in hits]
        for lab in labels:
            lab.t += offset
        all_labels += labels
        offset += (transcript[-1][0] if transcript else 0) + 3600

    print(f"{len(all_labels)} labelled verses, {len(all_hits)} raw suggestions\n")
    print(f"{'thresh':>6} {'prec':>6} {'recall':>6} {'F1':>6} {'latency':>8} {'shown':>6}")
    best = None
    for i in range(30, 100, 5):
        th = i / 100
        p, r, f1, lat, n, _ = score(all_hits, all_labels, th, args.window)
        print(f"{th:6.2f} {p:6.2f} {r:6.2f} {f1:6.2f} {lat:7.1f}s {n:6d}")
        if best is None or f1 > best[1]:
            best = (th, f1)
    th = best[0]
    *_, misses = score(all_hits, all_labels, th, args.window)
    print(f"\nBest F1 at threshold {th:.2f}  ->  SCRIPTURE_AUTO_SUGGEST_THRESHOLD={th:.2f}")
    if misses:
        print("Missed at that threshold:", ", ".join(misses))


if __name__ == "__main__":
    main()
