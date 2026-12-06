"""Record the service audio (the same feed the live pipeline hears) to a WAV file.

16 kHz mono 16-bit PCM, about 115 MB an hour: Whisper's native rate, so the
post-service pass needs no resampling. The file is written incrementally and its
header is patched every few seconds, so it stays playable even if the Mac crashes.

Position in the file always equals time since the service clock started: if the
clock started before recording did (a detection first), or the operator stopped
and restarted listening mid-service, the gap is filled with silence. That keeps the
post-service transcript, subtitles and scripture timestamps aligned with the log.
"""
from __future__ import annotations

import struct
import threading
import time
from pathlib import Path

import numpy as np

HEADER_BYTES = 44
MAX_PAD_SECONDS = 4 * 3600  # never pad more than this (clock clearly wrong)


def _header(sample_rate: int, data_bytes: int) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVE"
            + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
            + b"data" + struct.pack("<I", data_bytes))


class WavRecorder:
    """Append-only mono 16-bit WAV writer. Thread-safe."""

    def __init__(self, path: Path, sample_rate: int = 16_000, header_every: float = 5.0):
        self.path = Path(path)
        self.sr = sample_rate
        self.header_every = header_every
        self._lock = threading.Lock()
        self._f = None
        self._last_header = 0.0
        self.frames = 0
        self.open()

    @property
    def seconds(self) -> float:
        return self.frames / self.sr

    def open(self) -> None:
        """Open for appending (creating the file if needed)."""
        with self._lock:
            if self._f:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size >= HEADER_BYTES:
                self._f = self.path.open("r+b")
                self.frames = (self.path.stat().st_size - HEADER_BYTES) // 2
                self._f.seek(HEADER_BYTES + self.frames * 2)
            else:
                self._f = self.path.open("w+b")
                self._f.write(_header(self.sr, 0))
                self.frames = 0

    def write(self, block: np.ndarray) -> None:
        """Append float32 samples in [-1, 1]."""
        pcm = (np.clip(np.asarray(block, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2")
        with self._lock:
            if not self._f:
                return
            self._f.write(pcm.tobytes())
            self.frames += len(pcm)
            if time.monotonic() - self._last_header > self.header_every:
                self._patch_header()

    def pad_to(self, seconds: float) -> float:
        """Fill with silence up to `seconds` into the file; returns seconds added."""
        missing = min(seconds, MAX_PAD_SECONDS) - self.seconds
        if missing <= 0.05:
            return 0.0
        chunk = np.zeros(self.sr * 10, dtype=np.float32)
        n = int(missing * self.sr)
        while n > 0:
            self.write(chunk[:min(n, len(chunk))])
            n -= len(chunk)
        return missing

    def _patch_header(self) -> None:
        pos = self._f.tell()
        self._f.seek(0)
        self._f.write(_header(self.sr, self.frames * 2))
        self._f.seek(pos)
        self._f.flush()
        self._last_header = time.monotonic()

    def close(self) -> None:
        with self._lock:
            if self._f:
                self._patch_header()
                self._f.close()
                self._f = None
