"""Transcribe the recording while the service is still going, so Stop only has a short
tail left (minutes, not hours, on an older Intel Mac).

While the WAV grows (data/logs/<start>.wav, position == service clock) a low-priority
worker process cuts it into ~5 minute chunks at a quiet point (so no word is split),
transcribes each with the same model and beam search as the after-service pass, and saves
the words after every chunk in <start>.partial.jsonl + <start>.partial.json. On Stop only
what is left is transcribed. A missing, corrupt or mismatched state means "start again from
zero", i.e. exactly the old whole-file pass.

The worker is a separate process so that it can be paused instantly (SIGSTOP) whenever the
live transcript falls behind: live always wins.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

import numpy as np

from .transcript import Segment

log = logging.getLogger("scripture")

HEADER_BYTES = 44
STATE_VERSION = 1
RECENT_WORDS = 40  # how much of the previous chunk is handed to Whisper as its prompt

# (audio, prompt) -> segments with times relative to the start of `audio`
ChunkTranscriber = Callable[[np.ndarray, str], list]


# --------------------------------------------------------------------- the WAV

def wav_sample_rate(path: Path) -> int:
    with Path(path).open("rb") as f:
        head = f.read(HEADER_BYTES)
    return struct.unpack("<I", head[24:28])[0] if len(head) == HEADER_BYTES else 0


def wav_seconds(path: Path) -> float:
    """Length from the file size (the header is only patched every few seconds)."""
    p = Path(path)
    sr = wav_sample_rate(p)
    return max(0, p.stat().st_size - HEADER_BYTES) / 2 / sr if sr else 0.0


def read_pcm(path: Path, start: float, end: float) -> np.ndarray:
    """float32 samples for [start, end) seconds of a 16-bit mono WAV."""
    sr = wav_sample_rate(path)
    first = int(round(start * sr))
    count = max(0, int(round(end * sr)) - first)
    with Path(path).open("rb") as f:
        f.seek(HEADER_BYTES + first * 2)
        raw = f.read(count * 2)
    return np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32767.0


def find_quiet_point(pcm: np.ndarray, sr: int, target: float, radius: float,
                     window: float = 0.5, step: float = 0.1) -> float:
    """Second (in `pcm`) of the quietest `window` seconds within target +- radius; among
    equally quiet places (all of a long pause) the one closest to `target`."""
    w, hop = max(1, int(window * sr)), max(1, int(step * sr))
    lo = max(0, int((target - radius) * sr) - w // 2)
    hi = min(len(pcm), int((target + radius) * sr) + w // 2)
    best, best_rms, best_dist = target, None, None
    for s in range(lo, max(lo + 1, hi - w + 1), hop):
        block = pcm[s:s + w]
        if not len(block):
            break
        level = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
        centre = (s + len(block) / 2) / sr
        dist = abs(centre - target)
        if best_rms is None or level < best_rms - 1e-4:
            best, best_rms, best_dist = centre, level, dist
        elif level <= best_rms + 1e-4 and dist < best_dist:  # as quiet, but closer
            best, best_dist = centre, dist
            best_rms = min(best_rms, level)
    return best


# ----------------------------------------------------------------- the state

def state_path_for(wav: Path) -> Path:
    return Path(wav).with_suffix(".partial.json")


def segments_path_for(wav: Path) -> Path:
    return Path(wav).with_suffix(".partial.jsonl")


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


class IncrementalTranscriber:
    """Transcribes a growing WAV chunk by chunk. `advance()` does whatever is ready."""

    def __init__(self, wav: Path, chunker: ChunkTranscriber, state_path: Path | None = None,
                 key: str = "", chunk_seconds: float = 300.0, search_seconds: float = 30.0,
                 prompt: str = "", tail_chunker: ChunkTranscriber | None = None):
        self.wav = Path(wav)
        self.chunker = chunker
        self.tail_chunker = tail_chunker or chunker  # used for the final (after Stop) work
        self.state_path = Path(state_path or state_path_for(self.wav))
        self.segments_path = self.state_path.with_suffix(".jsonl")
        self.key = key
        self.chunk = chunk_seconds
        self.search = search_seconds
        self.prompt = prompt
        self.done = 0.0
        self.segments: list[Segment] = []
        self._load()

    # -------------------------------------------------------------- persistence

    def _load(self) -> None:
        """Trust saved progress only if it is well-formed, for this model, and fits the WAV."""
        try:
            st = json.loads(self.state_path.read_text())
            if (st["version"] != STATE_VERSION or st["key"] != self.key
                    or st["sample_rate"] != wav_sample_rate(self.wav)):
                return
            done, count = float(st["done"]), int(st["segments"])
            lines = self.segments_path.read_text().splitlines()[:count]
            if done < 0 or len(lines) != count or done > wav_seconds(self.wav) + 0.5:
                return
            segs = [Segment(float(d["start"]), float(d["end"]), str(d["text"]))
                    for d in map(json.loads, lines)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return
        self.done, self.segments = done, segs

    def _save(self) -> None:
        _atomic_write(self.segments_path, "".join(
            json.dumps({"start": s.start, "end": s.end, "text": s.text}) + "\n"
            for s in self.segments))
        _atomic_write(self.state_path, json.dumps({
            "version": STATE_VERSION, "key": self.key, "done": self.done,
            "segments": len(self.segments), "sample_rate": wav_sample_rate(self.wav)}))

    # ---------------------------------------------------------------- the work

    def _prompt(self) -> str:
        recent = " ".join(" ".join(s.text for s in self.segments).split()[-RECENT_WORDS:])
        return f"{self.prompt} {recent}".strip()

    def _next_cut(self, available: float, final: bool) -> float | None:
        """Where the next chunk ends, or None if there isn't enough audio yet."""
        if final and available - self.done < self.chunk + self.search:
            return available  # the tail, in one piece
        if available < self.done + self.chunk + self.search:
            return None
        lo = self.done + self.chunk - self.search
        pcm = read_pcm(self.wav, lo, self.done + self.chunk + self.search)
        cut = lo + find_quiet_point(pcm, wav_sample_rate(self.wav), self.search, self.search)
        return max(cut, self.done + 1.0)

    def advance(self, final: bool = False) -> int:
        """Transcribe every chunk that is ready (all the rest, if `final`); returns how many
        chunks were done. Progress is saved after each, so a crash loses at most one chunk."""
        n = 0
        while True:
            available = wav_seconds(self.wav)
            cut = self._next_cut(available, final)
            if cut is None or cut - self.done < 0.05:
                return n
            audio = read_pcm(self.wav, self.done, cut)
            chunker = self.tail_chunker if final else self.chunker
            found = chunker(audio, self._prompt())
            self.segments = stitch(self.segments, [
                Segment(self.done + s.start, self.done + s.end, s.text) for s in found])
            self.done = cut
            self._save()
            n += 1


def stitch(prev: list[Segment], new: list[Segment]) -> list[Segment]:
    """Join a chunk's segments (already on the service clock) onto the earlier ones, with
    the same clean-up as the whole-file pass (empty/stock-hallucination/repeated lines)."""
    from .offline import clean_segments
    return clean_segments([*prev, *new])


# ------------------------------------------------- keeping live ahead of us

class LiveGovernor:
    """Decides whether the live transcript is behind. Behind = a window took longer than
    the hop, or live had to skip audio; it stays behind until `calm_seconds` of keeping up."""

    def __init__(self, hop_seconds: float, calm_seconds: float = 30.0, clock=time.monotonic):
        self.hop = hop_seconds
        self.calm = calm_seconds
        self.clock = clock
        self._skipped = 0.0
        self._last_bad: float | None = None

    def observe(self, step_seconds: float, skipped: float) -> bool:
        if step_seconds > self.hop or skipped > self._skipped:
            self._last_bad = self.clock()
        self._skipped = max(self._skipped, skipped)
        return self._last_bad is not None and self.clock() - self._last_bad < self.calm


class BackgroundProcess:
    """The worker process; pausing it is SIGSTOP/SIGCONT so live gets the CPU at once."""

    def __init__(self, proc):
        self.proc = proc
        self.paused = False

    @classmethod
    def spawn(cls, wav: Path, prompt: str = "") -> "BackgroundProcess":
        """`prompt`: Whisper's prompt (the usual one plus the word list). The worker is a
        separate process, so it is handed the words rather than reading settings."""
        cmd = [sys.executable, "-m", "app.incremental", str(wav)]
        if prompt:
            cmd += ["--prompt", prompt]
        proc = subprocess.Popen(cmd, cwd=Path(__file__).resolve().parent.parent)
        return cls(proc)

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def set_paused(self, paused: bool) -> None:
        if paused == self.paused or not self.alive:
            return
        self.proc.send_signal(signal.SIGSTOP if paused else signal.SIGCONT)
        self.paused = paused

    def stop(self) -> None:
        if not self.alive:
            return
        self.set_paused(False)  # a stopped process can't act on SIGTERM
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            self.proc.kill()


# ------------------------------------------------------------------ the worker

def run_worker(wav: Path, make_chunker=None, poll_seconds: float = 10.0,
               prompt: str | None = None) -> None:
    """Entry point of the background process: work through the growing recording until
    killed. Runs at the lowest priority, with the live (half-cores) thread count."""
    from . import offline
    from .config import settings
    from . import transcribe as t

    if hasattr(os, "nice"):
        try:
            os.nice(19)
        except OSError:
            pass
    from . import words
    prompt = words.effective_prompt() if prompt is None else prompt
    chunker = (make_chunker or offline.make_chunk_transcriber)(t.cpu_threads(live=True), False)
    # progress is saved under the model that really loaded: a backup's chunks are never
    # mixed into another model's transcript (the tail pass finds them by that key)
    inc = IncrementalTranscriber(wav, chunker, key=offline.state_key(getattr(chunker, "model", None), prompt),
                                 chunk_seconds=settings.background_chunk_seconds,
                                 search_seconds=settings.background_search_seconds,
                                 prompt=prompt)
    parent = os.getppid()
    while os.getppid() == parent:  # exit if the app died
        if not inc.advance():
            time.sleep(poll_seconds)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = sys.argv[1:]
    given = args[args.index("--prompt") + 1] if "--prompt" in args else None
    run_worker(Path(args[0]), prompt=given)
