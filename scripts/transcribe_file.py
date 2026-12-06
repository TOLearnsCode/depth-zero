"""Run a service recording through the same windowing + Whisper + overlap merge as
the live pipeline, and save the transcript as JSONL ({"t": seconds, "text": new words}).

    python scripts/transcribe_file.py recordings/2026-11-29.m4a
    -> recordings/2026-11-29.transcript.jsonl

The transcript can then be scored repeatedly with evaluate.py without re-running
Whisper.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.audio import file_windows, rms  # noqa: E402
from app.config import settings  # noqa: E402
from app.transcribe import MLXWhisperTranscriber, merge_overlap  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    out = args.out or args.audio.with_suffix(".transcript.jsonl")

    tr = MLXWhisperTranscriber(settings.whisper_model, settings.whisper_language)
    prev: list[str] = []
    history: list[str] = []
    with out.open("w") as f:
        for t, window in file_windows(str(args.audio), settings.sample_rate,
                                      settings.window_seconds, settings.hop_seconds):
            if rms(window) < settings.silence_rms:
                continue
            words = tr.transcribe(window, prompt=" ".join(history[-30:])).split()
            new = merge_overlap(prev, words)
            prev = (prev + new)[-60:]
            if new:
                history.extend(new)
                f.write(json.dumps({"t": round(t, 2), "text": " ".join(new)}) + "\n")
                print(f"[{t:7.1f}] {' '.join(new)}")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
