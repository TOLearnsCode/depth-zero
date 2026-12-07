import time
import wave

import numpy as np

from app import server
from app.detector import Detector
from app.offline import post_service
from app.recorder import WavRecorder
from app.service_log import ServiceLog
from app.transcript import Segment


def read_wav(path):
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000)
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")


def test_writes_valid_wav(tmp_path):
    r = WavRecorder(tmp_path / "a.wav")
    tone = 0.5 * np.sin(np.linspace(0, 100, 16000)).astype(np.float32)
    r.write(tone)
    r.write(np.full(8000, 2.0, dtype=np.float32))  # clipped, not wrapped
    r.close()
    pcm = read_wav(tmp_path / "a.wav")
    assert len(pcm) == 24000
    assert pcm[16000:].min() == 32767
    assert abs(pcm[:16000].max() - 16383) < 50


def test_header_readable_while_recording(tmp_path):
    r = WavRecorder(tmp_path / "a.wav", header_every=0)
    r.write(np.zeros(1600, dtype=np.float32))
    assert len(read_wav(tmp_path / "a.wav")) == 1600  # e.g. after a crash
    r.close()


def test_reopen_appends_and_pads_gap(tmp_path):
    """Stop at 1 s, restart at 3 s: file position must still equal service time."""
    r = WavRecorder(tmp_path / "a.wav")
    r.write(np.ones(16000, dtype=np.float32) * 0.1)
    r.close()
    r2 = WavRecorder(tmp_path / "a.wav")
    assert r2.seconds == 1.0
    assert round(r2.pad_to(3.0), 2) == 2.0
    r2.write(np.ones(16000, dtype=np.float32) * 0.1)
    r2.close()
    pcm = read_wav(tmp_path / "a.wav")
    assert len(pcm) == 4 * 16000
    assert not pcm[16000:48000].any() and pcm[48000:].all()


def test_post_service_writes_final_files(bible, quotes, tmp_path):
    wav = tmp_path / "s.wav"
    segs = [Segment(0, 5, "Good morning church."),
            Segment(65, 70, "Turn with me to Romans 8:28."),
            Segment(70, 78, "For God so loved the world, that he gave his only begotten Son.")]
    files = post_service(wav, tmp_path / "s.final", Detector(bible, quotes),
                         transcribe=lambda p: segs, title="Test")
    assert set(files) >= {".txt", ".srt", ".vtt", ".scriptures.txt", ".scriptures.csv"}
    chapters = files[".scriptures.txt"].read_text()
    assert "01:05 Romans 8:28" in chapters
    assert "John 3:16" in chapters
    assert "[01:05]" in files[".txt"].read_text()


def test_stop_triggers_post_service(bible, quotes, tmp_path, monkeypatch):
    """Recording closes on stop and the whole file is transcribed into <start>.final.*"""
    hub = server.Hub()
    hub.detector = Detector(bible, quotes)
    hub.log = ServiceLog(tmp_path)
    hub.log.start(now=time.time() - 2)  # clock started 2 s before recording
    seen = {}

    def fake_transcribe(path):
        seen["frames"] = len(read_wav(path))
        return [Segment(3, 6, "Turn to John 3:16.")]

    hub.post_transcribe = fake_transcribe
    hub.open_recorder()
    hub._record(np.full(16000 * 2, 0.1, dtype=np.float32))
    hub.close_recorder(transcribe=True)
    hub._post_thread.join(5)
    assert hub.post["state"] == "done", hub.post
    assert abs(seen["frames"] - 4 * 16000) < 1600  # 2 s padding + 2 s audio
    stem = hub.log.path("").name
    assert hub.post["files"][".txt"].name == f"{stem}.final.txt"
    assert "John 3:16" in hub.post["files"][".scriptures.txt"].read_text()


def test_post_service_without_mac_reports_error(bible, quotes, tmp_path):
    hub = server.Hub()
    hub.detector = Detector(bible, quotes)

    def no_mlx(path):
        raise ImportError("No module named 'mlx_whisper'")

    hub.post_transcribe = no_mlx
    hub.queue_post(tmp_path / "x.wav", tmp_path / "x.final")
    hub._post_thread.join(5)
    assert hub.post["state"] == "error" and "not installed" in hub.post["error"]
