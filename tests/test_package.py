import io
import time
import zipfile
from urllib.parse import unquote
from datetime import datetime

import numpy as np
import pytest

from app import server
from app.config import settings
from app.detector import Detector
from app.document import build_parts
from app.package import Sources, safe, save_folder, zip_folder
from app.service_log import ServiceLog
from app.transcript import Marker, Segment

from .test_sections import _service

DATE = "Sunday 13 December 2026"


def _sources(**kw):
    segs, sections, marks = _service()
    return Sources(DATE, build_parts(segs, sections, marks), transcript="[00:00] all of it",
                   plain="all of it", srt="1\n", vtt="WEBVTT\n", scriptures="05:10 Romans 8:28\n",
                   scriptures_csv="t,ref\n", **kw)


def _tree(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_folder_is_organised_and_dated(tmp_path):
    out = save_folder(_sources(), tmp_path, "svc1")
    assert out.name == f"Transcriptions - {DATE}"
    assert _tree(out) == sorted([
        ".service.json",
        "About these files.txt",
        f"Service document - {DATE}.docx",
        f"Service document - {DATE}.txt",
        "Testimonies/Testimony 1 - Grace Okafor.docx",
        "Testimonies/Testimony 2 - Bro Tunde.docx",
        f"The Word/The Word - {DATE}.docx",
        f"Full transcript/Full transcript - {DATE}.txt",
        f"Full transcript/Full transcript (plain) - {DATE}.txt",
        f"Full transcript/Subtitles - {DATE}.srt",
        f"Full transcript/Subtitles - {DATE}.vtt",
        f"Scriptures/Scriptures - {DATE}.txt",
        f"Scriptures/Scriptures - {DATE}.csv",
    ])
    from docx import Document
    doc = Document(str(out / "Testimonies/Testimony 1 - Grace Okafor.docx"))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert text.startswith("Testimony 1: Grace Okafor\n" + DATE)
    assert "God healed my mother" in text and "job I prayed for" not in text
    about = (out / "About these files.txt").read_text()
    assert DATE in about and "2 testimonies" in about and "live" in about


def test_refresh_replaces_our_files_and_keeps_yours(tmp_path):
    out = save_folder(_sources(), tmp_path, "svc1")
    (out / "Testimonies" / "my notes.txt").write_text("keep me")
    src = _sources()
    src.parts[1].name = "Brother Tunde Bello"  # renamed by the operator
    assert save_folder(src, tmp_path, "svc1") == out
    names = _tree(out / "Testimonies")
    assert names == ["Testimony 1 - Grace Okafor.docx", "Testimony 2 - Brother Tunde Bello.docx",
                     "my notes.txt"]


def test_second_service_same_day_gets_its_own_folder(tmp_path):
    a = save_folder(_sources(), tmp_path, "morning")
    b = save_folder(_sources(), tmp_path, "evening")
    assert (a.name, b.name) == (f"Transcriptions - {DATE}", f"Transcriptions - {DATE} (2)")
    assert save_folder(_sources(), tmp_path, "evening") == b


def test_zip_unzips_to_the_folder_and_leaves_audio_out(tmp_path):
    wav = tmp_path / "s.wav"
    wav.write_bytes(b"RIFF....")
    out = save_folder(_sources(recording=wav), tmp_path / "exports", "svc1")
    assert (out / f"Recording/Recording - {DATE}.wav").exists()
    names = zipfile.ZipFile(zip_folder(out, tmp_path / "a.zip", skip_audio=True)).namelist()
    assert all(n.startswith(f"Transcriptions - {DATE}/") for n in names)
    assert not any("Recording" in n or ".service.json" in n for n in names)
    with_audio = zipfile.ZipFile(zip_folder(out, tmp_path / "b.zip")).namelist()
    assert f"Transcriptions - {DATE}/Recording/Recording - {DATE}.wav" in with_audio


def test_safe_names():
    assert safe('Testimony 1: Sis. "Ada"/Obi') == "Testimony 1- Sis. -Ada-Obi"


@pytest.fixture
def client(bible, quotes, tmp_path):
    from fastapi.testclient import TestClient
    server.hub.detector = Detector(bible, quotes)
    server.hub.log = ServiceLog(tmp_path / "logs")
    server.hub.post = {"state": "idle", "files": {}, "error": None, "service": None}
    with TestClient(server.app) as c:
        yield c


def test_download_zip(client):
    assert client.get("/api/download.zip").status_code == 404  # nothing yet
    server.hub.log.start(now=time.time() - 30)
    server.hub.log.sections.begin("testimony", 20, "Sister Ada")  # clicked 10 s ago
    client.post("/api/inject", json={"text": "God provided for my family this year."})
    day = server.hub.log.date_label()
    d = datetime.now()
    assert day == f"{d:%A} {d.day} {d:%B %Y}"  # e.g. 'Sunday 13 December 2026'
    r = client.get("/api/download.zip")
    assert r.status_code == 200
    assert f"Transcriptions - {day}.zip" in unquote(r.headers["content-disposition"])
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert f"Transcriptions - {day}/Testimonies/Testimony 1 - Sister Ada.docx" in names
    assert (settings.export_dir / f"Transcriptions - {day}").is_dir()  # kept on disk too
    r = client.get("/api/document.docx")
    assert f"Service document - {day}.docx" in unquote(r.headers["content-disposition"])


def test_folder_saved_after_stop(bible, quotes, tmp_path):
    hub = server.Hub()
    hub.detector = Detector(bible, quotes)
    hub.log = ServiceLog(tmp_path)
    hub.log.start(now=time.time() - 2)
    hub.log.sections.begin("word", 0)
    hub.post_transcribe = lambda path: [Segment(1, 4, "Turn to John 3:16.")]
    hub.open_recorder()
    hub._record(np.full(16000, 0.1, dtype=np.float32))
    hub.close_recorder(transcribe=True)
    hub._post_thread.join(5)
    assert hub.post["state"] == "done", hub.post
    out = settings.export_dir / f"Transcriptions - {hub.log.date_label()}"
    tree = _tree(out)
    assert any(t.startswith("The Word/") for t in tree)
    assert any(t.startswith("Recording/") for t in tree)
    assert "whole recording" in (out / "About these files.txt").read_text()


def test_part_files_and_scriptures_folder_are_tidy(tmp_path):
    from docx import Document
    segs, sections, _ = _service()
    marks = [Marker(310, "Romans 8:28", "And we know that all things work together for good",
                    book=45, chapter=8),
             Marker(315, "Psalm 23:1", "The LORD is my shepherd", confident=False, book=19, chapter=23)]
    log = ServiceLog(None)
    log.start(now=0)
    log.mention({"key": "45008028", "reference": "Romans 8:28", "text": "And we know", "confidence": 0.97,
                 "sources": ["reference"], "book": 45, "chapter": 8}, now=310)
    log.mention({"key": "19023001", "reference": "Psalm 23:1", "text": "The LORD is my shepherd",
                 "confidence": 0.7, "sources": ["paraphrase"], "book": 19, "chapter": 23}, now=315)
    src = Sources(DATE, build_parts(segs, sections, marks), scriptures=log.to_scriptures_txt(),
                  scriptures_csv=log.to_csv())
    out = save_folder(src, tmp_path, "svc1")
    word = "\n".join(p.text for p in Document(str(out / f"The Word/The Word - {DATE}.docx")).paragraphs)
    assert "Psalm" not in word and "05:10  Romans 8:28" in word  # heading of the stretch
    assert "Romans 8:28\nAnd we know" in word  # the verse, where it was preached
    assert "Psalm" not in (out / f"Service document - {DATE}.txt").read_text()
    txt = (out / f"Scriptures/Scriptures - {DATE}.txt").read_text()
    assert "Read or quoted" in txt and "Possible paraphrases" in txt and "Psalm 23:1" in txt
    assert "how_found,group" in (out / f"Scriptures/Scriptures - {DATE}.csv").read_text().splitlines()[0]
