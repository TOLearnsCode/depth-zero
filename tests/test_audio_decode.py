"""Decoding recordings without the `ffmpeg` command (Scripture.app from the Dock has no
Homebrew on its PATH): PyAV for anything that isn't already a 16 kHz 16-bit WAV, and MLX is
only ever handed decoded samples. Fixtures are written in tmp_path; no models."""
import logging
import sys
import types
import wave

import numpy as np
import pytest

from app import offline
from app import transcribe as t
from app.audio import AudioUnreadable, load_audio


def _write_wav(path, audio: np.ndarray, rate: int, width: int) -> None:
    """`audio` (frames, channels) in -1..1 as a PCM WAV of `width` bytes per sample."""
    frames, channels = audio.shape
    full = 2 ** (8 * width - 1) - 1
    ints = np.round(audio * full).astype("<i4")
    raw = ints.reshape(-1).view(np.uint8).reshape(-1, 4)[:, :width].tobytes()  # little-endian
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(raw)


def _tone(freq: float, seconds: float, rate: int, amp: float = 0.5) -> np.ndarray:
    n = int(seconds * rate)
    return amp * np.sin(2 * np.pi * freq * np.arange(n) / rate)


def test_24_bit_48_khz_stereo_wav_is_decoded_to_16_khz_mono(tmp_path):
    """The owner's sermon exports: 24-bit, not 16 kHz, stereo. Used to need ffmpeg."""
    tone = _tone(440, 2.0, 48_000)
    path = tmp_path / "sermon.wav"
    _write_wav(path, np.stack([tone, tone], axis=1), 48_000, 3)
    out = load_audio(str(path), 16_000)
    assert out.dtype == np.float32
    assert len(out) == pytest.approx(32_000, abs=200)
    mid = out[2000:-2000]
    assert np.abs(mid).max() == pytest.approx(0.5, abs=0.03)


def test_resampling_filters_out_what_16_khz_cannot_hold(tmp_path):
    """A 12 kHz tone at 48 kHz must vanish, not fold back to 4 kHz (np.interp did that)."""
    path = tmp_path / "hiss.wav"
    _write_wav(path, _tone(12_000, 1.0, 48_000)[:, None], 48_000, 2)
    out = load_audio(str(path), 16_000)
    assert np.sqrt(np.mean(out[1000:-1000] ** 2)) < 0.02  # was ~0.35 aliased


def test_our_own_16_khz_wav_is_read_without_pyav(tmp_path, monkeypatch):
    path = tmp_path / "service.wav"
    _write_wav(path, _tone(300, 1.0, 16_000)[:, None], 16_000, 2)
    monkeypatch.setitem(sys.modules, "av", None)  # importing av would now fail
    out = load_audio(str(path), 16_000)
    assert len(out) == 16_000


def test_a_file_that_is_not_audio_says_so(tmp_path):
    path = tmp_path / "notes.m4a"
    path.write_bytes(b"this is not a sound file" * 100)
    with pytest.raises(AudioUnreadable, match="notes.m4a"):
        load_audio(str(path))


def _fake_mlx(monkeypatch, seen: list):
    pkg = types.ModuleType("mlx_whisper")

    def transcribe(audio, **kw):
        seen.append(audio)
        return {"segments": [{"start": 0.0, "end": 1.0, "text": " In the beginning."}]}
    pkg.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "mlx_whisper", pkg)


@pytest.mark.parametrize("name,rate,width", [("ours.wav", 16_000, 2), ("desk.wav", 96_000, 3)])
def test_mlx_whole_file_pass_never_gets_a_path(tmp_path, monkeypatch, name, rate, width):
    """mlx_whisper reads a path by running `ffmpeg`, which the Dock app can't find: every
    Stop on the M4 failed. It must always get samples."""
    seen = []
    _fake_mlx(monkeypatch, seen)
    path = tmp_path / name
    _write_wav(path, _tone(300, 1.0, rate)[:, None], rate, width)
    segs = offline.transcribe_full(path, "m", engine="mlx")
    assert [s.text for s in segs] == ["In the beginning."]
    assert isinstance(seen[0], np.ndarray) and seen[0].dtype == np.float32
    assert len(seen[0]) == pytest.approx(16_000, abs=200)


def test_an_unreadable_recording_does_not_walk_the_backup_models(tmp_path, monkeypatch, caplog):
    """A decode failure is not a speech-model failure: raise it at once, don't try backups
    and don't log 'speech model could not be loaded'."""
    seen = []
    _fake_mlx(monkeypatch, seen)
    monkeypatch.setattr(t, "final_chain", lambda: [("mlx", "a"), ("mlx", "b")])
    path = tmp_path / "broken.m4a"
    path.write_bytes(b"\0" * 4096)
    with caplog.at_level(logging.WARNING, logger="scripture"):
        with pytest.raises(AudioUnreadable):
            offline.transcribe_with_settings(path, incremental=False)
    assert not seen
    assert "could not be loaded" not in caplog.text
