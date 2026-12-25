"""The after-Stop speech filter: which stretches are kept, and putting Whisper's times back on
the recording's own clock. No model and no network: the model's probabilities are given."""
import hashlib
import sys
import types

import numpy as np
import pytest

from app import speech
from app.config import settings
from app.transcript import Segment

SR = 16_000
FRAME = speech.FRAME / SR  # 0.032 s


def probs(*runs):
    """probs((10, 0.0), (5, 0.9)): seconds and speech probability."""
    return np.concatenate([np.full(int(round(s / FRAME)), p, dtype=np.float32) for s, p in runs])


def test_long_gaps_are_removed_and_speech_is_padded():
    p = probs((10, 0.0), (20, 0.9), (30, 0.0), (5, 0.9), (10, 0.0))
    keep = speech.keep_spans(p, 75 * SR, pad=0.8, min_gap=2.0)
    assert len(keep) == 2
    assert keep[0] == pytest.approx((9.2, 30.8), abs=0.1)
    assert keep[1] == pytest.approx((59.2, 65.8), abs=0.1)


def test_short_gaps_and_quiet_speech_are_kept():
    p = probs((5, 0.9), (1.5, 0.0), (5, 0.4), (3.0, 0.0), (5, 0.9))
    # 3 s of quiet less 0.8 s of padding each side leaves under 2 s: not worth removing
    assert len(speech.keep_spans(p, len(p) * speech.FRAME, pad=0.8, min_gap=2.0)) == 1


def test_speech_at_the_very_start_and_end_stays_inside_the_file():
    p = probs((3, 0.9), (20, 0.0), (3, 0.9))
    n = len(p) * speech.FRAME
    keep = speech.keep_spans(p, n, pad=0.8, min_gap=2.0)
    assert keep[0][0] == 0.0 and keep[-1][1] == pytest.approx(n / SR, abs=0.01)


def test_no_speech_no_spans():
    assert speech.keep_spans(probs((30, 0.02)), 30 * SR) == []


# ------------------------------------------------------------ the clock

KEEP = [(10.0, 20.0), (50.0, 60.0), (100.0, 110.0)]  # compact: 0-10, 10-20, 20-30


def test_compact_audio_is_the_kept_stretches_in_order():
    audio = np.arange(120 * SR, dtype=np.float32)
    out = speech.compact(audio, KEEP)
    assert len(out) == 30 * SR
    assert out[0] == 10 * SR and out[10 * SR] == 50 * SR and out[20 * SR] == 100 * SR


@pytest.mark.parametrize("compact, original", [
    ((1.0, 4.0), (11.0, 14.0)),  # inside the first stretch
    ((0.0, 3.0), (10.0, 13.0)),  # very start
    ((27.0, 30.0), (107.0, 110.0)),  # very end
    ((12.0, 18.0), (52.0, 58.0)),
    ((7.0, 10.0), (17.0, 20.0)),  # ends exactly at a removed gap: stays before it
    ((10.0, 13.0), (50.0, 53.0)),  # starts exactly at one: goes after it
    ((9.7, 14.0), (50.0, 54.0)),  # only the padding is before the gap: the words are after it
    ((6.0, 10.3), (16.0, 20.0)),  # only the padding is after the gap: the words are before it
    ((6.0, 14.0), (16.0, 54.0)),  # really heard across the joint
    ((29.0, 33.0), (109.0, 110.0)),  # Whisper ran past the end
])
def test_segment_times_go_back_to_the_recording_clock(compact, original):
    [got] = speech.restore([Segment(*compact, "x")], KEEP, pad=0.8)
    assert (got.start, got.end) == pytest.approx(original)


def test_a_segment_wholly_past_the_end_is_dropped():
    assert speech.restore([Segment(30.0, 31.0, "x")], KEEP, pad=0.8) == []


# ------------------------------------------------------------ choosing what to hand Whisper

def _fake_probs(monkeypatch, p):
    monkeypatch.setattr(speech, "probabilities", lambda audio, path=None: p)


def _noise(seconds, level=0.1):
    return np.random.default_rng(0).uniform(-level, level, int(seconds * SR)).astype(np.float32)


def test_filter_returns_the_shorter_audio_and_its_map(monkeypatch):
    _fake_probs(monkeypatch, probs((10, 0.0), (20, 0.9), (30, 0.0)))
    f = speech.filter_audio(_noise(60))
    assert f.keep and len(f.audio) < 24 * SR


@pytest.mark.parametrize("why", ["missing model", "error", "almost no speech"])
def test_filter_falls_back_to_the_full_audio_and_says_why(monkeypatch, caplog, tmp_path, why):
    audio = _noise(120)
    if why == "missing model":
        monkeypatch.setattr(speech, "MODEL", tmp_path / "nope.onnx")
    elif why == "error":
        monkeypatch.setattr(speech, "probabilities", lambda a, path=None: 1 / 0)
    else:
        _fake_probs(monkeypatch, probs((2, 0.9), (118, 0.0)))
    with caplog.at_level("WARNING", logger="scripture"):
        f = speech.filter_audio(audio)
    assert f.audio is audio and f.keep is None
    assert "speech filter" in caplog.text.lower()


def test_digital_silence_is_nothing_to_transcribe(monkeypatch):
    _fake_probs(monkeypatch, probs((30, 0.0)))
    f = speech.filter_audio(np.zeros(30 * SR, dtype=np.float32))
    assert len(f.audio) == 0 and f.keep == []
    assert len(speech.filter_audio(np.zeros(0, dtype=np.float32)).audio) == 0


def test_shipped_model_is_the_recorded_one():
    source = (speech.MODEL.parent / "SOURCE.txt").read_text()
    assert hashlib.sha256(speech.MODEL.read_bytes()).hexdigest() in source
    assert "MIT" in (speech.MODEL.parent / "LICENSE").read_text()


def test_model_wrapper_feeds_512_samples_with_64_of_context_and_carries_the_state(monkeypatch):
    seen = []

    class Session:
        def __init__(self, *a, **k):
            pass

        def run(self, _out, feed):
            seen.append(feed)
            return [np.array([[0.5]], dtype=np.float32), feed["state"] + 1]

    class Options:
        pass
    monkeypatch.setitem(sys.modules, "onnxruntime",
                        types.SimpleNamespace(InferenceSession=Session, SessionOptions=Options))
    audio = np.arange(1100, dtype=np.float32)
    assert len(speech.probabilities(audio)) == 3
    assert all(f["input"].shape == (1, 576) and f["sr"] == 16000 for f in seen)
    assert (seen[0]["input"][0, :64] == 0).all()
    assert (seen[1]["input"][0, :64] == audio[448:512]).all()
    assert seen[2]["input"][0, -1] == 0  # the last part-chunk is zero-padded
    assert seen[2]["state"].shape == (2, 1, 128) and (seen[2]["state"] == 2).all()


# ------------------------------------------------------------ in the whole-file pass

@pytest.fixture
def mlx(monkeypatch):
    calls = []

    def transcribe(audio, **kw):
        calls.append((audio, kw))
        return {"segments": [{"start": 1.0, "end": 4.0, "text": " Grace to you."},
                             {"start": 25.0, "end": 27.0, "text": " And peace."}]}
    monkeypatch.setitem(sys.modules, "mlx_whisper", types.SimpleNamespace(transcribe=transcribe))
    return calls


def test_whole_file_pass_filters_and_keeps_recording_times(monkeypatch, mlx):
    from app import offline
    monkeypatch.setattr(offline, "_decode", lambda path: _noise(90))
    _fake_probs(monkeypatch, probs((20, 0.9), (50, 0.0), (20, 0.9)))
    out = offline.transcribe_full("x.wav", "m")
    assert len(mlx[0][0]) < 45 * SR
    assert out[0].start == pytest.approx(1.0)
    assert out[1].start == pytest.approx(25 - 20.8 + 69.2, abs=0.1)


def test_whole_file_pass_with_the_filter_off(monkeypatch, mlx):
    from app import offline
    audio = _noise(30)
    monkeypatch.setattr(offline, "_decode", lambda path: audio)
    monkeypatch.setattr(settings, "speech_filter", False)
    monkeypatch.setattr(speech, "probabilities", lambda a, path=None: 1 / 0)
    offline.transcribe_full("x.wav", "m")
    assert mlx[0][0] is audio


def test_a_silent_file_gives_an_empty_transcript_without_calling_whisper(monkeypatch, mlx):
    from app import offline
    monkeypatch.setattr(offline, "_decode", lambda path: np.zeros(20 * SR, dtype=np.float32))
    _fake_probs(monkeypatch, probs((20, 0.0)))
    assert offline.transcribe_full("x.wav", "m") == []
    assert mlx == []


def test_optional_whisper_filters_are_passed_through(monkeypatch, mlx):
    from app import offline
    monkeypatch.setattr(offline, "_decode", lambda path: _noise(30))
    monkeypatch.setattr(settings, "speech_filter", False)
    offline.transcribe_full("x.wav", "m")
    assert "hallucination_silence_threshold" not in mlx[-1][1]
    assert mlx[-1][1]["condition_on_previous_text"] is False
    monkeypatch.setattr(settings, "whisper_condition_on_previous", True)
    monkeypatch.setattr(settings, "whisper_hallucination_silence", 2.0)
    offline.transcribe_full("x.wav", "m")
    kw = mlx[-1][1]
    assert kw["condition_on_previous_text"] is True
    assert kw["word_timestamps"] is True and kw["hallucination_silence_threshold"] == 2.0


def test_dropping_low_quality_segments_is_off_by_default(monkeypatch):
    from app import offline
    bad = [{"start": 0, "end": 2, "text": "Mumble mumble here.", "avg_logprob": -1.4},
           {"start": 2, "end": 4, "text": "Loop loop looping now.", "compression_ratio": 3.0},
           {"start": 4, "end": 6, "text": "Clear words.", "avg_logprob": -0.2}]
    monkeypatch.setitem(sys.modules, "mlx_whisper",
                        types.SimpleNamespace(transcribe=lambda a, **k: {"segments": bad}))
    monkeypatch.setattr(offline, "_decode", lambda path: _noise(10))
    monkeypatch.setattr(settings, "speech_filter", False)
    assert len(offline.transcribe_full("x.wav", "m")) == 3
    monkeypatch.setattr(settings, "whisper_drop_bad_segments", True)
    assert [s.text for s in offline.transcribe_full("x.wav", "m")] == ["Clear words."]
