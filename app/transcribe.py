"""Speech to text with Whisper: MLX on Apple Silicon, faster-whisper (CTranslate2,
int8 on the CPU) on Intel Macs and everything else. Same models, so the same
accuracy; the engine only changes the speed.

Consecutive audio windows overlap, so their transcripts overlap too. `merge_overlap`
stitches them into one running transcript without repeating words.
"""
from __future__ import annotations

import importlib.util
import logging
import os
import platform
import re
from typing import Protocol

import numpy as np

from .cleanup import clean_text

# Whisper hallucinates these on silence / music.
_HALLUCINATIONS = re.compile(
    r"^(thank you\.?|thanks for watching!?|you|\.|bye\.?|subtitles by .*|amen\.?)$", re.I
)


log = logging.getLogger("scripture")


class Transcriber(Protocol):
    def transcribe(self, audio: np.ndarray, prompt: str = "") -> str: ...


# engine -> (live model, after-service model)
DEFAULT_MODELS = {
    "mlx": ("mlx-community/whisper-large-v3-turbo", "mlx-community/whisper-large-v3-turbo"),
    # an older Intel Mac can't run a large model live alongside OBS; small.en keeps up and
    # is enough to catch references and quotes. The documents come from large-v3-turbo.
    "faster": ("small.en", "large-v3-turbo"),
}


def engine(setting: str | None = None) -> str:
    """'mlx' on Apple Silicon, 'faster' elsewhere (unless set explicitly)."""
    if setting is None:
        from .config import settings
        setting = settings.whisper_engine
    if setting and setting != "auto":
        if setting not in DEFAULT_MODELS:
            raise ValueError(f"whisper_engine must be auto, mlx or faster, not {setting!r}")
        return setting
    return "mlx" if platform.system() == "Darwin" and platform.machine() == "arm64" else "faster"


def live_model() -> str:
    from .config import settings
    return settings.whisper_model or DEFAULT_MODELS[engine()][0]


def final_model() -> str:
    from .config import settings
    return settings.final_model or DEFAULT_MODELS[engine()][1]


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _chain(live: bool) -> list[tuple[str, str]]:
    """[(engine, model)] to try, best first. The configured model (or the engine's default)
    leads, then the backups. Apple Silicon: if the MLX model fails, faster-whisper's chain
    (when it is installed)."""
    from .config import model_chain, settings
    eng = engine()
    idx = 0 if live else 1
    custom = settings.whisper_model if live else settings.final_model
    fallbacks = settings.live_fallback_models if live else settings.final_fallback_models
    faster_default = DEFAULT_MODELS["faster"][idx]
    if eng == "faster":
        return [("faster", m) for m in model_chain(custom or faster_default,
                                                    [faster_default, *fallbacks])]
    out = [("mlx", custom or DEFAULT_MODELS["mlx"][idx])]
    if _has("faster_whisper"):
        out += [("faster", m) for m in model_chain(faster_default, fallbacks)]
    return out


def live_chain() -> list[tuple[str, str]]:
    return _chain(True)


def final_chain() -> list[tuple[str, str]]:
    return _chain(False)


def models_to_download(kind: str) -> list[tuple[str, str]]:
    """What the installer fetches so that a backup never needs internet: 'intel' (and
    'intel-old') every faster-whisper model in both chains; 'mlx' the MLX model plus
    faster-whisper's small.en only if faster-whisper is installed."""
    from .config import settings
    if kind == "mlx":
        out = [("mlx", DEFAULT_MODELS["mlx"][1])]
        if _has("faster_whisper"):
            out.append(("faster", DEFAULT_MODELS["faster"][0]))
        return out
    names = [DEFAULT_MODELS["faster"][0], *settings.live_fallback_models,
             DEFAULT_MODELS["faster"][1], *settings.final_fallback_models]
    return [("faster", m) for m in dict.fromkeys(names)]


def load_first(candidates, build):
    """Try `build(engine, model)` on each candidate until one loads. Only loading (download,
    missing files, out of memory) falls through to the next; if none loads, the first error
    is raised, so a missing speech engine is still an ImportError. A recording that can't be
    decoded is raised at once: no backup model would read it either. Returns
    (thing, engine, model, is_backup)."""
    from .audio import AudioUnreadable
    first: Exception | None = None
    for i, (eng, model) in enumerate(candidates):
        try:
            thing = build(eng, model)
        except AudioUnreadable:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("speech model %s could not be loaded (%s: %s)", model, type(e).__name__, e)
            first = first or e
            continue
        if i:
            log.warning("using backup speech model %s", model)
        return thing, eng, model, i > 0
    raise first or RuntimeError("no speech model configured")


def cpu_threads(live: bool = True) -> int:
    """Threads for faster-whisper: half the cores while the service is live (OBS and the
    live transcript keep the rest), all of them once it is over."""
    from .config import settings
    cores = os.cpu_count() or 2
    return settings.cpu_threads or (max(1, cores // 2) if live else cores)


def describe() -> str:
    """'Intel / faster-whisper: small.en live, large-v3-turbo after' for logs and the panel."""
    e = engine()
    name = "Apple Silicon (MLX)" if e == "mlx" else f"faster-whisper, {cpu_threads()} CPU threads"
    short = lambda m: m.rsplit("/", 1)[-1].removeprefix("whisper-")  # noqa: E731
    return f"{name}: {short(live_model())} live, {short(final_model())} after the service"


def make_transcriber() -> "Transcriber":
    """The live transcriber for this machine."""
    from .config import settings

    def build(eng: str, model: str):
        if eng == "mlx":
            return MLXWhisperTranscriber(model, settings.whisper_language)
        return FasterWhisperTranscriber(model, settings.whisper_language, cpu_threads())

    tr, _, model, backup = load_first(live_chain(), build)
    tr.model_name, tr.is_backup = model, backup
    return tr


def _clean(texts) -> str:
    text = " ".join(t.strip() for t in texts).strip()
    return "" if _HALLUCINATIONS.match(text) else text


class MLXWhisperTranscriber:
    def __init__(self, model: str = "mlx-community/whisper-large-v3-turbo", language: str = "en"):
        import mlx_whisper  # lazy: only exists on Apple Silicon

        from .config import settings

        self._mlx = mlx_whisper
        self.model = model
        self.language = language
        self.max_tokens = settings.live_max_tokens
        # Warm up so the first real window isn't slow (downloads model on first run).
        self.transcribe(np.zeros(16_000, dtype=np.float32))

    def transcribe(self, audio: np.ndarray, prompt: str = "") -> str:
        result = self._mlx.transcribe(
            audio.astype(np.float32),
            path_or_hf_repo=self.model,
            language=self.language,
            initial_prompt=prompt or None,
            condition_on_previous_text=False,
            no_speech_threshold=0.6,
            temperature=0.0,
            verbose=None,
            sample_len=self.max_tokens,
        )
        return _clean(s["text"] for s in result.get("segments", [])
                      if s.get("no_speech_prob", 0) < 0.6)


class FasterWhisperTranscriber:
    """faster-whisper on the CPU with int8 weights: runs on Intel Macs. Greedy decoding
    (beam 1) live, for speed; the after-service pass uses beam search."""

    def __init__(self, model: str = "small.en", language: str = "en", threads: int = 0):
        from faster_whisper import WhisperModel  # lazy

        from .config import settings

        self.language = language
        self.max_tokens = settings.live_max_tokens  # faster-whisper >= 0.10
        self.model = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)
        self.transcribe(np.zeros(16_000, dtype=np.float32))  # warm up / download

    def transcribe(self, audio: np.ndarray, prompt: str = "") -> str:
        segments, _ = self.model.transcribe(
            audio.astype(np.float32), language=self.language, initial_prompt=prompt or None,
            condition_on_previous_text=False, beam_size=1, temperature=0.0,
            no_speech_threshold=0.6, without_timestamps=True, vad_filter=False,
            max_new_tokens=self.max_tokens,
        )
        return _clean(s.text for s in segments if s.no_speech_prob < 0.6)


class FakeTranscriber:
    """Returns scripted lines in order; for tests and for running the UI off-Mac."""

    def __init__(self, lines: list[str] | None = None):
        self.lines = list(lines or [
            "Good morning church, please turn with me to John chapter three.",
            "Look at verse sixteen.",
            "For God so loved the world that he gave his only begotten son.",
            "The Lord is my shepherd, I shall not want.",
            "God works everything together for good for those who love him.",
        ])
        self.i = 0

    def transcribe(self, audio: np.ndarray, prompt: str = "") -> str:
        if self.i >= len(self.lines):
            return ""
        line = self.lines[self.i]
        self.i += 1
        return line


def _norm(w: str) -> str:
    return re.sub(r"[^\w']", "", w.lower())


def merge_overlap(prev: list[str], new: list[str], max_overlap: int = 30, min_match: int = 2) -> list[str]:
    """Return the words of `new` that are not already at the end of `prev`.

    Finds the longest suffix of prev that equals a prefix-region of new (allowing new
    to start with a word or two of junk from the cut).
    """
    if not prev:
        return new
    p = [_norm(w) for w in prev[-max_overlap:]]
    n = [_norm(w) for w in new]
    best_end = 0
    for start in range(0, min(3, len(n))):  # tolerate a cut-off first word or two
        for k in range(min(len(p), len(n) - start), min_match - 1, -1):
            if p[-k:] == n[start:start + k]:
                best_end = max(best_end, start + k)
                break
    if best_end == 0:
        # look for the tail of prev anywhere inside new (window fully contains it)
        for k in range(min(len(p), len(n)), min_match - 1, -1):
            tail = p[-k:]
            for s in range(0, len(n) - k + 1):
                if n[s:s + k] == tail:
                    return new[s + k:]
        return new
    return new[best_end:]


class LiveStepper:
    """One live window -> the new words, with Whisper prompted by what was just said.

    Shared by the live pipeline and `transcribe_file.py --live-sim`, so a simulated
    run (used by evaluate.py to tune thresholds) sees exactly what the live one does.
    """

    def __init__(self, transcriber, base_prompt: str = ""):
        self.transcriber = transcriber
        self.base_prompt = base_prompt
        self.prev: list[str] = []

    def step(self, window, recent: str) -> list[str]:
        prompt = f"{self.base_prompt} {recent}".strip()
        words = clean_text(self.transcriber.transcribe(window, prompt=prompt)).split()
        new = merge_overlap(self.prev, words)
        self.prev = (self.prev + new)[-60:]
        return new
