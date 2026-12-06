"""Transcribe a service recording after the fact.

Default (full) mode runs Whisper once over the whole file — best accuracy and
punctuation — then finds the scriptures in the transcript. Writes, next to the audio:

    <name>.txt               paragraphs with [MM:SS] markers and [John 3:16] tags
    <name>.plain.txt         the same without timestamps or tags
    <name>.srt / .vtt        subtitles (YouTube, Vimeo, Facebook, ProPresenter...)
    <name>.scriptures.txt    "MM:SS Reference" lines (YouTube chapters / notes)
    <name>.scriptures.csv    every scripture with times and confidence
    <name>.transcript.jsonl  input for scripts/evaluate.py

    python scripts/transcribe_file.py recordings/2026-11-29.m4a [--semantic]

--live-sim instead reproduces the live pipeline exactly (6 s overlapping windows),
which is what you want when tuning thresholds with evaluate.py.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.transcript import fmt_elapsed  # noqa: E402


def build_detector(semantic: bool):
    from app.bible import Bible
    from app.detector import Detector
    from app.quotes import QuoteMatcher

    bible = Bible(settings.db_path)
    sem = None
    if semantic:
        from app.semantic import SemanticMatcher
        sem = SemanticMatcher.from_settings(bible, settings)
    return Detector(bible, QuoteMatcher(bible, settings.quote_min_score, settings.quote_min_words),
                    sem, suggest_threshold=settings.auto_suggest_threshold,
                    cooldown=settings.suggestion_cooldown_seconds)


def full(audio: Path, out_base: Path, semantic: bool, title: str | None) -> None:
    from app.offline import find_scriptures, transcribe_full, write_outputs

    t0 = time.time()
    print(f"Transcribing {audio} with {settings.whisper_model} (whole file)…")
    segments = transcribe_full(audio, settings.whisper_model, settings.whisper_language,
                               settings.whisper_prompt)
    dur = segments[-1].end if segments else 0
    print(f"  {len(segments)} segments, {fmt_elapsed(dur)} of audio in {time.time() - t0:.0f}s")
    log = find_scriptures(segments, build_detector(semantic))
    for p in write_outputs(log, out_base, title=title or audio.stem):
        print(f"  wrote {p}")
    print("\nScriptures:\n" + (log.to_chapters() or "  (none found)"))


def live_sim(audio: Path, out: Path) -> None:
    from app.audio import file_windows, rms
    from app.transcribe import MLXWhisperTranscriber, merge_overlap

    tr = MLXWhisperTranscriber(settings.whisper_model, settings.whisper_language)
    prev: list[str] = []
    history: list[str] = []
    with out.open("w") as f:
        for t, window in file_windows(str(audio), settings.sample_rate,
                                      settings.window_seconds, settings.hop_seconds):
            if rms(window) < settings.silence_rms:
                continue
            prompt = f"{settings.whisper_prompt} {' '.join(history[-30:])}".strip()
            words = tr.transcribe(window, prompt=prompt).split()
            new = merge_overlap(prev, words)
            prev = (prev + new)[-60:]
            if new:
                history.extend(new)
                f.write(json.dumps({"t": round(t, 2), "text": " ".join(new)}) + "\n")
                print(f"[{fmt_elapsed(t)}] {' '.join(new)}")
    print(f"Wrote {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", type=Path)
    ap.add_argument("--out", type=Path, help="output path without extension (default: next to audio)")
    ap.add_argument("--semantic", action="store_true", help="also detect paraphrased scriptures")
    ap.add_argument("--title", help="heading for the text transcript")
    ap.add_argument("--live-sim", action="store_true",
                    help="reproduce the live 6 s window pipeline (for evaluate.py)")
    args = ap.parse_args()
    base = args.out or args.audio.with_suffix("")
    if args.live_sim:
        live_sim(args.audio, base.parent / (base.name + ".live.transcript.jsonl"))
    else:
        full(args.audio, base, args.semantic, args.title)


if __name__ == "__main__":
    main()
