import re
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
    # (was "Scriptures: Romans 8:28" in a meta line; now an end-of-part list, see below)
    assert "THE WORD" in text and "\nScriptures\n" in text and "Scriptures: " not in text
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


# ------------------------------------------------------- tidy scriptures in the document

ROM = "And we know that all things work together for good to them that love God."


def _m(t, ref, text="", **kw):
    book, chapter = kw.pop("book", 45), kw.pop("chapter", 8)
    return Marker(t, ref, text, book=book, chapter=chapter, **kw)


def _word(marks):
    segs = [Segment(0, 20, "Turn with me to Romans 8:28."),
            Segment(20, 40, "All things work together for good."),
            Segment(40, 60, "Again, Romans 8:28 says so.")]
    return build_parts(segs, [Section(1, "word", 0)], marks)[0]


def test_paraphrase_guesses_never_appear_in_the_document():
    p = _word([_m(5, "Romans 8:28", ROM), _m(30, "Psalm 23:1", "The LORD is my shepherd",
                                          confident=False, book=19, chapter=23)])
    text = to_document_text([p])
    assert "Romans 8:28" in text and "Psalm 23" not in text and "shepherd" not in text
    assert [s.reference for s in p.scriptures] == ["Romans 8:28"]


def test_document_body_has_no_timestamps():
    text = to_document_text([_word([_m(5, "Romans 8:28", ROM)])])
    assert not re.search(r"\[\d+:\d\d\]", text)
    assert "00:00–01:00" in text  # the part's time span stays, once, under the heading


def test_a_reference_appears_once_inline_and_once_in_the_list():
    p = _word([_m(5, "Romans 8:28", ROM), _m(50, "Romans 8:28", ROM)])
    text = to_document_text([p])
    assert text.count("[Romans 8:28]") == 1  # inline, at the first mention
    assert text.index("[Romans 8:28]") < text.index("work together for good")
    assert text.count("Romans 8:28 —") == 1  # and once in the end list
    assert [s.reference for s in p.scriptures] == ["Romans 8:28"]


def test_end_of_part_list_has_verse_text_in_first_mention_order():
    p = _word([_m(30, "John 3:16-17", "For God so loved the world. For God sent not his Son",
                  book=43, chapter=3), _m(5, "Romans 8:28", ROM)])
    text = to_document_text([p])
    tail = text[text.index("Scriptures\n----------"):]
    assert tail.splitlines()[2:4] == [f"Romans 8:28 — {ROM}",
                                       "John 3:16-17 — For God so loved the world. For God sent not his Son"]


def test_chapter_only_is_reference_only_and_dropped_when_a_verse_is_known():
    only = _word([_m(5, "Romans 8", "chapter text", chapter_only=True)])
    assert [(s.reference, s.text) for s in only.scriptures] == [("Romans 8", "")]
    both = _word([_m(5, "Romans 8", "chapter text", chapter_only=True), _m(9, "Romans 8:28", ROM)])
    assert [s.reference for s in both.scriptures] == ["Romans 8:28"]


def test_docx_inline_reference_is_bold_and_end_list_has_text(tmp_path):
    from docx import Document
    p = _word([_m(5, "Romans 8:28", ROM)])
    doc = Document(str(to_docx([p], tmp_path / "d.docx", "Service")))
    bold = [r.text for par in doc.paragraphs for r in par.runs if r.bold]
    assert bold.count("[Romans 8:28]") == 1 and "Scriptures" in bold and "Romans 8:28" in bold
    texts = [par.text for par in doc.paragraphs]
    assert f"Romans 8:28 — {ROM}" in texts
    assert not any("[00:" in t for t in texts)
    from app.document import part_docx, part_text
    one = Document(str(part_docx(p, tmp_path / "w.docx", "The Word", "Sunday")))
    assert f"Romans 8:28 — {ROM}" in [par.text for par in one.paragraphs]
    assert "Scriptures: " not in part_text(p, "The Word") and f"Romans 8:28 — {ROM}" in part_text(p, "The Word")
