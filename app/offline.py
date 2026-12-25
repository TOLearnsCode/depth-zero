"""Post-service transcription: run Whisper once over the whole recording (better
punctuation and accuracy than the live 6-second windows), then find the scriptures
in the finished transcript and write text / subtitle / scripture-timestamp files."""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from .cleanup import clean_text
from .detector import Detector
from .service_log import ServiceLog
from .transcript import Marker, Segment, to_srt, to_text, to_vtt
from .transcribe import _HALLUCINATIONS

log = logging.getLogger("scripture")


def transcribe_full(path: str | Path, model: str, language: str = "en",
                    prompt: str = "", engine: str = "mlx", threads: int = 0,
                    progress=None) -> list[Segment]:
    """Whole-file Whisper transcription: MLX (Apple Silicon) or faster-whisper (CPU).
    `progress(fraction 0..1)` is called as it goes, where the engine allows."""
    if engine == "faster":
        return _transcribe_full_faster(path, model, language, prompt, threads, progress)
    import mlx_whisper  # lazy

    from . import speech
    from .config import settings

    # always samples, never a path: mlx_whisper reads a path by running the `ffmpeg` command,
    # which Scripture.app (started from the Dock, no Homebrew on its PATH) can't find
    audio = _decode(path)
    # long non-speech is cut out first (Whisper invents words over music); times are restored
    heard = speech.filter_audio(audio) if settings.speech_filter else speech.Filtered(audio)
    if heard.keep == []:
        return []  # nothing but silence
    extra = {}
    if settings.whisper_hallucination_silence > 0:
        extra = {"word_timestamps": True,
                 "hallucination_silence_threshold": settings.whisper_hallucination_silence}
    with _mlx_progress(progress):
        result = mlx_whisper.transcribe(
            heard.audio, path_or_hf_repo=model, language=language,
            initial_prompt=prompt or None,
            condition_on_previous_text=settings.whisper_condition_on_previous,
            verbose=None, **extra,
        )
    segments = [
        Segment(float(s["start"]), float(s["end"]), s["text"].strip())
        for s in result.get("segments", [])
        if s.get("no_speech_prob", 0) < 0.8
        and not (settings.whisper_drop_bad_segments and _bad(s))
    ]
    if heard.keep:
        segments = speech.restore(segments, heard.keep)
    return clean_segments(segments)


def _bad(segment: dict) -> bool:
    """Whisper's own two signs of a poor decode: low confidence, or very repetitive text."""
    return segment.get("avg_logprob", 0) < -1.0 or segment.get("compression_ratio", 0) > 2.4


def _decode(path):
    from .audio import load_audio
    return load_audio(str(path))


@contextlib.contextmanager
def _mlx_progress(progress):
    """mlx_whisper has no progress hook, but it draws a tqdm bar over the audio's frames:
    watch that. Anything unexpected (another mlx_whisper version) just means no percentage."""
    if progress is None:
        yield
        return
    try:
        import importlib
        # (mlx_whisper's __init__ shadows the submodule with the function of the same name)
        mt = importlib.import_module("mlx_whisper.transcribe")
        real = mt.tqdm
        base = real.tqdm

        class Watched(base):
            def update(self, n=1):
                out = super().update(n)
                try:
                    if self.total:
                        progress(min(1.0, self.n / self.total))
                except Exception:  # noqa: BLE001
                    pass
                return out
        mt.tqdm = type("tqdm", (), {"tqdm": Watched})
    except Exception:  # noqa: BLE001
        yield
        return
    try:
        yield
    finally:
        mt.tqdm = real


def _transcribe_full_faster(path, model: str, language: str, prompt: str,
                            threads: int, progress=None) -> list[Segment]:
    from faster_whisper import WhisperModel  # lazy

    m = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)
    # beam search for accuracy; the voice-activity filter skips silence and most music,
    # which is faster and stops Whisper inventing words during the band. It needs
    # onnxruntime, which has no build for macOS before 10.15: without it, transcribe all.
    segments, info = m.transcribe(
        str(path), language=language, initial_prompt=prompt or None,
        condition_on_previous_text=True, beam_size=5, vad_filter=_has("onnxruntime"),
    )
    total = float(getattr(info, "duration", 0) or 0)

    def watched():
        for s in segments:
            if progress and total:
                progress(min(1.0, float(s.end) / total))
            yield s
    return clean_segments(Segment(float(s.start), float(s.end), s.text.strip())
                          for s in watched() if s.no_speech_prob < 0.8)


def _has(module: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(module) is not None


class Segments(list):
    """Segments plus which model made them (`backup`: not the first choice)."""
    model: str | None = None
    backup: bool = False


def _tagged(segments, model: str, backup: bool) -> Segments:
    out = Segments(segments)
    out.model, out.backup = model, backup
    return out


def state_key(model: str | None = None, prompt: str | None = None) -> str:
    """Identifies what a saved background transcript was made with: progress made with
    another model, language or prompt (the usual prompt plus the word list) is not reused.
    `model` defaults to the first choice, `prompt` to the current one."""
    from . import transcribe as t
    from . import words
    from .config import settings
    prompt = hashlib.sha1((words.effective_prompt() if prompt is None else prompt).encode()
                          ).hexdigest()[:8]
    return f"v1|{model or t.final_model()}|{settings.whisper_language}|{prompt}|beam5"


def _load_chunker(model: str, threads: int, batched: bool = False):
    """(audio, prompt) -> segments for one chunk with exactly `model` and beam 5 (the same
    settings as the whole-file pass). `batched` uses faster-whisper's
    BatchedInferencePipeline (several windows at once: faster) when voice-activity
    detection is available (onnxruntime); otherwise the plain WhisperModel."""
    from faster_whisper import WhisperModel  # lazy

    from .config import settings

    whisper = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)
    vad = _has("onnxruntime")
    runner = whisper
    if batched and vad:
        try:
            from faster_whisper import BatchedInferencePipeline  # lazy; faster-whisper >= 1.1
            runner = BatchedInferencePipeline(model=whisper)
        except ImportError:
            pass
    extra = {"condition_on_previous_text": True} if runner is whisper else {}

    def chunk(audio, prompt: str = "") -> list[Segment]:
        segments, _ = runner.transcribe(
            audio, language=settings.whisper_language, initial_prompt=prompt or None,
            beam_size=5, vad_filter=vad, **extra)
        return [Segment(float(s.start), float(s.end), s.text.strip())
                for s in segments if s.no_speech_prob < 0.8]
    chunk.model, chunk.backup = model, False
    return chunk


def make_chunk_transcriber(threads: int, batched: bool = False):
    """The chunk transcriber for the first after-service model that loads; the model used is
    `.model` on the result (`.backup` when it is not the first choice)."""
    from . import transcribe as t
    candidates = [c for c in t.final_chain() if c[0] == "faster"]
    chunk, _, model, backup = t.load_first(
        candidates, lambda eng, m: _load_chunker(m, threads, batched))
    chunk.model, chunk.backup = model, backup
    return chunk


def _transcribe_incremental(path) -> Segments | None:
    """Finish the background transcript: only the tail is transcribed. None when there is
    no usable background progress, or the tail can't be finished with the model that made
    it (then the caller does the whole file with one model: two models never share a
    transcript)."""
    from . import transcribe as t
    from . import words
    from .config import settings
    from .incremental import IncrementalTranscriber

    chain = [m for e, m in t.final_chain() if e == "faster"]
    # the worker saves its progress under the model it actually loaded: find which
    for i, model in enumerate(chain):
        probe = IncrementalTranscriber(path, lambda a, p: [], key=state_key(model))
        if probe.done > 0 and probe.segments:
            break
    else:
        return None
    threads = t.cpu_threads(live=False)
    chunker = (make_chunk_transcriber(threads, batched=True) if i == 0
               else _load_chunker(model, threads, True))
    if getattr(chunker, "model", model) != model:
        log.warning("background transcript was made with %s but it did not load again "
                    "(%s did); transcribing the whole recording instead", model, chunker.model)
        return None
    inc = IncrementalTranscriber(path, chunker, key=state_key(model),
                                 chunk_seconds=settings.background_chunk_seconds,
                                 search_seconds=settings.background_search_seconds,
                                 prompt=words.effective_prompt())
    inc.advance(final=True)
    return _tagged(clean_segments(inc.segments), model, i > 0)


def transcribe_with_settings(path, incremental: bool = True, progress=None) -> Segments:
    """Whole-recording pass with this machine's engine and after-service model, falling
    back to the next backup model if one can't be loaded. On Intel with a background
    transcript from the service, only the unfinished tail is transcribed (`incremental`;
    a recording uploaded from elsewhere has none). `progress(fraction)` is called as the
    transcript grows, when the engine can tell. The prompt is the usual one plus the word list."""
    from . import transcribe as t
    from . import words
    from .config import settings
    if incremental and settings.background_transcribe and t.engine() == "faster":
        try:
            segments = _transcribe_incremental(path)
            if segments is not None:
                return segments
        except ImportError:
            raise  # no speech engine: the panel explains how to install it
        except Exception:  # noqa: BLE001
            log.exception("background transcript unusable; transcribing the whole recording")
    threads = t.cpu_threads(live=False)
    segs, _, model, backup = t.load_first(t.final_chain(), lambda eng, m: transcribe_full(
        path, m, settings.whisper_language, words.effective_prompt(), eng, threads,
        **({"progress": progress} if progress else {})))
    return _tagged(segs, model, backup)


def clean_segments(segments: Iterable[Segment]) -> list[Segment]:
    """Drop empty segments, Whisper's stock hallucinations, and repetition loops
    (the same line over and over, which Whisper can do during music)."""
    out: list[Segment] = []
    for s in segments:
        text = clean_text(s.text)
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
    from .config import settings
    files = {
        ".txt": to_text(log.segments, log.markers(), title=title,
                        quote_min=settings.document_quote_min_confidence),
        ".plain.txt": to_text(log.segments, timestamps=False, title=title),
        ".srt": to_srt(log.segments),
        ".vtt": to_vtt(log.segments),
        ".scriptures.txt": log.to_scriptures_txt(),
        ".scriptures.csv": log.to_csv(),
        # same shape as the live pipeline's output, for scripts/evaluate.py
        ".markers.json": json.dumps([asdict(m) for m in log.markers()]),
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
    """Read .markers.json: dicts (current), or [t, reference] pairs (older files)."""
    return [Marker(*m) if isinstance(m, list) else Marker(**m)
            for m in json.loads(Path(path).read_text())]


def post_service(wav: Path, base: Path, detector: Detector, transcribe=None,
                 title: str | None = None) -> dict[str, Path]:
    """Whole-recording pass after the service: transcribe `wav`, find the scriptures,
    write <base>.txt/.srt/... Returns {suffix: path}. `transcribe(path) -> segments`
    defaults to this machine's engine and after-service model."""
    segments = (transcribe or transcribe_with_settings)(wav)
    log = find_scriptures(segments, detector)
    written = write_outputs(log, base, title)
    if getattr(segments, "backup", False):  # say so next to the transcript, never silently
        note = base.parent / (base.name + ".model.txt")
        note.write_text(f"Transcribed with the backup model {segments.model}: the usual "
                        "model could not be loaded. Accuracy may be a little lower.\n")
        written.append(note)
    return {p.name[len(base.name):]: p for p in written}
