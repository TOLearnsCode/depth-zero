"""Skip long stretches without speech before the whole-recording Whisper pass (Apple Silicon).

Without this Whisper invents words over music and silence. Silero VAD (MIT, app/assets/silero/)
runs through onnxruntime on the CPU. It is deliberately cautious: losing preaching is worse than
keeping some music, so speech is padded, only gaps of a couple of seconds or more are removed,
and when anything looks wrong the whole recording is transcribed as before. Whisper sees the
kept stretches joined together; `restore` puts its times back on the recording's own clock."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .transcript import Segment

log = logging.getLogger("scripture")

MODEL = Path(__file__).resolve().parent / "assets" / "silero" / "silero_vad.onnx"
RATE = 16_000
FRAME = 512  # samples per probability (32 ms) at 16 kHz, as the upstream wrapper does it
CONTEXT = 64  # samples of the previous frame the model is given with each new one
THRESHOLD = 0.35  # upstream's default is 0.5; lower keeps quiet speech and speech over music
PAD = 0.8  # seconds kept either side of speech
MIN_GAP = 2.0  # only remove stretches at least this long (after padding)
MIN_SPEECH_SHARE = 0.10  # less speech than this in audio that isn't silent: don't trust it
SILENT_PEAK = 0.002  # no sample above this (-54 dBFS): there is nothing to hear


def probabilities(audio: np.ndarray, path: Path | None = None) -> np.ndarray:
    """Speech probability for each 32 ms of 16 kHz mono audio."""
    import onnxruntime  # lazy

    path = path or MODEL
    opts = onnxruntime.SessionOptions()
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = 1
    session = onnxruntime.InferenceSession(str(path), sess_options=opts,
                                           providers=["CPUExecutionProvider"])
    state = np.zeros((2, 1, 128), dtype=np.float32)
    frame = np.zeros((1, CONTEXT + FRAME), dtype=np.float32)
    sr = np.array(RATE, dtype=np.int64)
    out = np.zeros(-(-len(audio) // FRAME), dtype=np.float32)
    for i in range(len(out)):
        chunk = audio[i * FRAME:(i + 1) * FRAME]
        frame = np.concatenate([frame[:, -CONTEXT:], np.zeros((1, FRAME), dtype=np.float32)], axis=1)
        frame[0, CONTEXT:CONTEXT + len(chunk)] = chunk
        prob, state = session.run(None, {"input": frame, "state": state, "sr": sr})
        out[i] = prob[0, 0]
    return out


def keep_spans(probs: np.ndarray, n_samples: int, threshold: float = THRESHOLD,
               pad: float = PAD, min_gap: float = MIN_GAP) -> list[tuple[float, float]]:
    """(start, end) seconds worth transcribing: speech, padded, gaps shorter than
    `min_gap` closed."""
    speaking = np.concatenate([[False], np.asarray(probs) >= threshold, [False]])
    edges = np.flatnonzero(speaking[1:] != speaking[:-1])
    total = n_samples / RATE
    out: list[tuple[float, float]] = []
    for first, last in zip(edges[::2], edges[1::2]):
        start = max(0.0, first * FRAME / RATE - pad)
        end = min(total, last * FRAME / RATE + pad)
        if out and start - out[-1][1] < min_gap:
            out[-1] = (out[-1][0], end)
        else:
            out.append((float(start), float(end)))
    # not worth a cut at the very beginning or end either
    if out and out[0][0] < min_gap:
        out[0] = (0.0, out[0][1])
    if out and total - out[-1][1] < min_gap:
        out[-1] = (out[-1][0], total)
    return out


def compact(audio: np.ndarray, keep: list[tuple[float, float]]) -> np.ndarray:
    return np.concatenate([audio[int(round(a * RATE)):int(round(b * RATE))] for a, b in keep]
                          or [audio[:0]])


def restore(segments, keep: list[tuple[float, float]], pad: float = PAD) -> list[Segment]:
    """Move segments timed on the joined audio back onto the recording's clock."""
    joints = [0.0]  # where each kept stretch begins in the joined audio
    for a, b in keep:
        joints.append(joints[-1] + (b - a))
    total = joints[-1]

    def stretch(t: float, after: bool) -> int:
        # at a joint exactly: a start belongs to what follows, an end to what came before
        for i in range(len(keep)):
            if t < joints[i + 1] - 1e-6 or (not after and t <= joints[i + 1] + 1e-6):
                return i
        return len(keep) - 1

    def original(t: float, i: int) -> float:
        a, b = keep[i]
        return min(b, max(a, a + t - joints[i]))

    out = []
    for s in segments:
        if s.start >= total - 1e-6:
            continue
        end = min(s.end, total)
        i, j = stretch(s.start, True), stretch(end, False)
        start = s.start
        if j > i:
            # a sliver on one side of a joint is only the padding: the words are on the other
            if joints[i + 1] - start <= pad:
                i += 1
                start = joints[i]
            if j > i and end - joints[j] <= pad:
                end = joints[j]
                j -= 1
        out.append(Segment(original(start, i), original(end, max(i, j)), s.text))
    return out


@dataclass
class Filtered:
    audio: np.ndarray  # what to hand Whisper
    keep: list[tuple[float, float]] | None = None  # None: the audio is untouched


def filter_audio(audio: np.ndarray) -> Filtered:
    """The audio with long non-speech removed, or the audio as it is if anything looks wrong."""
    try:
        return _filter(audio)
    except Exception:  # noqa: BLE001  never lose a transcript to the filter
        log.warning("speech filter unavailable; transcribing the whole recording", exc_info=True)
        return Filtered(audio)


def _filter(audio: np.ndarray) -> Filtered:
    if not len(audio) or float(np.abs(audio).max()) < SILENT_PEAK:
        return Filtered(audio[:0], [])
    total = len(audio) / RATE
    if not MODEL.exists():
        raise FileNotFoundError(f"{MODEL} is missing")
    keep = keep_spans(probabilities(audio), len(audio))
    kept = sum(b - a for a, b in keep)
    if kept < MIN_SPEECH_SHARE * total:
        log.warning("speech filter found only %.0f s of speech in %.0f s, which is not "
                    "believable; transcribing the whole recording", kept, total)
        return Filtered(audio)
    log.info("speech filter: transcribing %.0f s of %.0f s", kept, total)
    if total - kept < 0.01:
        return Filtered(audio)
    return Filtered(compact(audio, keep), keep)
