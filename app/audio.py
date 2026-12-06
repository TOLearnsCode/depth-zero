"""Microphone / virtual-mic capture with sounddevice.

Yields overlapping mono float32 windows at 16 kHz: every `hop` seconds you get the
last `window` seconds of audio. Point `device` at "BlackHole 2ch" (or whatever the
desk feed is) to take audio straight from the mixer.
"""
from __future__ import annotations

import queue
import threading
from typing import Iterator

import numpy as np


def list_input_devices() -> list[dict]:
    import sounddevice as sd

    return [
        {"index": i, "name": d["name"], "channels": d["max_input_channels"],
         "default_samplerate": d["default_samplerate"]}
        for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0
    ]


def _resolve_device(device: str | int | None):
    if device is None or isinstance(device, int):
        return device
    if device.isdigit():
        return int(device)
    for d in list_input_devices():
        if device.lower() in d["name"].lower():
            return d["index"]
    raise ValueError(f"No input device matching {device!r}. Available: "
                     f"{[d['name'] for d in list_input_devices()]}")


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0


class AudioWindows:
    """Thread-safe capture; iterate to get windows. Call stop() from another thread."""

    def __init__(self, device: str | int | None = None, sample_rate: int = 16_000,
                 window: float = 6.0, hop: float = 1.5, sink=None):
        self.device = _resolve_device(device)
        self.sr = sample_rate
        self.window_n = int(window * sample_rate)
        self.hop_n = int(hop * sample_rate)
        self._q: queue.Queue[np.ndarray] = queue.Queue()
        self._stop = threading.Event()
        self.level = 0.0  # last block RMS, for the operator's meter
        self.sink = sink  # called with every captured block (e.g. WavRecorder.write)

    def _callback(self, indata, frames, time_info, status):  # sounddevice thread
        mono = indata.mean(axis=1) if indata.ndim > 1 else indata
        self.level = rms(mono)
        self._q.put(mono.astype(np.float32).copy())

    def stop(self) -> None:
        self._stop.set()

    def __iter__(self) -> Iterator[np.ndarray]:
        import sounddevice as sd

        buf = np.zeros(0, dtype=np.float32)
        since_last = 0
        with sd.InputStream(device=self.device, channels=1, samplerate=self.sr,
                            dtype="float32", blocksize=int(self.sr * 0.1),
                            callback=self._callback):
            while not self._stop.is_set():
                try:
                    block = self._q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if self.sink:
                    self.sink(block)
                buf = np.concatenate([buf, block])[-self.window_n:]
                since_last += len(block)
                if since_last >= self.hop_n and len(buf) >= self.hop_n * 2:
                    since_last = 0
                    yield buf.copy()


def file_windows(path: str, sample_rate: int = 16_000, window: float = 6.0,
                 hop: float = 1.5) -> Iterator[tuple[float, np.ndarray]]:
    """Same windowing over a recording (needs ffmpeg via mlx_whisper's loader).
    Yields (end_time_seconds, window)."""
    from mlx_whisper.audio import load_audio

    audio = load_audio(path, sr=sample_rate)
    w, h = int(window * sample_rate), int(hop * sample_rate)
    for end in range(h * 2, len(audio) + h, h):
        end = min(end, len(audio))
        yield end / sample_rate, audio[max(0, end - w):end]
