"""Menu > Transcribe a recording: a file copied from another Mac is transcribed in one go
(not at playing speed) into the same dated folder a normal service produces.
Fakes only: no models, no sound hardware, nothing outside tmp_path."""
import io
import time
import zipfile
from datetime import date, timedelta
from urllib.parse import quote, unquote

import pytest
from fastapi.testclient import TestClient

from app import recording_job, server, words
from app.config import settings
from app.detector import Detector
from app.sections import Section
from app.service_log import ServiceLog
from app.transcript import Segment

DAY = "2026-12-13"
LABEL = "Sunday 13 December 2026"
SERMON = [Segment(0, 5, "Good morning church."),
          Segment(5, 12, "Turn with me to John 3:16, for God so loved the world."),
          Segment(12, 20, "That is the gospel in a sentence.")]


@pytest.fixture
def rig(bible, quotes, tmp_path, monkeypatch):
    hub = server.Hub()
    hub.detector = Detector(bible, quotes)
    hub.log = ServiceLog(tmp_path / "logs")
    hub.calls = []

    def transcribe(path, progress):
        hub.calls.append(path)
        progress(0.35)
        return list(hub.segments)
    hub.segments = SERMON
    hub.job_transcribe = transcribe
    monkeypatch.setattr(server, "hub", hub)
    return hub


@pytest.fixture
def api(rig):
    with TestClient(server.app) as c:
        yield c, rig


def _upload(c, content=b"RIFFfakeaudio", name="Sunday sermon.m4a", day=DAY, title="", **headers):
    h = {"X-Filename": quote(name), "X-Date": day, "X-Title": quote(title), **headers}
    return c.post("/api/transcribe/start", content=content, headers=h)


def _done(hub):
    hub._job_thread.join(10)
    assert hub.job["state"] == "done", hub.job


def _tree(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


# ------------------------------------------------------------------ the upload

def test_an_upload_is_saved_under_the_data_folder_then_transcribed(api):
    c, hub = api
    assert _upload(c).json() == {"ok": True}
    _done(hub)
    assert hub.calls and hub.calls[0].parent == settings.transcribe_dir  # never the real data/
    assert hub.calls[0].name == "Sunday sermon.m4a"


def test_the_uploaded_copy_is_removed_when_the_job_is_over(api):
    c, hub = api
    _upload(c)
    _done(hub)
    assert not any(p for p in settings.transcribe_dir.iterdir() if p.is_file())


@pytest.mark.parametrize("name", ["notes.pdf", "virus.exe", "", "sermon"])
def test_files_that_are_not_recordings_are_refused_before_any_copying(api, name):
    c, hub = api
    r = _upload(c, name=name).json()
    assert r["ok"] is False and "recording" in r["error"]
    assert hub.job["state"] == "idle"


def test_an_odd_file_name_never_leaves_the_folder(api):
    c, hub = api
    assert _upload(c, name="../../etc/evil.wav").json()["ok"] is True
    _done(hub)
    assert hub.calls[0].parent == settings.transcribe_dir
    assert hub.calls[0].name == "evil.wav"


def test_an_empty_file_is_refused(api):
    c, hub = api
    r = _upload(c, content=b"").json()
    assert r == {"ok": False, "error": "That file is empty."}
    assert hub.job["state"] == "idle"


def test_the_size_cap_refuses_a_big_file_by_its_header_without_reading_it(api, monkeypatch):
    c, hub = api
    monkeypatch.setattr(settings, "upload_max_bytes", 10)
    r = _upload(c, content=b"x" * 11)
    assert r.status_code == 413
    assert "too big" in r.json()["error"]
    assert hub.job["state"] == "idle"
    assert not list(settings.transcribe_dir.glob("*"))  # nothing left behind


def test_the_size_cap_also_stops_a_body_that_lies_about_its_size(api, monkeypatch):
    """Chunked bodies have no Content-Length: the bytes are counted as they arrive."""
    c, hub = api
    monkeypatch.setattr(settings, "upload_max_bytes", 10)

    def body():
        yield b"x" * 6
        yield b"x" * 6
    r = c.post("/api/transcribe/start", content=body(),
               headers={"X-Filename": "a.wav", "X-Date": DAY})
    assert r.status_code == 413
    assert not list(settings.transcribe_dir.glob("*"))
    assert hub.job["state"] == "idle"


def test_the_cap_is_about_two_gigabytes_by_default():
    from app.config import Settings
    assert Settings().upload_max_bytes == 2 * 1024 ** 3


def test_the_cap_message_says_the_limit_in_plain_words():
    assert recording_job.too_big_message(2 * 1024 ** 3) == "That file is too big (the limit is 2 GB)."
    assert recording_job.too_big_message(300 * 1024 ** 2) == "That file is too big (the limit is 300 MB)."


# ------------------------------------------------------------------ one at a time

def test_refused_while_listening(api):
    c, hub = api
    hub.listening = True
    r = _upload(c).json()
    assert r["ok"] is False and "Stop" in r["error"]
    assert not list(settings.transcribe_dir.glob("*"))  # refused before the copy


def test_refused_while_a_test_recording_is_playing(api):
    c, hub = api
    hub.listening, hub.test_file = True, settings.test_dir / "x.wav"
    assert _upload(c).json()["ok"] is False


def test_refused_while_the_final_transcript_of_a_service_is_being_made(api):
    c, hub = api
    hub.post["state"] = "running"
    r = _upload(c).json()
    assert r["ok"] is False and "final transcript" in r["error"]


def test_refused_while_another_transcription_runs(api):
    c, hub = api
    hub.job["state"] = "running"
    r = _upload(c).json()
    assert r["ok"] is False and "already" in r["error"]


def test_a_test_recording_cannot_start_while_a_transcription_runs(api):
    _, hub = api
    hub.job["state"] = "running"
    assert hub.test_blocker()


def test_a_second_upload_while_the_first_is_still_copying_is_refused(api):
    _, hub = api
    assert hub.reserve_job() is None
    assert "already" in hub.reserve_job()


def test_the_next_one_can_start_after_the_last_finished(api):
    c, hub = api
    _upload(c)
    _done(hub)
    assert _upload(c, name="second.mp3").json() == {"ok": True}
    _done(hub)
    assert hub.calls[-1].name == "second.mp3"


# ------------------------------------------------------------------ date and title

def test_the_date_names_the_folder_and_every_file(api):
    c, hub = api
    _upload(c, day=DAY)
    _done(hub)
    folder = settings.export_dir / f"Transcriptions - {LABEL}"
    tree = _tree(folder)
    assert f"Service document - {LABEL}.docx" in tree
    assert f"Service document - {LABEL}.txt" in tree
    assert f"Full transcript/Full transcript - {LABEL}.txt" in tree
    assert f"Full transcript/Subtitles - {LABEL}.srt" in tree
    assert f"Full transcript/Subtitles - {LABEL}.vtt" in tree
    assert f"Scriptures/Scriptures - {LABEL}.txt" in tree
    assert f"Scriptures/Scriptures - {LABEL}.csv" in tree
    assert hub.job["folder"] == folder.name


def test_the_date_defaults_to_today(api):
    c, hub = api
    c.post("/api/transcribe/start", content=b"abc", headers={"X-Filename": "a.mp3"})
    _done(hub)
    today = date.today()
    assert hub.job["date"] == f"{today:%A} {today.day} {today:%B %Y}"


@pytest.mark.parametrize("bad", ["13/12/2026", "tomorrow", "2026-13-45", "1999-01-01"])
def test_a_date_that_is_not_a_date_is_refused_in_plain_words(api, bad):
    c, hub = api
    r = _upload(c, day=bad).json()
    assert r["ok"] is False and "date" in r["error"].lower()
    assert hub.job["state"] == "idle"


def test_a_date_in_the_future_is_refused(api):
    c, _ = api
    soon = (date.today() + timedelta(days=30)).isoformat()
    assert "future" in _upload(c, day=soon).json()["error"]


def test_the_title_heads_the_transcript_and_the_document(api):
    c, hub = api
    _upload(c, title="Faith that moves mountains")
    _done(hub)
    folder = settings.export_dir / f"Transcriptions - {LABEL}"
    transcript = (folder / "Full transcript" / f"Full transcript - {LABEL}.txt").read_text()
    assert transcript.startswith("Faith that moves mountains")
    assert "Faith that moves mountains" in (folder / f"Service document - {LABEL}.txt").read_text()
    assert "Faith that moves mountains" not in folder.name  # the date alone names the folder


def test_a_non_ascii_title_survives(api):
    c, hub = api
    _upload(c, title="Ọlọ́run ni — oore")
    _done(hub)
    assert hub.job["title"] == "Ọlọ́run ni — oore"


def test_two_recordings_of_one_day_get_their_own_folders(api):
    c, hub = api
    _upload(c, name="morning.mp3")
    _done(hub)
    _upload(c, name="evening.mp3")
    _done(hub)
    names = sorted(p.name for p in settings.export_dir.iterdir())
    assert names == [f"Transcriptions - {LABEL}", f"Transcriptions - {LABEL} (2)"]


def test_the_same_recording_again_replaces_its_folder(api):
    c, hub = api
    _upload(c)
    _done(hub)
    _upload(c)
    _done(hub)
    assert len(list(settings.export_dir.iterdir())) == 1


# ------------------------------------------------------------------ what it produces

def test_scriptures_are_found_with_their_times(api):
    c, hub = api
    _upload(c)
    _done(hub)
    folder = settings.export_dir / f"Transcriptions - {LABEL}"
    assert "John 3:16" in (folder / "Scriptures" / f"Scriptures - {LABEL}.txt").read_text()
    assert "[John 3:16]" in (folder / "Full transcript" / f"Full transcript - {LABEL}.txt").read_text()
    assert "00:05" in (folder / "Scriptures" / f"Scriptures - {LABEL}.txt").read_text()


def test_nothing_marked_means_all_of_it_is_the_word(api):
    c, hub = api
    _upload(c)
    _done(hub)
    folder = settings.export_dir / f"Transcriptions - {LABEL}"
    assert f"The Word/The Word - {LABEL}.docx" in _tree(folder)
    doc = (folder / f"Service document - {LABEL}.txt").read_text()
    assert "Good morning church." in doc and "That is the gospel" in doc
    assert "no sections were marked" not in doc


def test_spoken_testimony_cues_are_honoured_and_the_testifier_named(api):
    c, hub = api
    hub.segments = [
        Segment(0, 20, "Good morning church, welcome."),
        Segment(20, 30, "It's testimony time. Welcome Sister Grace Okafor."),
        Segment(30, 60, "Thank God, my name is Grace Okafor and the Lord healed me."),
    ]
    _upload(c)
    _done(hub)
    folder = settings.export_dir / f"Transcriptions - {LABEL}"
    tree = _tree(folder)
    assert any(t.startswith("Testimonies/Testimony 1") and "Grace Okafor" in t for t in tree)
    doc = (folder / f"Service document - {LABEL}.txt").read_text()
    assert "healed me" in doc
    assert "Good morning church" in doc  # what came before is still the Word


def test_with_no_cues_the_sections_are_a_single_word_section():
    out = recording_job.guess_sections(SERMON)
    assert [(s.kind, s.start) for s in out] == [("word", 0.0)]


def test_a_cue_at_the_very_start_does_not_leave_an_empty_word_section():
    out = recording_job.guess_sections([Segment(0, 8, "It's testimony time. My name is Sister Grace Okafor.")])
    assert [s.kind for s in out] == ["testimony"]


def test_the_about_file_says_where_it_came_from(api):
    c, hub = api
    _upload(c, name="Sunday sermon.m4a")
    _done(hub)
    about = (settings.export_dir / f"Transcriptions - {LABEL}" / "About these files.txt").read_text()
    assert "Sunday sermon.m4a" in about
    assert "whole recording" in about


def test_the_backup_model_note_is_kept_with_the_transcript(api):
    c, hub = api

    def backup(path, progress):
        from app.offline import Segments
        out = Segments(SERMON)
        out.model, out.backup = "small.en", True
        return out
    hub.job_transcribe = backup
    _upload(c)
    _done(hub)
    assert "small.en" in hub.job["note"]


def test_the_default_engine_is_the_after_service_path_without_background_progress(api, monkeypatch):
    c, hub = api
    del hub.job_transcribe
    seen = {}
    monkeypatch.setattr(server, "transcribe_with_settings",
                        lambda path, incremental=True, progress=None: seen.update(inc=incremental, p=progress) or SERMON)
    _upload(c)
    _done(hub)
    assert seen["inc"] is False and callable(seen["p"])


# ------------------------------------------------------------------ progress and finish

def test_progress_is_reported_as_a_percentage(api):
    c, hub = api
    seen = []
    hub.job_transcribe = lambda path, progress: (seen.append(dict(hub.job)), progress(0.35), seen.append(dict(hub.job)), SERMON)[-1]
    _upload(c)
    _done(hub)
    assert seen[0]["state"] == "running" and seen[0]["percent"] is None
    assert seen[1]["percent"] == 35


def test_state_tells_the_panel_the_job(api):
    c, hub = api
    _upload(c, title="T")
    _done(hub)
    j = c.get("/api/state").json()["transcribe"]
    assert j["state"] == "done" and j["file"] == "Sunday sermon.m4a"
    assert j["date"] == LABEL and j["title"] == "T" and j["download"] == "/api/transcribe/download.zip"
    assert "files" not in j and "path" not in str(j)


def test_a_failure_is_explained_and_the_next_try_is_allowed(api):
    c, hub = api

    def boom(path, progress):
        raise RuntimeError("model blew up")
    hub.job_transcribe = boom
    _upload(c)
    hub._job_thread.join(10)
    assert hub.job["state"] == "error" and "model blew up" in hub.job["error"]
    assert not list(p for p in settings.transcribe_dir.iterdir() if p.is_file())
    hub.job_transcribe = lambda path, progress: SERMON
    assert _upload(c).json() == {"ok": True}
    _done(hub)


def test_no_speech_engine_says_how_to_install_it(api):
    c, hub = api

    def missing(path, progress):
        raise ImportError("No module named 'mlx_whisper'")
    hub.job_transcribe = missing
    _upload(c)
    hub._job_thread.join(10)
    assert "not installed" in hub.job["error"]


def test_a_recording_with_no_speech_says_so_instead_of_an_empty_folder(api):
    c, hub = api
    hub.segments = []
    _upload(c)
    hub._job_thread.join(10)
    assert hub.job["state"] == "error" and "no speech" in hub.job["error"].lower()


# ------------------------------------------------------------------ download

def test_the_zip_is_the_dated_folder(api):
    c, hub = api
    _upload(c)
    _done(hub)
    r = c.get("/api/transcribe/download.zip")
    assert r.status_code == 200
    assert unquote(r.headers["content-disposition"]).endswith(f"Transcriptions - {LABEL}.zip")
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert f"Transcriptions - {LABEL}/Scriptures/Scriptures - {LABEL}.txt" in names
    assert not any("Recording" in n for n in names)


def test_no_zip_before_anything_was_transcribed(api):
    c, _ = api
    assert c.get("/api/transcribe/download.zip").status_code == 404


def test_the_endpoints_follow_the_access_rules(api, monkeypatch):
    c, _ = api
    r = _upload(c, **{"Origin": "http://evil.example"})
    assert r.status_code == 403
    monkeypatch.setattr(server, "_local", lambda conn: False)
    assert c.get("/api/transcribe/download.zip").status_code == 403
    assert _upload(c).status_code == 403


# --------------------------------------------------------- the word list reaches this job

def test_the_default_engine_uses_the_word_list_prompt(monkeypatch, tmp_path):
    from app import offline, transcribe as t
    seen = []
    monkeypatch.setattr(offline, "transcribe_full", lambda path, model, lang, prompt, eng, threads, progress=None:
                        seen.append(prompt) or [])
    monkeypatch.setattr(t, "final_chain", lambda: [("mlx", "m")])
    monkeypatch.setattr(t, "load_first", lambda chain, load: (load("mlx", "m"), "mlx", "m", False))
    words.save("Habakkuk")
    offline.transcribe_with_settings(tmp_path / "a.m4a", incremental=False, progress=lambda f: None)
    assert "Habakkuk" in seen[0]


# ------------------------------------------------------------------ the engines' progress

def test_faster_whisper_progress_follows_the_segments(monkeypatch, tmp_path):
    import sys
    import types
    from app import offline

    class Seg:
        def __init__(self, a, b):
            self.start, self.end, self.text, self.no_speech_prob = a, b, "word", 0.0

    class Info:
        duration = 100.0

    class Model:
        def __init__(self, *a, **k): ...
        def transcribe(self, *a, **k):
            return iter([Seg(0, 25), Seg(25, 50), Seg(50, 100)]), Info()
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    got = []
    offline.transcribe_full(tmp_path / "a.mp3", "m", "en", "", "faster", 1, got.append)
    assert got == [0.25, 0.5, 1.0]


def test_mlx_progress_follows_its_progress_bar_and_fails_soft(monkeypatch, tmp_path):
    import sys
    import types
    from app import offline

    class Bar:  # what tqdm.tqdm looks like to mlx_whisper
        def __init__(self, total=None, disable=False, **kw):
            self.total, self.n = total, 0

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def update(self, n=1):
            self.n += n
            return True
    real_tqdm = types.SimpleNamespace(tqdm=Bar)
    mt = types.ModuleType("mlx_whisper.transcribe")
    mt.tqdm = real_tqdm

    def transcribe(audio, **kw):
        with mt.tqdm.tqdm(total=200, disable=True) as bar:
            bar.update(50)
            bar.update(150)
        return {"segments": []}
    pkg = types.ModuleType("mlx_whisper")
    pkg.transcribe = transcribe
    pkg.__path__ = []
    monkeypatch.setitem(sys.modules, "mlx_whisper", pkg)
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", mt)
    monkeypatch.setattr(offline, "_decode", lambda path: "decoded")
    got = []
    offline.transcribe_full(tmp_path / "a.m4a", "m", "en", "", "mlx", 0, got.append)
    assert got == [0.25, 1.0]
    assert mt.tqdm is real_tqdm  # put back afterwards
    offline.transcribe_full(tmp_path / "a.m4a", "m", "en", "", "mlx", 0, None)  # no callback: no patching


# ------------------------------------------------------------------ package.py additions

def test_a_title_and_source_file_show_in_the_package(tmp_path):
    from app.document import build_parts
    from app.package import Sources, save_folder
    parts = build_parts(SERMON, [Section(1, "word", 0.0)], [])
    src = Sources(LABEL, parts, transcript="t", title="Faith", source_file="a.m4a")
    out = save_folder(src, tmp_path, "id")
    assert "Faith" in (out / f"Service document - {LABEL}.txt").read_text()
    assert "a.m4a" in (out / "About these files.txt").read_text()


# ------------------------------------------------------------------ the recording in Menu > Download

def test_download_with_audio_includes_the_recording_and_without_leaves_it_out(api, tmp_path):
    c, hub = api
    hub.log.start(now=time.time() - 5)
    hub.log.sections.begin("word", 0)
    wav = hub.log.path(".wav")
    wav.write_bytes(b"RIFF....WAVEfake")
    hub.last_recording = wav
    hub.post = {"state": "idle", "files": {}, "error": None, "service": None}
    hub.log.add_text("Turn to John 3:16")
    plain = zipfile.ZipFile(io.BytesIO(c.get("/api/download.zip").content)).namelist()
    with_audio = zipfile.ZipFile(io.BytesIO(c.get("/api/download.zip?audio=true").content)).namelist()
    assert not any("/Recording/" in n for n in plain)
    assert any("/Recording/Recording - " in n and n.endswith(".wav") for n in with_audio)


def test_the_panel_offers_transcribing_a_recording_and_the_recording_in_the_download(api):
    c, _ = api
    html = c.get("/").text
    for needle in ('id="job-open"', 'id="job-dialog"', 'id="job-file"', 'id="job-date"',
                   'id="job-title"', 'id="job-start"', 'id="job-download"'):
        assert needle in html
    assert "Include the recording" in html
    js = c.get("/static/operator.js").text
    assert "/api/transcribe/start" in js and "X-Date" in js
