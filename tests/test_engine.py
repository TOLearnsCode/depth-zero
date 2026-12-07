"""Engine choice (MLX on Apple Silicon, faster-whisper on Intel) and the live audio
skipping ahead on a slow machine. faster_whisper is replaced by a stand-in."""
import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest

from app import transcribe as t
from app.audio import AudioWindows
from app.config import settings
from app.offline import transcribe_full


@pytest.mark.parametrize("system,machine,expected", [
    ("Darwin", "arm64", "mlx"),     # M1/M2/M3/M4
    ("Darwin", "x86_64", "faster"),  # Intel Mac
    ("Windows", "AMD64", "faster"),
])
def test_auto_engine_follows_the_chip(monkeypatch, system, machine, expected):
    monkeypatch.setattr(t.platform, "system", lambda: system)
    monkeypatch.setattr(t.platform, "machine", lambda: machine)
    assert t.engine("auto") == expected
    assert t.engine("mlx") == "mlx"  # explicit setting wins
    with pytest.raises(ValueError):
        t.engine("whisperx")


def test_intel_defaults_light_live_and_accurate_after(monkeypatch):
    monkeypatch.setattr(settings, "whisper_engine", "faster")
    monkeypatch.setattr(settings, "cpu_threads", 0)
    monkeypatch.setattr(t.os, "cpu_count", lambda: 4)
    assert (t.live_model(), t.final_model()) == ("small.en", "large-v3-turbo")
    assert t.cpu_threads() == 2  # half, the rest left for OBS
    assert t.describe() == "faster-whisper, 2 CPU threads: small.en live, large-v3-turbo after the service"
    monkeypatch.setattr(settings, "final_model", "large-v3")
    assert t.final_model() == "large-v3"
    monkeypatch.setattr(settings, "whisper_engine", "mlx")
    monkeypatch.setattr(settings, "final_model", None)
    assert t.live_model() == t.final_model() == "mlx-community/whisper-large-v3-turbo"


class FakeModel:
    calls: list = []

    def __init__(self, model, **kw):
        self.name, self.kw = model, kw

    def transcribe(self, audio, **kw):
        FakeModel.calls.append((self.name, self.kw, kw))
        seg = lambda a, b, text, p=0.1: SimpleNamespace(start=a, end=b, text=text, no_speech_prob=p)  # noqa: E731
        return iter([seg(0, 3, " For God so loved the world, "), seg(3, 4, "music", 0.95),
                     seg(4, 6, " that he gave his only begotten Son.")]), None


@pytest.fixture
def fake_faster(monkeypatch):
    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    FakeModel.calls = []
    return FakeModel


def test_faster_live_is_int8_greedy_and_filters_non_speech(monkeypatch, fake_faster):
    monkeypatch.setattr(settings, "whisper_engine", "faster")
    monkeypatch.setattr(settings, "cpu_threads", 3)
    tr = t.make_transcriber()
    assert isinstance(tr, t.FasterWhisperTranscriber)
    assert tr.model.kw == {"device": "cpu", "compute_type": "int8", "cpu_threads": 3}
    text = tr.transcribe(np.zeros(16000, dtype=np.float32), prompt="A church sermon.")
    assert text == "For God so loved the world, that he gave his only begotten Son."
    kw = fake_faster.calls[-1][2]
    assert kw["beam_size"] == 1 and kw["initial_prompt"] == "A church sermon." and kw["language"] == "en"


def test_faster_whole_recording_uses_beam_search_and_skips_music(fake_faster, tmp_path, monkeypatch):
    monkeypatch.setattr("app.offline._has", lambda m: True)
    segs = transcribe_full(tmp_path / "x.wav", "large-v3-turbo", engine="faster", threads=2)
    assert [(s.start, s.end, s.text) for s in segs] == [
        (0.0, 3.0, "For God so loved the world,"), (4.0, 6.0, "that he gave his only begotten Son.")]
    name, model_kw, kw = fake_faster.calls[-1]
    assert name == "large-v3-turbo" and model_kw["cpu_threads"] == 2
    assert kw["beam_size"] == 5 and kw["vad_filter"] is True


def test_slow_machine_skips_ahead_but_records_everything():
    """Transcribing took 3 s on a 0.5 s hop: the next window is the newest audio, not
    a backlog, and the recording still gets every block."""
    recorded = []
    aw = AudioWindows(None, sample_rate=10, window=2.0, hop=0.5, sink=recorded.append)
    blocks = [np.full(1, i, dtype=np.float32) for i in range(30)]  # 30 x 0.1 s
    for b in blocks:
        aw._q.put(b)
    win = next(aw._windows())
    aw.stop()
    assert len(recorded) == 30
    assert win.tolist() == list(range(10, 30))  # the last 2 s only
    assert aw.skipped == pytest.approx(1.0)  # 3 s captured, 2 s window: 1 s not live


def test_old_macos_without_onnxruntime_still_transcribes(fake_faster, tmp_path, monkeypatch):
    """macOS 10.13/10.14 have no onnxruntime: no silence filter, but no failure."""
    monkeypatch.setattr("app.offline._has", lambda m: m != "onnxruntime")
    assert len(transcribe_full(tmp_path / "x.wav", "large-v3-turbo", engine="faster")) == 2
    assert fake_faster.calls[-1][2]["vad_filter"] is False
