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
