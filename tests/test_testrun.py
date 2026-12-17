"""'Test with a recording': a file played through the live pipeline at real speed.
Fakes only: no models, no sounddevice, nothing written outside tmp_path."""
import wave

import numpy as np
import pytest

from app.audio import AudioWindows, FileAudioSource, load_audio

SR = 1000  # tiny sample rate keeps the tests fast; the logic does not care


def _tone(seconds: float, sr: int = SR) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return (0.3 * np.sin(2 * np.pi * 5 * t)).astype(np.float32)


def _source(audio, speed=float("inf"), sink=None, window=2.0, hop=0.5):
    return FileAudioSource("sermon.mp3", sample_rate=SR, window=window, hop=hop, sink=sink,
                           speed=speed, loader=lambda path, sr: audio)


# ------------------------------------------------- the same seam as the mic

def test_file_source_is_an_audio_source_like_the_mic():
    assert issubclass(FileAudioSource, AudioWindows)


def test_every_block_reaches_the_recording_and_the_windows_end_with_the_file():
    audio = _tone(10)
    recorded = []
    src = _source(audio, speed=50, sink=recorded.append)  # 50x so the test is quick
    windows = list(src)
    assert windows, "no windows"
    assert all(len(w) <= src.window_n for w in windows)
    assert np.allclose(np.concatenate(recorded), audio)  # the recording gets everything
    assert src.duration == pytest.approx(10.0)
    assert src.position == pytest.approx(10.0)


def test_lag_skips_ahead_exactly_like_live():
    """Everything arrives while the pipeline is busy: only the newest window is
    transcribed and the rest is counted as skipped (the recording still gets it all)."""
    audio = _tone(20)
    recorded = []
    src = _source(audio, sink=recorded.append)
    src.prepare()
    src._feed()  # the whole file arrives at once (the pipeline was stuck on one window)
    windows = list(src._windows())
    assert len(windows) == 1
    assert src.skipped == pytest.approx(20 - 2)
    assert sum(len(b) for b in recorded) == len(audio)


def test_stop_ends_playback_early():
    src = _source(_tone(600), speed=1.0)  # ten minutes at real speed
    it = iter(src)
    next(it)
    src.stop()
    list(it)  # must return, not hang for ten minutes
    assert src.position < 600


def test_realtime_pacing_by_default(monkeypatch):
    now = [1000.0]  # a fake clock that only sleeping moves forward
    sleeps = []
    monkeypatch.setattr("app.audio.time.monotonic", lambda: now[0])
    monkeypatch.setattr("app.audio.time.sleep", lambda s: (sleeps.append(s), now.__setitem__(0, now[0] + s)))
    src = _source(_tone(1.0), speed=1.0)
    src.prepare()
    src._feed()
    assert sum(sleeps) == pytest.approx(1.0, abs=0.15)  # one second of audio, one second of waiting


# ------------------------------------------------------------- decoding

def test_wav_files_decode_without_any_speech_engine(tmp_path):
    audio = _tone(2.0, sr=8000)
    path = tmp_path / "talk.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes((audio * 32767).astype("<i2").tobytes())
    out = load_audio(str(path), 16_000)  # resampled 8 kHz -> 16 kHz
    assert out.dtype == np.float32
    assert len(out) == pytest.approx(32_000, abs=2)
    assert np.abs(out).max() == pytest.approx(0.3, abs=0.02)


# ------------------------------------------------- marked as a test everywhere

def test_a_test_service_says_so_in_its_title_and_log_file(tmp_path):
    import json
    from datetime import datetime

    from app.service_log import ServiceLog

    log = ServiceLog(tmp_path)
    log.start(now=datetime(2026, 12, 13, 10, 30).timestamp(), test=True)
    assert log.date_label() == "TEST - Sunday 13 December 2026"
    assert log.document_title() == "Service — TEST - Sunday 13 December 2026"
    assert log.title().startswith("Service transcript — TEST - Sunday 13 December 2026")
    log.save()
    assert json.loads(next(tmp_path.glob("*.json")).read_text())["test"] is True
    log.start(now=datetime(2026, 12, 20, 10, 30).timestamp())  # the next service is real again
    assert log.test is False and log.date_label() == "Sunday 20 December 2026"


def test_a_test_folder_is_named_test(tmp_path):
    from app.document import build_parts
    from app.package import Sources, save_folder

    src = Sources("TEST - Sunday 13 December 2026", build_parts([], [], []), transcript="x")
    out = save_folder(src, tmp_path, "svc")
    assert out.name == "Transcriptions - TEST - Sunday 13 December 2026"
    assert not (tmp_path / "Transcriptions - Sunday 13 December 2026").exists()
    about = (out / "About these files.txt").read_text()
    assert about.startswith("TEST RUN") and "not a real service" in about


# ------------------------------------------------------------ timing summary

TIMING = dict(file="Sunday sermon.mp3", duration=3492.0, position=3492.0, skipped=41.0,
              steps=2000, step_total=3800.0, step_max=7.5, hop=1.5,
              live_model="small.en", live_backup=False, bg_done=2400.0, final_seconds=860.0,
              final_model="large-v3-turbo", final_backup=False,
              engine="faster-whisper, 2 CPU threads: small.en live, large-v3-turbo after the service",
              machine="macOS x86_64, 4 cores", error=None)


def test_timing_summary_has_the_numbers_the_owner_wants():
    from app.testrun import format_timing

    text = format_timing(TIMING)
    assert "Recording: Sunday sermon.mp3" in text
    assert "Audio length: 58 min 12 s" in text
    assert "Played: 58 min 12 s (all of it)" in text
    assert "Live kept up: NO. Skipped 41 s of audio (1.2%)" in text
    assert "Live window time: 1.9 s on average, 7.5 s slowest (a new window every 1.5 s)" in text
    assert "Live model: small.en" in text
    assert "Background transcript when Stop was pressed: 40 min 0 s of 58 min 12 s (69%)" in text
    assert "Stop to final transcript ready: 14 min 20 s" in text
    assert "Final model: large-v3-turbo" in text
    assert "macOS x86_64, 4 cores" in text


def test_timing_summary_when_live_kept_up_and_stopped_early():
    from app.testrun import format_timing

    text = format_timing({**TIMING, "position": 600.0, "skipped": 0.0, "bg_done": None,
                          "live_model": "base.en", "live_backup": True,
                          "final_seconds": None, "final_model": None, "error": "boom"})
    assert "Played: 10 min 0 s of 58 min 12 s (stopped early)" in text
    assert "Live kept up: yes" in text
    assert "Live model: base.en (backup)" in text
    assert "Background transcript: not used on this Mac" in text
    assert "Final transcript failed: boom" in text


# ----------------------------------------- the whole pipeline, played from a file

import json  # noqa: E402
import time  # noqa: E402

from app import server  # noqa: E402
from app.config import settings  # noqa: E402
from app.detector import Detector  # noqa: E402
from app.incremental import state_path_for  # noqa: E402
from app.offline import Segments  # noqa: E402
from app.service_log import ServiceLog  # noqa: E402
from app.transcribe import FakeTranscriber  # noqa: E402
from app.transcript import Segment  # noqa: E402


class LiveFake(FakeTranscriber):
    model_name, is_backup = "fake-live", False

    def __init__(self, lines=None, delay=0.0):
        super().__init__(lines or ["Turn with me to Romans 8:28 church.", "and we read it together"])
        self.delay = delay

    def transcribe(self, audio, prompt=""):
        time.sleep(self.delay)
        return super().transcribe(audio, prompt)


class FakeBackground:
    """Stands in for the low-priority worker process (app/incremental.py)."""
    alive = True

    def __init__(self, wav):
        self.pauses = []
        state_path_for(wav).write_text(json.dumps({"done": 3.0}))  # what it saved by Stop

    def set_paused(self, paused):
        self.pauses.append(paused)

    def stop(self):
        self.alive = False


@pytest.fixture
def rig(bible, quotes, tmp_path, monkeypatch):
    """A Hub that plays tmp_path/sermon.wav (3 s, 16 kHz) fast, with every model faked."""
    from app import transcribe as t

    monkeypatch.setattr(settings, "window_seconds", 1.0)
    monkeypatch.setattr(settings, "hop_seconds", 0.25)
    monkeypatch.setattr(settings, "background_transcribe", True)
    monkeypatch.setattr(t, "engine", lambda *a: "faster")  # Intel: background worker is used
    monkeypatch.setattr(t, "describe", lambda: "fake engine")
    wav = tmp_path / "sermon.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16_000)
        w.writeframes((_tone(3.0, 16_000) * 32767).astype("<i2").tobytes())
    hub = server.Hub()
    hub.detector = Detector(bible, quotes)
    hub.log = ServiceLog(tmp_path / "logs")
    hub.transcriber_factory = LiveFake
    hub.test_speed = 25.0  # a 3 s file in a fraction of a second
    spawned = []
    monkeypatch.setattr(server.BackgroundProcess, "spawn",
                        classmethod(lambda cls, w: spawned.append(FakeBackground(w)) or spawned[-1]))

    def final(path):
        out = Segments([Segment(0, 3, "Turn to John 3:16 and read Romans 8:28.")])
        out.model, out.backup = "fake-final", False
        return out
    hub.post_transcribe = final
    hub.wav, hub.spawned = wav, spawned
    return hub


def _finish(hub):
    hub._worker.join(15)
    assert not hub._worker.is_alive()
    hub._post_thread.join(15)
    assert hub.post["state"] == "done", hub.post


def test_recording_goes_through_the_whole_live_pipeline(rig):
    hub = rig
    assert hub.start_test(hub.wav) is None
    _finish(hub)
    # suggestions came from the live transcript of the file
    assert any(s["reference"] == "Romans 8:28" for s in hub.suggestions)
    # marked as a test, recorded, and post-processed as a normal service
    assert hub.log.test and hub.log.date_label().startswith("TEST - ")
    frames = (hub.log.path(".wav").stat().st_size - 44) // 2
    assert frames / 16_000 == pytest.approx(3.0, abs=0.6)
    assert ".txt" in hub.post["files"] and "John 3:16" in hub.post["files"][".scriptures.txt"].read_text()
    # the background worker was started for this recording
    assert len(hub.spawned) == 1 and hub.spawned[0].alive is False
    # timing summary next to the outputs, and in the service folder
    text = hub.log.path(".timing.txt").read_text()
    for line in ("Recording: sermon.wav", "Audio length: 3 s", "Played: 3 s (all of it)",
                 "Live kept up: yes", "Live model: fake-live", "Final model: fake-final",
                 "Background transcript when Stop was pressed: 3 s of 3 s (100%)"):
        assert line in text
    assert ".timing.txt" in hub.post["files"]
    folder = next(settings.export_dir.glob("Transcriptions - TEST - *"))
    assert any(p.name.startswith("Timing - TEST - ") for p in folder.rglob("*.txt"))
    t = hub.state()["test"]
    assert t["file"] == "sermon.wav" and t["playing"] is False and t["final_seconds"] is not None


def test_a_slow_machine_shows_up_as_skipped_audio_and_a_paused_background(rig):
    hub = rig
    hub.transcriber_factory = lambda: LiveFake(delay=0.4)  # every window takes longer than a hop
    hub.start_test(hub.wav)
    _finish(hub)
    assert hub.test["skipped"] > 0
    assert True in hub.spawned[0].pauses  # live is behind: the background transcript steps aside
    text = hub.log.path(".timing.txt").read_text()
    assert "Live kept up: NO" in text


def test_progress_is_visible_while_playing(rig):
    hub = rig
    hub.test_speed = 1.0
    hub.start_test(hub.wav)
    deadline = time.time() + 5
    while time.time() < deadline and hub.state()["test"]["position"] < 1.0:
        time.sleep(0.05)
    t = hub.state()["test"]
    assert t["playing"] and t["duration"] == pytest.approx(3.0) and 0.5 < t["position"] <= 3.0
    hub.stop()
    _finish(hub)
    assert "(stopped early)" in hub.log.path(".timing.txt").read_text()


def test_a_test_never_starts_over_work_in_progress(rig, tmp_path):
    hub = rig
    hub.listening = True
    assert "listening" in hub.start_test(hub.wav)
    hub.listening = False
    hub.post = {**hub.post, "state": "running"}
    assert "final transcript" in hub.start_test(hub.wav)
    hub.post = {**hub.post, "state": "idle"}
    assert hub.start_test(tmp_path / "missing.mp3") == "Can't find that recording."
    assert hub.test is None and not hub.listening


def test_a_real_service_after_a_test_does_not_continue_it(rig):
    hub = rig
    hub.start_test(hub.wav)
    _finish(hub)
    assert hub.log.test
    hub.start()  # the operator presses Start listening for the real service
    hub.stop()
    hub._worker.join(5)
    assert hub.log.test is False and hub.test is None
    assert not hub.log.date_label().startswith("TEST")
    assert not hub.suggestions  # nothing from the test carried into the real service


# ------------------------------------------------------------------ the endpoint

from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def api(rig, monkeypatch):
    monkeypatch.setattr(server, "hub", rig)
    with TestClient(server.app) as c:
        yield c, rig


def _upload(c, content, name="Sunday sermon.wav", **headers):
    return c.post("/api/test/start", content=content,
                  headers={"X-Filename": name.replace(" ", "%20"), **headers})


def test_choosing_a_recording_copies_it_under_data_and_starts_the_test(api):
    c, hub = api
    r = _upload(c, hub.wav.read_bytes()).json()
    assert r == {"ok": True}
    saved = settings.test_dir / "Sunday sermon.wav"
    assert saved.read_bytes() == hub.wav.read_bytes()
    _finish(hub)
    assert hub.test["file"] == "Sunday sermon.wav"
    assert c.get("/api/state").json()["test"]["file"] == "Sunday sermon.wav"
    assert hub.log.test


def test_only_one_test_recording_is_kept(api):
    c, hub = api
    _upload(c, hub.wav.read_bytes(), "first.wav")
    _finish(hub)
    _upload(c, hub.wav.read_bytes(), "second.wav")
    _finish(hub)
    assert [p.name for p in settings.test_dir.iterdir()] == ["second.wav"]


def test_other_files_and_odd_names_are_refused_or_neutralised(api, tmp_path):
    c, hub = api
    r = _upload(c, b"x", "notes.pdf").json()
    assert r["ok"] is False and ".mp3" in r["error"]
    assert _upload(c, b"", "empty.wav").json()["ok"] is False
    assert _upload(c, b"x", "../../evil.wav").json() == {"ok": True}
    hub._worker.join(10)
    assert [p.name for p in settings.test_dir.iterdir()] == ["evil.wav"]  # by its own name only
    assert not (tmp_path / "evil.wav").exists()


def test_refused_while_listening_without_copying_the_file(api):
    c, hub = api
    hub.listening = True
    r = _upload(c, b"RIFF....").json()
    assert r["ok"] is False and "Stop" in r["error"]
    assert not settings.test_dir.exists() or not list(settings.test_dir.iterdir())
    hub.listening = False


def test_a_file_that_cannot_be_played_says_so(api):
    c, hub = api
    assert _upload(c, b"this is not audio at all", "broken.mp3").json() == {"ok": True}
    hub._worker.join(10)
    assert "Couldn't play that recording" in hub.status["error"]
    assert hub.test["error"] == hub.status["error"] and hub.listening is False


def test_test_endpoint_follows_the_access_rules(api, monkeypatch):
    c, hub = api
    monkeypatch.setattr(server, "_local", lambda conn: False)  # another device on the Wi-Fi
    r = _upload(c, hub.wav.read_bytes())
    assert r.status_code == 403
    assert not settings.test_dir.exists() or not list(settings.test_dir.iterdir())
    monkeypatch.setattr(server, "_local", lambda conn: True)
    r = _upload(c, hub.wav.read_bytes(), Origin="https://evil.example")  # another website's page
    assert r.status_code == 403
    assert not hub.listening


def test_the_panel_offers_the_test(api):
    c, _ = api
    page = c.get("/").text
    assert "Test with a recording" in page and 'id="test-file"' in page
    assert "/api/test/start" in c.get("/static/operator.js").text
