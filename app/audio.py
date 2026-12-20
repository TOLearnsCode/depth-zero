"""Microphone / virtual-mic capture with sounddevice.

Yields overlapping mono float32 windows at 16 kHz: every `hop` seconds you get the
last `window` seconds of audio. Point `device` at "BlackHole 2ch" (or whatever the
desk feed is) to take audio straight from the mixer.
"""
from __future__ import annotations

import queue
import threading
import time
import wave
from pathlib import Path
from typing import Iterator

import numpy as np


class InputLost(RuntimeError):
    """The input stopped delivering audio while listening (the cable or interface was unplugged)."""


def _sd():
    """The sounddevice module (imported lazily; tests swap this for a fake)."""
    import sounddevice

    return sounddevice


def list_input_devices() -> list[dict]:
    sd = _sd()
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
                 window: float = 6.0, hop: float = 3.0, sink=None, silence_rms: float = 0.0):
        self.device = _resolve_device(device)
        self.sr = sample_rate
        self.window_n = int(window * sample_rate)
        self.hop_n = int(hop * sample_rate)
        self._q: queue.Queue[np.ndarray] = queue.Queue()
        self._stop = threading.Event()
        self.level = 0.0  # last block RMS, for the operator's meter
        self.sink = sink  # called with every captured block (e.g. WavRecorder.write)
        self.skipped = 0.0  # seconds not transcribed live because the machine fell behind
        self._ended = threading.Event()  # the input is finished (a file; a mic never ends)
        # Is sound reaching us? `heard_at` is the last block above `silence_rms`; short pauses and
        # prayer are fine, only a long stretch with nothing at all counts as silent.
        self.silence_rms = silence_rms
        self.started_at = time.monotonic()
        self.heard_at: float | None = None
        self.blocks = 0  # blocks received so far (0 after opening = nothing is coming in)
        self._stream = None

    def _note_block(self, block: np.ndarray) -> None:
        self.level = rms(block)
        self.blocks += 1
        if self.level > self.silence_rms:
            self.heard_at = time.monotonic()

    def silent_for(self, now: float | None = None) -> float:
        """Seconds since sound was last heard (or since listening began)."""
        now = time.monotonic() if now is None else now
        return max(0.0, now - max(self.started_at, self.heard_at or 0.0))

    def _callback(self, indata, frames, time_info, status):  # sounddevice thread
        mono = indata.mean(axis=1) if indata.ndim > 1 else indata
        self._note_block(mono)
        self._q.put(mono.astype(np.float32).copy())

    def stop(self) -> None:
        self._stop.set()

    def __iter__(self) -> Iterator[np.ndarray]:
        with _sd().InputStream(device=self.device, channels=1, samplerate=self.sr,
                               dtype="float32", blocksize=int(self.sr * 0.1),
                               callback=self._callback) as stream:
            self._stream = stream
            self.started_at = time.monotonic()
            yield from self._windows()

    def _windows(self) -> Iterator[np.ndarray]:
        """Every hop, the latest `window` of audio. If transcribing a window took longer
        than a hop (a slow machine), everything captured meanwhile is taken at once and
        only the newest window is yielded: the live text skips ahead rather than falling
        further and further behind. The sink (the recording) still gets every block."""
        buf = np.zeros(0, dtype=np.float32)
        since_last = 0
        while not self._stop.is_set():
            try:
                blocks = [self._q.get(timeout=0.5)]
            except queue.Empty:
                if self._ended.is_set():
                    return
                if self._stream is not None and getattr(self._stream, "active", True) is False \
                        and not self._stop.is_set():
                    raise InputLost("The audio input stopped")
                continue
            while True:
                try:
                    blocks.append(self._q.get_nowait())
                except queue.Empty:
                    break
            for block in blocks:
                if self.sink:
                    self.sink(block)
            buf = np.concatenate([buf, *blocks])[-self.window_n:]
            since_last += sum(len(b) for b in blocks)
            if since_last >= self.hop_n and len(buf) >= min(self.hop_n * 2, self.window_n):
                if since_last > self.window_n:  # audio between windows never transcribed live
                    self.skipped += (since_last - self.window_n) / self.sr
                since_last = 0
                yield buf.copy()


class FileAudioSource(AudioWindows):
    """A recording played into the live pipeline at real speed, as if it came from the desk.

    Same interface and same windowing as the mic (`AudioWindows`): blocks go to the sink (the
    recording) as they "arrive", every hop the latest window is yielded, and if transcribing
    falls behind the audio that piled up is skipped, counted in `skipped`. Only where the
    blocks come from differs. Iteration ends when the file does. `speed` > 1 is for tests."""

    BLOCK_SECONDS = 0.1  # what the sounddevice stream delivers

    def __init__(self, path, sample_rate: int = 16_000, window: float = 6.0, hop: float = 3.0,
                 sink=None, speed: float = 1.0, loader=None, silence_rms: float = 0.0):
        super().__init__(None, sample_rate, window, hop, sink, silence_rms)
        self.path = str(path)
        self.speed = speed
        self._loader = loader or load_audio
        self._audio: np.ndarray | None = None
        self.duration = 0.0  # seconds in the file (known after prepare())
        self.position = 0.0  # seconds of it played so far

    def prepare(self) -> float:
        """Decode the whole file to 16 kHz mono (slow for a long file, so the caller does it
        before the service clock starts). Returns its length in seconds."""
        if self._audio is None:
            self._audio = np.asarray(self._loader(self.path, self.sr), dtype=np.float32)
            self.duration = len(self._audio) / self.sr
        return self.duration

    def _feed(self) -> None:
        """Deliver the file block by block on the real-time clock (no later than the mic
        would), then mark the input finished."""
        block_n = max(1, int(self.sr * self.BLOCK_SECONDS))
        start = time.monotonic()
        try:
            for i in range(0, len(self._audio), block_n):
                if self._stop.is_set():
                    return
                if self.speed != float("inf"):
                    due = start + (i + block_n) / self.sr / self.speed
                    wait = due - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                block = self._audio[i:i + block_n]
                self._note_block(block)
                self._q.put(block.copy())
                self.position = min(self.duration, (i + len(block)) / self.sr)
        finally:
            self._ended.set()

    def __iter__(self) -> Iterator[np.ndarray]:
        self.prepare()
        self.started_at = time.monotonic()
        threading.Thread(target=self._feed, daemon=True, name="file-audio").start()
        yield from self._windows()


def file_windows(path: str, sample_rate: int = 16_000, window: float = 6.0,
                 hop: float = 3.0) -> Iterator[tuple[float, np.ndarray]]:
    """Same windowing over a recording. Yields (end_time_seconds, window)."""
    audio = load_audio(path, sample_rate)
    w, h = int(window * sample_rate), int(hop * sample_rate)
    for end in range(h * 2, len(audio) + h, h):
        end = min(end, len(audio))
        yield end / sample_rate, audio[max(0, end - w):end]


class AudioUnreadable(ValueError):
    """The file is not audio we can decode (damaged, empty, not a sound file). Not a speech-model
    problem: no backup model would do better."""


def load_audio(path: str, sample_rate: int = 16_000) -> np.ndarray:
    """Any audio/video file as mono float32 at `sample_rate`. Our own recordings (16-bit WAV at
    that rate) are read directly; everything else is decoded and resampled with PyAV, which
    bundles its own FFmpeg libraries (no `ffmpeg` command needed, so it works from the Dock)."""
    if str(path).lower().endswith(".wav"):
        wav = _read_wav(path, sample_rate)
        if wav is not None:
            return wav
    try:
        return _decode(path, sample_rate)
    except ImportError:
        raise
    except Exception as e:  # noqa: BLE001  av.error.*, missing file...
        raise AudioUnreadable(f"Couldn't read {Path(path).name} as audio ({e})") from e


def _decode(path, sample_rate: int) -> np.ndarray:
    """PyAV: decode frame by frame and resample each to mono float32 as it comes, so a long
    96 kHz file is never held in memory at its full rate (same approach as faster-whisper)."""
    import av  # lazy

    resampler = None
    chunks: list[np.ndarray] = []

    def keep(frames) -> None:
        for out in frames:  # (channels, n): averaged like the mic, not FFmpeg's -3 dB sum
            chunks.append(out.to_ndarray().mean(axis=0, dtype=np.float32))
    with av.open(str(path), metadata_errors="ignore") as container:
        if not container.streams.audio:
            raise ValueError("no sound in it")
        for frame in container.decode(audio=0):
            if resampler is None:
                resampler = av.AudioResampler(format="fltp", layout=frame.layout.name,
                                              rate=sample_rate)
            keep(resampler.resample(frame))
        if resampler is not None:
            keep(resampler.resample(None))  # flush what the resampler still holds
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def _read_wav(path: str, sample_rate: int) -> np.ndarray | None:
    """16-bit PCM WAV already at `sample_rate` (our own recordings) with no decoder at all.
    None for anything else (24-bit, 48/96 kHz...): the caller decodes and resamples it properly."""
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2 or w.getframerate() != sample_rate:
                return None
            channels = w.getnchannels()
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    except (wave.Error, EOFError, OSError):
        return None
    audio = pcm.astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio[: len(audio) // channels * channels].reshape(-1, channels).mean(axis=1)
    return audio.astype(np.float32, copy=False)
