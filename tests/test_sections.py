import time

import pytest

from app import server
from app.document import build_parts, to_document_text, to_docx
from app.sections import Section, Sections, guess_name
from app.transcript import Marker, Segment


@pytest.mark.parametrize("text,name", [
    ("Praise the Lord church, my name is Grace Okafor and I want to thank God", "Grace Okafor"),
    ("My name is sister Grace. I came to testify", "Sister Grace"),
    ("I'm Brother John Adeyemi. Last month", "Brother John Adeyemi"),
    ("let's welcome sister Ada to the altar", "Sister Ada"),
    ("I'm grateful to God for this year", ""),
    ("my name is not important, God is", ""),
    ("my name is Grace I want to say", "Grace"),
])
def test_guess_name(text, name):
    assert guess_name(text) == name


def test_spoken_cues_switch_sections():
    s = Sections()
    assert s.cue("good morning everyone, it's testimony time! Come up sister Ada", 30, 34)
    assert (s.current.kind, s.current.name, s.current.start) == ("testimony", "Sister Ada", 30)
    assert not s.cue("my name is Ada Obi and God has been faithful", 40)  # same person
    assert not s.cue("my name is Tolu", 70)  # too soon for a different testifier
    assert s.cue("hello church my name is Tolu Bello", 100)  # next testifier
    assert [(x.kind, x.name) for x in s.items] == [("testimony", "Sister Ada"),
                                                   ("testimony", "Tolu Bello")]
    assert s.cue("thank you. Now a few announcements", 200)
    assert s.current.kind == "announcements"


def test_spoken_cues_never_end_the_word_and_respect_the_operator():
    s = Sections()
    s.begin("word", 100)
    assert not s.cue("it is testimony time, the Bible says a few announcements", 500)
    assert s.current.kind == "word"
    s.begin("other", 1000)  # worship, clicked by the operator
    assert not s.cue("it's testimony time", 1010)  # just clicked: operator wins
    assert s.cue("it's testimony time", 1030)


def test_operator_name_wins_over_guess():
    s = Sections()
    t = s.begin("testimony", 0)
    s.rename(t.id, "Mrs Bello")
    assert not s.cue("my name is Funke", 10)
    assert t.name == "Mrs Bello" and t.named_by == "operator"
    assert Sections.from_list(s.to_list()).items[0].name == "Mrs Bello"


def _service():
    segs = [
        Segment(0, 20, "Worship song lyrics here."),
        Segment(60, 70, "Praise the Lord, my name is Grace Okafor."),
        Segment(70, 90, "God healed my mother after the doctors gave up."),
        Segment(130, 140, "Hello church, I am Brother Tunde."),
        Segment(140, 160, "I got the job I prayed for."),
        Segment(200, 220, "Next Sunday is the church picnic."),
        Segment(300, 320, "Turn with me to Romans 8:28. And we know that all things work together for good."),
        Segment(320, 340, "Church, God is working even when you cannot see it."),
    ]
    sections = [Section(1, "other", 0), Section(2, "testimony", 55),
                Section(3, "testimony", 125, "Bro Tunde", "operator"),
                Section(4, "announcements", 195), Section(5, "word", 290)]
    return segs, sections, [Marker(310, "Romans 8:28")]


def test_document_has_only_the_word_and_testimonies(tmp_path):
    parts = build_parts(*_service())
    assert [(p.kind, p.name) for p in parts] == [
        ("testimony", "Grace Okafor"),  # guessed from what she said
        ("testimony", "Bro Tunde"),  # typed by the operator
        ("word", "")]
    text = to_document_text(parts, "Service — Sunday 06 December 2026")
    assert "Testimony 1: Grace Okafor" in text and "Testimony 2: Bro Tunde" in text
    assert "God healed my mother" in text and "I got the job" in text
    assert "THE WORD" in text and "Scriptures: Romans 8:28" in text
    assert "[Romans 8:28]" in text
    assert "picnic" not in text and "Worship song" not in text
    assert text.index("TESTIMONIES") < text.index("THE WORD")

    from docx import Document
    doc = Document(str(to_docx(parts, tmp_path / "s.docx", "Service")))
    heads = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert heads == ["Testimonies", "Testimony 1: Grace Okafor", "Testimony 2: Bro Tunde", "The Word"]
    body = "\n".join(p.text for p in doc.paragraphs)
    assert "God healed my mother" in body and "picnic" not in body


def test_no_sections_marked_keeps_everything():
    segs, _, marks = _service()
    text = to_document_text(build_parts(segs, [], marks))
    assert "no sections were marked" in text.lower() and "picnic" in text


@pytest.fixture
def client(bible, quotes, tmp_path):
    from fastapi.testclient import TestClient

    from app.detector import Detector
    from app.service_log import ServiceLog
    server.hub.detector = Detector(bible, quotes)
    server.hub.log = ServiceLog(tmp_path / "logs")
    server.hub.post = {"state": "idle", "files": {}, "error": None, "service": None}
    with TestClient(server.app) as c:
        yield c


def test_sections_over_websocket_and_document_download(client, tmp_path):
    server.hub.log.start(now=time.time() - 30)
    client.post("/api/inject", json={"text": "Alright church it's testimony time, come up sister Ada"})
    client.post("/api/inject", json={"text": "God provided for my family this year, thank you Jesus."})
    with client.websocket_connect("/ws/operator") as op:
        st = op.receive_json()
        assert [(s["kind"], s["name"]) for s in st["sections"]] == [("testimony", "Sister Ada")]
        op.send_json({"type": "rename", "id": st["sections"][0]["id"], "name": "Sister Ada Obi"})
        assert op.receive_json()["sections"][0]["name"] == "Sister Ada Obi"
        op.send_json({"type": "section", "kind": "word"})
        assert [s["kind"] for s in op.receive_json()["sections"]] == ["testimony", "word"]
    client.post("/api/inject", json={"text": "Turn with me to Romans 8:28."})
    text = client.get("/api/document.txt").text
    assert "Testimony 1: Sister Ada Obi" in text and "God provided for my family" in text
    assert "THE WORD" in text and "Romans 8:28" in text
    r = client.get("/api/document.docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"  # a .docx is a zip
    saved = {p.name.split(".", 1)[1] for p in (tmp_path / "logs").iterdir()}
    assert {"document.txt", "document.docx", "json"} <= saved


def test_text_after_a_pause_is_not_dated_back_into_the_previous_part():
    from app.service_log import ServiceLog
    log = ServiceLog(None)
    log.start(now=1000.0)
    log.add_text("Thank you for listening.", now=1100.0)
    log.sections.begin("word", 160)  # operator clicks; the pastor starts 3 s later
    seg = log.add_text("Open your Bibles to Romans eight.", now=1165.0)
    assert seg.start >= 160 and seg.end == 165
    assert log.add_text("a b c d e f g h i j k l m n o p q r s t u v w x", now=1500.0).start == 492
