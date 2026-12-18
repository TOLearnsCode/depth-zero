import json

from app.service_log import ServiceLog, fmt_elapsed


def item(key="43003016", ref="John 3:16", conf=0.9, sources=("reference",), chapter_only=False):
    return {"key": key, "reference": ref, "text": "For God so loved", "confidence": conf,
            "sources": list(sources), "book": 43, "chapter": 3, "verse_start": 16,
            "verse_end": 16, "chapter_only": chapter_only, "trigger": "john 3:16"}


def test_fmt_elapsed():
    assert fmt_elapsed(0) == "00:00"
    assert fmt_elapsed(754) == "12:34"
    assert fmt_elapsed(3725) == "1:02:05"


def test_mentions_merge_within_window_and_split_after(tmp_path):
    log = ServiceLog(tmp_path)
    log.start(now=1000)
    log.mention(item(), now=1100)
    log.mention(item(conf=1.0, sources=("quote",)), now=1130)  # same verse, 30 s later
    assert len(log.entries) == 1
    e = log.entries[0]
    assert e.elapsed == 100 and e.mentions == [100, 130]
    assert e.confidence == 1.0 and e.sources == ["quote", "reference"]
    log.mention(item(), now=1500)  # mentioned again much later -> its own entry
    assert [e.to_dict()["time"] for e in log.entries] == ["01:40", "08:20"]


def test_went_live_marks_entry_or_adds_manual(tmp_path):
    log = ServiceLog(tmp_path)
    log.start(now=0)
    log.mention(item(), now=60)
    log.went_live(item(), now=75)
    assert log.entries[0].live_at == [75]
    log.went_live({"key": "45008028", "reference": "Romans 8:28", "text": "And we know"}, now=200)
    assert log.entries[1].sources == ["manual"] and log.entries[1].live_at == [200]


def test_exports_and_file(tmp_path):
    log = ServiceLog(tmp_path)
    log.start(now=0)
    log.mention(item(key="ch:43:3", ref="John 3", chapter_only=True), now=30)
    log.mention(item(), now=95)
    log.went_live(item(), now=100)
    assert log.to_chapters() == "01:35 John 3:16\n"  # chapter-only announcements skipped
    assert log.to_chapters(live_only=True) == "01:40 John 3:16\n"
    csv_text = log.to_csv()
    assert csv_text.splitlines()[0].startswith("time,elapsed_seconds")
    assert "01:35,95" in csv_text
    saved = json.loads(next(tmp_path.glob("*.json")).read_text())
    assert [e["reference"] for e in saved["entries"]] == ["John 3", "John 3:16"]


def test_starts_clock_on_first_mention():
    log = ServiceLog(None)
    log.mention(item(), now=500)
    assert log.started_at == 500 and log.entries[0].elapsed == 0


def test_load_segments_reads_live_and_final_transcripts(tmp_path):
    import json

    from app.offline import load_segments

    live = tmp_path / "live.transcript.jsonl"
    live.write_text(json.dumps({"start": 1.0, "end": 3.5, "text": "a"}) + "\n\n")
    final = tmp_path / "x.final.transcript.jsonl"
    final.write_text(json.dumps({"t": 4.0, "start": 2.0, "text": "b"}) + "\n"
                     + json.dumps({"t": 6.0, "text": "c"}) + "\n")
    assert [(s.start, s.end, s.text) for s in load_segments(live)] == [(1.0, 3.5, "a")]
    assert [(s.start, s.end) for s in load_segments(final)] == [(2.0, 4.0), (6.0, 6.0)]


# --------------------------------------------------------- the tidy Scriptures list

def _tidy_log():
    log = ServiceLog(None)
    log.start(now=0)
    log.mention(item(key="ch:43:3", ref="John 3", chapter_only=True), now=30)
    log.mention({**item(key="45008028", ref="Romans 8:28", conf=0.97, sources=("reference",)),
                 "text": "And we know that all things work together for good", "book": 45,
                 "chapter": 8, "verse_start": 28, "verse_end": 28}, now=60)
    log.mention({**item(key="19023001", ref="Psalm 23:1", conf=0.72, sources=("paraphrase",)),
                 "text": "The LORD is my shepherd", "book": 19, "chapter": 23}, now=100)
    log.mention({**item(key="43003016", ref="John 3:16", conf=0.9, sources=("quote",)),
                 "text": "For God so loved the world"}, now=120)
    log.mention({**item(key="43003016", ref="John 3:16", conf=0.9, sources=("quote",)),
                 "text": "For God so loved the world"}, now=400)  # again, much later
    return log


def test_scriptures_txt_groups_and_merges_repeats():
    txt = _tidy_log().to_scriptures_txt()
    assert txt.index("Read or quoted") < txt.index("Possible paraphrases")
    confident, maybe = txt.split("Possible paraphrases")
    assert "01:00 Romans 8:28 · said aloud · 97%\n    And we know that all things" in confident
    assert "02:00 John 3:16 · quoted · 90% · also at 06:40\n    For God so loved the world" in confident
    assert confident.count("John 3:16") == 1  # two entries, one line
    assert "Psalm 23:1" not in confident
    assert "01:40 Psalm 23:1 · possible paraphrase · 72%\n    The LORD is my shepherd" in maybe
    assert "John 3 " not in txt  # bare chapter dropped: John 3:16 was found too


def test_chapter_only_alone_is_kept_with_no_verse_text():
    log = ServiceLog(None)
    log.start(now=0)
    log.mention({**item(key="ch:43:3", ref="John 3", chapter_only=True), "text": "whole chapter"}, now=30)
    assert log.to_scriptures_txt() == "Read or quoted\n==============\n\n00:30 John 3 · said aloud · 90%\n"


def test_sent_live_counts_as_confident():
    log = ServiceLog(None)
    log.start(now=0)
    log.mention(item(sources=("paraphrase",)), now=10)
    assert "Possible paraphrases" in log.to_scriptures_txt()
    log.went_live(item(), now=20)
    txt = log.to_scriptures_txt()
    assert "Possible" not in txt and "· possible paraphrase" not in txt
    assert "00:10 John 3:16 · sent live · 90%" in txt
    assert log.markers()[0].confident


def test_scriptures_txt_empty_when_nothing_found():
    assert ServiceLog(None).to_scriptures_txt() == ""


def test_csv_has_old_columns_plus_how_found_and_group_one_row_per_reference():
    import csv as csvmod
    import io
    rows = list(csvmod.DictReader(io.StringIO(_tidy_log().to_csv())))
    assert list(rows[0])[:9] == ["time", "elapsed_seconds", "wall_clock", "reference",
                                "confidence", "sources", "mentions", "sent_live_at", "text"]
    assert list(rows[0])[9:] == ["how_found", "group"]
    assert [r["reference"] for r in rows] == ["Romans 8:28", "Psalm 23:1", "John 3:16"]
    by = {r["reference"]: r for r in rows}
    assert (by["Romans 8:28"]["how_found"], by["Romans 8:28"]["group"]) == ("said aloud", "Read or quoted")
    assert by["Psalm 23:1"]["group"] == "Possible paraphrases"
    assert by["John 3:16"]["mentions"] == "02:00 06:40"


def test_markers_flag_paraphrase_only_verses_and_roundtrip(tmp_path):
    from dataclasses import asdict
    from app.offline import load_markers
    marks = _tidy_log().markers()
    flags = {m.reference: m.confident for m in marks}
    assert flags == {"John 3": True, "Romans 8:28": True, "Psalm 23:1": False, "John 3:16": True}
    path = tmp_path / "m.markers.json"
    path.write_text(json.dumps([asdict(m) for m in marks]))
    assert load_markers(path) == marks
    path.write_text("[[5.0, \"John 3:16\"]]")  # older files: [t, reference]
    assert load_markers(path)[0].reference == "John 3:16"
