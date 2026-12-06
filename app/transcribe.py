"""Speech to text with MLX Whisper (large-v3-turbo) on Apple Silicon.

Consecutive audio windows overlap, so their transcripts overlap too. `merge_overlap`
stitches them into one running transcript without repeating words.
"""
from __future__ import annotations

import re
from typing import Protocol

import numpy as np

# Whisper hallucinates these on silence / music.
_HALLUCINATIONS = re.compile(
    r"^(thank you\.?|thanks for watching!?|you|\.|bye\.?|subtitles by .*|amen\.?)$", re.I
)


class Transcriber(Protocol):
    def transcribe(self, audio: np.ndarray, prompt: str = "") -> str: ...


class MLXWhisperTranscriber:
    def __init__(self, model: str = "mlx-community/whisper-large-v3-turbo", language: str = "en"):
        import mlx_whisper  # lazy: only exists on Apple Silicon

        self._mlx = mlx_whisper
        self.model = model
        self.language = language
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
        )
        text = " ".join(s["text"].strip() for s in result.get("segments", [])
                        if s.get("no_speech_prob", 0) < 0.6)
        text = text.strip()
        return "" if _HALLUCINATIONS.match(text) else text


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
