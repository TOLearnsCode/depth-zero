"""Run one recording through the after-Stop transcription with different filters, one after
another, and write a report that compares them.

    python scripts/compare_filters.py recording.wav --out /some/folder
    python scripts/compare_filters.py recording.wav --out /some/folder --start 600 --length 900
    ... --variants before,speech-filter --reference corrected.txt

Apple Silicon only (it compares settings of the MLX pass). One run at a time: each variant is
a full transcription. The report never goes in the repository: give it a folder of its own.
Without --reference it shows where the variants DIFFER, not which one is right; with a
hand-corrected text of the same stretch it also gives the word error rate (WER).
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cleanup, offline, speech  # noqa: E402
from app.config import settings  # noqa: E402
from app.transcript import Segment, fmt_elapsed  # noqa: E402

# name -> settings for that run. 'before' is what the app did before the speech filter;
# 'no-carry-over' is the app's default now, and the last two add one more filter to it.
BASE = {"speech_filter": True, "whisper_condition_on_previous": False,
        "whisper_hallucination_silence": 0.0, "whisper_drop_bad_segments": False}
VARIANTS = {
    "before": {"speech_filter": False, "whisper_condition_on_previous": True},
    "speech-filter": {"whisper_condition_on_previous": True},
    "no-carry-over": {},
    "silence-check": {"whisper_hallucination_silence": 2.0},
    "drop-bad": {"whisper_drop_bad_segments": True},
}


@dataclass
class Result:
    name: str
    seconds: float
    segments: list[Segment]
    repeats: int = 0
    scriptures: set[str] = field(default_factory=set)


@dataclass
class Difference:
    time: float
    left: str
    right: str
    size: int


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def timed_words(segments: list[Segment]) -> list[tuple[float, str]]:
    """(estimated time, word): spread evenly across each segment."""
    out = []
    for s in segments:
        toks = words(s.text)
        step = (s.end - s.start) / max(1, len(toks))
        out += [(s.start + (i + 0.5) * step, w) for i, w in enumerate(toks)]
    return out


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = words(reference), words(hypothesis)
    ids = {w: i for i, w in enumerate(dict.fromkeys(ref + hyp))}
    h = np.array([ids[w] for w in hyp], dtype=np.int64)
    ramp = np.arange(len(hyp) + 1)
    row = ramp.copy()
    for i, w in enumerate(ref, 1):
        new = np.empty_like(row)
        new[0] = i
        new[1:] = np.minimum(row[1:] + 1, row[:-1] + (h != ids[w]))
        row = np.minimum.accumulate(new - ramp) + ramp  # insertions
    return float(row[-1]) / max(1, len(ref))


def words_outside(segments: list[Segment], spans: list[tuple[float, float]]) -> int:
    return sum(1 for t, _ in timed_words(segments) if not any(a <= t <= b for a, b in spans))


def runaway_repeats(text: str) -> int:
    """Places where a word or phrase (up to 6 words) comes more than 3 times running."""
    toks = words(text)
    count = i = 0
    while i < len(toks):
        for n in range(1, cleanup.MAX_PHRASE + 1):
            phrase, k = toks[i:i + n], 1
            while len(phrase) == n and toks[i + k * n:i + (k + 1) * n] == phrase:
                k += 1
            if k > cleanup.MAX_REPEATS:
                count, i = count + 1, i + n * k - 1
                break
        i += 1
    return count


def differences(a: list[Segment], b: list[Segment], context: int = 6) -> list[Difference]:
    """Where the two transcripts say different things, biggest first."""
    left, right = timed_words(a), timed_words(b)
    lw, rw = [w for _, w in left], [w for _, w in right]
    ops = [op for op in difflib.SequenceMatcher(None, lw, rw, autojunk=False).get_opcodes()
           if op[0] != "equal"]
    groups: list[list[int]] = []
    for _, i1, i2, j1, j2 in ops:  # join differences only a few words apart
        if groups and i1 - groups[-1][1] <= context:
            groups[-1][1], groups[-1][3] = i2, j2
            groups[-1][4] += max(i2 - i1, j2 - j1)
        else:
            groups.append([i1, i2, j1, j2, max(i2 - i1, j2 - j1)])
    out = []
    for i1, i2, j1, j2, size in groups:
        t = left[min(i1, len(left) - 1)][0] if left else right[j1][0]
        out.append(Difference(t, " ".join(lw[max(0, i1 - context):i2 + context]),
                              " ".join(rw[max(0, j1 - context):j2 + context]), size))
    return sorted(out, key=lambda d: -d.size)


def report(results: list[Result], speech: list[tuple[float, float]], reference: str | None = None,
           offset: float = 0.0, passages: int = 25, title: str = "") -> str:
    out = ["Filter comparison" + (f": {title}" if title else ""), ""]
    if not reference:
        out += ["No hand-corrected text was given, so this shows differences, not accuracy:",
                "listen to the audio at the times below to see which wording is right.", ""]
    head = ["variant", "run time", "words", "words in non-speech", "runaway repeats", "scriptures"]
    if reference:
        head.append("WER")
    rows = [head]
    for r in results:
        row = [r.name, f"{r.seconds:.0f} s", str(len(timed_words(r.segments))),
               str(words_outside(r.segments, speech)), str(r.repeats), str(len(r.scriptures))]
        if reference:
            row.append(f"{100 * word_error_rate(reference, ' '.join(s.text for s in r.segments)):.1f}%")
        rows.append(row)
    widths = [max(len(row[i]) for row in rows) for i in range(len(head))]
    out += ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in rows]
    out += ["", "'words in non-speech' are timed where the voice detector hears nobody speaking "
            "(times are estimates).", "", "Scriptures that are not found by every variant",
            "-----------------------------------------------"]
    every = set.intersection(*[r.scriptures for r in results]) if results else set()
    differing = sorted(set().union(*[r.scriptures for r in results]) - every) if results else []
    out += [f"{ref}: only in {', '.join(r.name for r in results if ref in r.scriptures)}"
            for ref in differing] or ["(none: all variants found the same)"]
    base = results[0]
    for other in results[1:]:
        found = differences(base.segments, other.segments)
        head_line = f"{base.name}  vs  {other.name}: {len(found)} differing passages"
        out += ["", head_line, "=" * len(head_line)]
        for d in found[:passages]:
            out += ["", f"at {fmt_elapsed(offset + d.time)}",
                    f"  {base.name:>13}: {d.left}", f"  {other.name:>13}: {d.right}"]
    return "\n".join(out) + "\n"


def run_variant(name: str, wav: Path, detector) -> Result:
    for key, value in {**BASE, **VARIANTS[name]}.items():
        setattr(settings, key, value)
    raw: list[Segment] = []
    real = offline.clean_segments

    def keep_raw(segments):
        raw.extend(segments)
        return real(raw)
    offline.clean_segments = keep_raw
    try:
        from app import words as wordlist
        t0 = time.time()
        segments = offline.transcribe_full(wav, final_model(), settings.whisper_language,
                                           wordlist.effective_prompt(), "mlx")
        seconds = time.time() - t0
    finally:
        offline.clean_segments = real
    found = offline.find_scriptures(segments, detector)
    return Result(name, seconds, segments, runaway_repeats(" ".join(s.text for s in raw)),
                  {r["reference"] for r in found.scripture_rows() if r["confident"]})


def final_model() -> str:
    from app.transcribe import final_model as model
    return model()


def write_wav(path: Path, audio: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(speech.RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="folder for the report and transcripts")
    ap.add_argument("--start", type=float, default=0.0, help="seconds into the recording")
    ap.add_argument("--length", type=float, help="seconds to use (default: to the end)")
    ap.add_argument("--variants", default=",".join(VARIANTS), help="comma-separated: %(default)s")
    ap.add_argument("--reference", type=Path, help="hand-corrected text of the same stretch")
    ap.add_argument("--semantic", action="store_true", help="also detect paraphrased scriptures")
    args = ap.parse_args()
    names = args.variants.split(",")
    unknown = [n for n in names if n not in VARIANTS]
    if unknown:
        ap.error(f"unknown variant(s) {unknown}; choose from {list(VARIANTS)}")

    from app.audio import load_audio
    from scripts.transcribe_file import build_detector
    detector = build_detector(args.semantic)
    audio = load_audio(str(args.audio))
    first = int(args.start * speech.RATE)
    audio = audio[first:first + int(args.length * speech.RATE)] if args.length else audio[first:]
    args.out.mkdir(parents=True, exist_ok=True)
    # where somebody is speaking (tight: no long padding), to count words that fall elsewhere
    spoken = speech.keep_spans(speech.probabilities(audio), len(audio), pad=0.3, min_gap=0.5)
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "stretch.wav"
        write_wav(wav, audio)
        import mlx_whisper  # load the model before the clock starts
        mlx_whisper.transcribe(np.zeros(speech.RATE, dtype=np.float32), path_or_hf_repo=final_model())
        for name in names:
            print(f"running {name} ...", flush=True)
            r = run_variant(name, wav, detector)
            results.append(r)
            print(f"  {r.seconds:.0f} s, {len(timed_words(r.segments))} words", flush=True)
            (args.out / f"{name}.transcript.jsonl").write_text("".join(
                json.dumps({"start": round(args.start + s.start, 2),
                            "t": round(args.start + s.end, 2), "text": s.text}) + "\n"
                for s in r.segments))
            reference = args.reference.read_text() if args.reference else None
            # rewritten after every variant, so a stopped run still leaves a report
            (args.out / "report.txt").write_text(report(
                results, spoken, reference, args.start,
                title=f"{args.audio.name} from {fmt_elapsed(args.start)}, "
                      f"{fmt_elapsed(len(audio) / speech.RATE)}"))
    print(f"wrote {args.out / 'report.txt'}")


if __name__ == "__main__":
    main()
