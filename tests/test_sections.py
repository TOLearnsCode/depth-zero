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
    # an index near the top, then the full list at the end
    assert "THE WORD" in text and "SCRIPTURES IN THIS SERVICE\n" in text and "\nSCRIPTURES\n" in text
    assert "05:00  Romans 8:28\n------" in text  # the stretch is headed by what was announced
    assert "picnic" not in text and "Worship song" not in text
    assert text.index("TESTIMONIES") < text.index("THE WORD")

    from docx import Document
    doc = Document(str(to_docx(parts, tmp_path / "s.docx", "Service")))
    heads = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert heads == ["Scriptures in this service", "Testimonies", "Testimony 1: Grace Okafor",
                     "Testimony 2: Bro Tunde", "The Word", "05:00  Romans 8:28", "Scriptures"]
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


def _sermon(text):
    """The text between THE WORD / the index and the end list."""
    return text[text.index("OTHER") if "OTHER" in text else text.index("\n00:00\n"):
                text.index("\nSCRIPTURES\n")]


def test_document_times_are_on_headings_not_inside_paragraphs():
    p = _word([_m(5, "Romans 8:28", ROM)])
    text = to_document_text([p])
    assert not re.search(r"\[\d+:\d\d\]", text)
    assert "00:00–01:00" in text  # the part's time span, in the details block
    assert not any(re.search(r"\d\d:\d\d", para) for para in p.paragraphs)


def test_a_verse_is_shown_once_where_preached_then_named_inline():
    segs = [Segment(0, 20, "Turn with me to Romans 8:28."),
            Segment(100, 120, "All things work together for good."),
            Segment(200, 220, "Again, Romans 8:28 says so.")]
    p = build_parts(segs, [Section(1, "word", 0)],
                    [_m(5, "Romans 8:28", ROM), _m(205, "Romans 8:28", ROM)])[0]
    text = to_document_text([p])
    kinds = [b.kind for b in p.blocks]
    assert kinds.count("verse") == 1 and kinds.index("verse") == kinds.index("para") + 1
    assert text.count("[Romans 8:28]") == 1 and "Again, Romans 8:28 says so. [Romans 8:28]" in text
    assert [s.reference for s in p.scriptures] == ["Romans 8:28"]


def test_end_lists_are_in_order_of_time_with_how_found_and_text():
    john = "For God so loved the world. For God sent not his Son"
    p = _word([_m(30, "John 3:16-17", john, book=43, chapter=3, sources=["reference"]),
               _m(5, "Romans 8:28", ROM, sources=["quote"], confidence=0.9)])
    text = to_document_text([p])
    tail = " ".join(text[text.index("\nSCRIPTURES\n"):].split())
    assert tail.index(f"00:05 Romans 8:28 (quoted) {ROM}") < tail.index(
        f"00:30 John 3:16-17 (said aloud) {john}")


def test_chapter_only_is_reference_only_and_dropped_when_a_verse_is_known():
    only = _word([_m(5, "Romans 8", "chapter text", chapter_only=True)])
    assert [(s.reference, s.text) for s in only.scriptures] == [("Romans 8", "")]
    assert "[Romans 8]" in to_document_text([only])
    both = _word([_m(5, "Romans 8", "chapter text", chapter_only=True), _m(9, "Romans 8:28", ROM)])
    assert [s.reference for s in both.scriptures] == ["Romans 8:28"]


def test_weak_quotes_are_listed_to_check_and_never_placed_in_the_sermon():
    p = _word([_m(5, "Psalm 23:1", "The LORD is my shepherd", book=19, chapter=23,
                  sources=["quote"], confidence=0.62)])
    text = to_document_text([p])
    assert p.scriptures == [] and [s.reference for s in p.possible] == ["Psalm 23:1"]
    assert "shepherd" not in text[:text.index("POSSIBLE MATCHES, PLEASE CHECK")]
    sure = _word([_m(5, "Psalm 23:1", "The LORD is my shepherd", book=19, chapter=23,
                     sources=["quote"], confidence=0.62, live=True)])
    assert [s.reference for s in sure.scriptures] == ["Psalm 23:1"]  # sent to the screen


def test_overlapping_ranges_become_one_entry():
    p = _word([_m(5, "Romans 8:28-30", "three verses", sources=["reference"]),
               _m(9, "Romans 8:29", "one verse", sources=["quote"], confidence=1.0)])
    assert [(s.reference, s.how) for s in p.scriptures] == [("Romans 8:28-30", "said aloud, quoted")]


def test_lookalike_verses_for_one_phrase_keep_the_best_and_name_the_rest():
    words = "Blessed be the Lord God of Israel who spake"
    p = _word([_m(5, "1 Kings 8:15", words, book=11, chapter=8, sources=["quote"], confidence=1.0),
               _m(6, "Luke 1:68", "Blessed be the Lord God of Israel for he hath visited",
                  book=42, chapter=1, sources=["quote"], confidence=0.86),
               _m(6, "2 Chronicles 6:4", words, book=14, chapter=6, sources=["quote"],
                  confidence=1.0)])
    [kept] = p.scriptures
    assert kept.reference == "1 Kings 8:15"
    assert sorted(kept.similar) == ["2 Chronicles 6:4", "Luke 1:68"]
    assert "also similar to" in to_document_text([p])


def test_a_verse_that_also_came_up_on_its_own_is_not_a_lookalike():
    p = _word([_m(5, "Isaiah 51:3", "therein, thanksgiving, and the voice of melody", book=23,
                  chapter=51, sources=["reference"]),
               _m(6, "Jeremiah 30:19", "shall proceed thanksgiving and the voice of them",
                  book=24, chapter=30, sources=["quote"], confidence=1.0),
               _m(50, "Jeremiah 30:19", "shall proceed thanksgiving and the voice of them",
                  book=24, chapter=30, sources=["quote"], confidence=1.0)])
    assert len(p.scriptures) == 2


def test_verses_read_one_after_another_are_not_lookalikes():
    p = _word([_m(5, "Psalm 103:1", "Bless the Lord, O my soul: and all that is within me",
                  book=19, chapter=103, sources=["quote"], confidence=0.95),
               _m(8, "Psalm 103:2", "Bless the Lord, O my soul, and forget not all",
                  book=19, chapter=103, sources=["quote"], confidence=1.0)])
    assert len(p.scriptures) == 2


def test_a_long_passage_is_shortened_where_preached_and_whole_at_the_end():
    long = " ".join(f"word{i}" for i in range(150))
    p = _word([_m(5, "Romans 8:1-9", long, sources=["reference"])])
    [verse] = [b for b in p.blocks if b.kind == "verse"]
    assert "word149" not in verse.text and "full text" in verse.text
    assert "word149" in to_document_text([p])


def test_long_sermons_get_a_heading_for_announced_scriptures_and_long_gaps():
    segs = [Segment(t, t + 8, "we walked along the river until the sun went down.")
            for t in range(0, 1500, 10)]
    marks = [_m(400, "Romans 8:28", ROM, sources=["reference"]),
             _m(460, "Psalm 23:1", "The LORD is my shepherd", book=19, chapter=23,
                sources=["reference"])]  # too soon after: no heading of its own
    heads = [b.text for b in build_parts(segs, [Section(1, "word", 0)], marks)[0].blocks
             if b.kind == "heading"]
    assert heads[0] == "00:00" and any(h.endswith("Romans 8:28") for h in heads)
    assert not any("Psalm" in h for h in heads) and len(heads) >= 3


def test_old_saved_markers_still_load(tmp_path):
    from app.offline import load_markers
    path = tmp_path / "m.json"
    path.write_text('[[5.0, "Romans 8:28"], {"t": 9.0, "reference": "John 3:16", "text": "x",'
                    ' "confident": true, "chapter_only": false, "book": 43, "chapter": 3}]')
    old, newer = load_markers(path)
    assert old.sources == [] and newer.confidence == 1.0
    assert [s.reference for s in _word([old, newer]).scriptures] == ["Romans 8:28", "John 3:16"]


def test_docx_has_styles_header_page_numbers_and_the_verse_where_preached(tmp_path):
    from docx import Document
    p = _word([_m(5, "Romans 8:28", ROM, sources=["reference"])])
    doc = Document(str(to_docx([p], tmp_path / "d.docx", "Service — Sunday 06 December 2026")))
    verse = [par for par in doc.paragraphs if par.style.name == "Scripture"]
    assert verse[0].text == f"Romans 8:28\n{ROM}"
    assert [c.text for c in doc.tables[1].rows[0].cells] == ["00:05", "Romans 8:28", "said aloud"]
    section = doc.sections[0]
    assert "Sunday 06 December 2026" in section.header.paragraphs[0].text
    footer = section.footer.paragraphs[0]._p.xml
    assert "PAGE" in footer and "NUMPAGES" in footer
    assert doc.styles["Normal"].font.name == "Georgia"
    from app.document import part_docx, part_text
    one = Document(str(part_docx(p, tmp_path / "w.docx", "The Word", "Sunday")))
    assert f"Romans 8:28\n{ROM}" in [par.text for par in one.paragraphs]
    plain = " ".join(part_text(p, "The Word").split())
    assert "Romans 8:28" in plain and ROM in plain


def test_no_long_stretch_without_a_time_before_the_first_scripture():
    segs = [Segment(t, t + 10.0, "We thank God for all he has done for us here today.")
            for t in range(0, 600, 10)]
    mark = _m(420, "Romans 4:16", "Therefore it is of faith", chapter=4,
              sources=["reference"], confidence=0.99)
    p = build_parts(segs, [Section(1, "word", 0)], [mark])[0]
    starts = [b.time for b in p.blocks if b.kind == "heading"]
    assert 420 in starts and all(b - a < 330 for a, b in zip(starts, starts[1:]))
