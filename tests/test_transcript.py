from app.detector import Detector
from app.offline import clean_segments, find_scriptures, write_outputs
from app.transcript import Marker, Segment, make_cues, to_srt, to_text, to_vtt

SEGS = [
    Segment(0.0, 4.0, "Good morning church."),
    Segment(4.0, 9.0, "Please turn with me to Romans 8:28."),
    Segment(9.0, 15.0, "And we know that all things work together for good to them that love God."),
    Segment(70.0, 75.0, "Now let us pray."),
]


def test_cues_are_short_and_break_at_sentences():
    long = [Segment(0, 20, " ".join(["word"] * 40) + ".")]
    cues = make_cues(long)
    assert all(len(c.text.split()) <= 14 for c in cues)
    assert all(c.end - c.start <= 6.01 for c in cues)
    assert make_cues(SEGS)[0].text == "Good morning church."


def test_srt_and_vtt_format():
    srt = to_srt(SEGS)
    assert srt.startswith("1\n00:00:00,000 --> 00:00:04,000\nGood morning church.\n")
    assert "00:01:10,000 --> 00:01:15,000" in srt
    vtt = to_vtt(SEGS)
    assert vtt.startswith("WEBVTT\n")
    assert "00:00:00.000 --> 00:00:04.000" in vtt
    for block in srt.strip().split("\n\n"):  # at most two text lines per cue
        assert len(block.split("\n")) <= 4


def test_text_paragraphs_timestamps_and_markers():
    txt = to_text(SEGS, [Marker(6.0, "Romans 8:28")], paragraph_seconds=60, title="Sunday")
    assert txt.startswith("Sunday\n\n[00:00] Good morning church.")
    assert "Romans 8:28. [Romans 8:28] And we know" in txt
    assert "\n\n[01:10] Now let us pray." in txt
    plain = to_text(SEGS, timestamps=False)
    assert "[" not in plain


def test_clean_segments_drops_hallucinations_and_loops():
    segs = clean_segments([
        Segment(0, 2, "Thank you."), Segment(2, 4, "Praise the Lord"),
        Segment(4, 6, "Praise the Lord"), Segment(6, 8, "  "), Segment(8, 9, "Amen and amen."),
    ])
    assert [(s.text, s.end) for s in segs] == [("Praise the Lord", 6), ("Amen and amen.", 9)]


def test_find_scriptures_and_write_outputs(bible, quotes, tmp_path):
    log = find_scriptures(SEGS, Detector(bible, quotes))
    refs = [(e.reference, e.to_dict()["time"]) for e in log.entries]
    assert ("Romans 8:28", "00:04") in refs
    files = write_outputs(log, tmp_path / "service", title="Sunday")
    names = sorted(p.name for p in files)
    assert names == sorted(["service.txt", "service.markers.json", "service.plain.txt", "service.srt", "service.vtt",
                            "service.scriptures.txt", "service.scriptures.csv",
                            "service.transcript.jsonl"])
    assert "00:04 Romans 8:28" in (tmp_path / "service.scriptures.txt").read_text()
    assert "[Romans 8:28]" in (tmp_path / "service.txt").read_text()
