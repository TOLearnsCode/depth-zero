"""Post-service transcription: run Whisper once over the whole recording (better
punctuation and accuracy than the live 6-second windows), then find the scriptures
in the finished transcript and write text / subtitle / scripture-timestamp files."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

from .detector import Detector
from .service_log import ServiceLog
from .transcript import Marker, Segment, to_srt, to_text, to_vtt
from .transcribe import _HALLUCINATIONS


def transcribe_full(path: str | Path, model: str, language: str = "en",
                    prompt: str = "", engine: str = "mlx", threads: int = 0) -> list[Segment]:
    """Whole-file Whisper transcription: MLX (Apple Silicon) or faster-whisper (CPU)."""
    if engine == "faster":
        return _transcribe_full_faster(path, model, language, prompt, threads)
    import mlx_whisper  # lazy

    result = mlx_whisper.transcribe(
        str(path), path_or_hf_repo=model, language=language,
        initial_prompt=prompt or None, condition_on_previous_text=True, verbose=None,
    )
    return clean_segments(
        Segment(float(s["start"]), float(s["end"]), s["text"].strip())
        for s in result.get("segments", [])
        if s.get("no_speech_prob", 0) < 0.8
    )


def _transcribe_full_faster(path, model: str, language: str, prompt: str,
                            threads: int) -> list[Segment]:
    from faster_whisper import WhisperModel  # lazy

    m = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)
    # beam search for accuracy; the voice-activity filter skips silence and most music,
    # which is faster and stops Whisper inventing words during the band. It needs
    # onnxruntime, which has no build for macOS before 10.15: without it, transcribe all.
    segments, _ = m.transcribe(
        str(path), language=language, initial_prompt=prompt or None,
        condition_on_previous_text=True, beam_size=5, vad_filter=_has("onnxruntime"),
    )
    return clean_segments(Segment(float(s.start), float(s.end), s.text.strip())
                          for s in segments if s.no_speech_prob < 0.8)


def _has(module: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(module) is not None


def transcribe_with_settings(path) -> list[Segment]:
    """Whole-recording pass with this machine's engine and after-service model."""
    from . import transcribe as t
    from .config import settings
    return transcribe_full(path, t.final_model(), settings.whisper_language,
                           settings.whisper_prompt, t.engine(), t.cpu_threads())


def clean_segments(segments: Iterable[Segment]) -> list[Segment]:
    """Drop empty segments, Whisper's stock hallucinations, and repetition loops
    (the same line over and over, which Whisper can do during music)."""
    out: list[Segment] = []
    for s in segments:
        text = re.sub(r"\s+", " ", s.text).strip()
        if not text or _HALLUCINATIONS.match(text):
            continue
        if len(out) >= 1 and text.lower() == out[-1].text.lower():
            out[-1].end = s.end  # extend instead of repeating
            continue
        out.append(Segment(s.start, s.end, text))
    return out


def find_scriptures(segments: list[Segment], detector: Detector) -> ServiceLog:
    """Run the detector over a finished transcript; returns a ServiceLog (clock at 0 =
    start of the recording) holding the scripture mentions and the segments."""
    detector.reset()
    log = ServiceLog(None)
    log.start(now=0.0)
    for seg in segments:
        for s in detector.feed(seg.text, now=seg.end):
            item = s.to_dict()
            log.mention(item, now=seg.start)
    log.segments = list(segments)
    return log


def write_outputs(log: ServiceLog, base: Path, title: str | None = None) -> list[Path]:
    """Write <base>.txt/.srt/.vtt/.scriptures.txt/.scriptures.csv/.transcript.jsonl."""
    files = {
        ".txt": to_text(log.segments, log.markers(), title=title),
        ".plain.txt": to_text(log.segments, timestamps=False, title=title),
        ".srt": to_srt(log.segments),
        ".vtt": to_vtt(log.segments),
        ".scriptures.txt": log.to_chapters(),
        ".scriptures.csv": log.to_csv(),
        # same shape as the live pipeline's output, for scripts/evaluate.py
        ".markers.json": json.dumps([[m.t, m.reference] for m in log.markers()]),
        ".transcript.jsonl": "".join(
            json.dumps({"t": round(s.end, 2), "start": round(s.start, 2), "text": s.text}) + "\n" for s in log.segments),
    }
    written = []
    for suffix, content in files.items():
        p = base.parent / (base.name + suffix)
        p.write_text(content)
        written.append(p)
    return written


FINAL_SUFFIXES = (".txt", ".plain.txt", ".srt", ".vtt", ".scriptures.txt", ".scriptures.csv")


def load_segments(path: Path) -> list[Segment]:
    """Read a .transcript.jsonl: the final one from write_outputs ({t, start, text}),
    the live one from ServiceLog ({start, end, text}) or --live-sim ({t, text})."""
    out = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            end = d["end"] if "end" in d else d["t"]
            out.append(Segment(d.get("start", end), end, d["text"]))
    return out


def load_markers(path: Path) -> list[Marker]:
    return [Marker(t, ref) for t, ref in json.loads(Path(path).read_text())]


def post_service(wav: Path, base: Path, detector: Detector, transcribe=None,
                 title: str | None = None) -> dict[str, Path]:
    """Whole-recording pass after the service: transcribe `wav`, find the scriptures,
    write <base>.txt/.srt/... Returns {suffix: path}. `transcribe(path) -> segments`
    defaults to this machine's engine and after-service model."""
    segments = (transcribe or transcribe_with_settings)(wav)
    log = find_scriptures(segments, detector)
    written = write_outputs(log, base, title)
    return {p.name[len(base.name):]: p for p in written}
