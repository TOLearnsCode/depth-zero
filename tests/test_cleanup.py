"""Whisper's non-speech output (music tags, loops) never reaches the transcript or detector."""
import pytest

from app.cleanup import clean_text
from app.offline import clean_segments
from app.transcribe import LiveStepper
from app.transcript import Segment, to_srt, to_text, to_vtt
from app.service_log import ServiceLog


@pytest.mark.parametrize("text", [
    "[Music]", "(Music)", "(music)", "♪", "♪ ♫", "[MUSIC PLAYING]", "(upbeat music)",
    "[Applause]", "[Laughter]", "[BLANK_AUDIO]", "Music", "Music. Music, music!",
    "[Music] Music (applause) ♪", "", "   ",
])
def test_only_non_speech_is_dropped(text):
    assert clean_text(text) == ""


def test_the_real_case_218_music_words_is_dropped():
    assert clean_text("Music " * 218) == ""


def test_speech_mixed_with_a_tag_keeps_the_speech():
    assert clean_text("Amen [Music] let us pray (applause) now ♪") == "Amen let us pray now"


def test_the_word_music_in_real_speech_is_kept():
    s = "The music ministry will sing, so lift up your music."
    assert clean_text(s) == s


def test_other_brackets_are_kept():
    assert clean_text("He said (and I quote) hello") == "He said (and I quote) hello"


def test_a_repeated_word_is_capped_at_three():
    assert clean_text("Hallelujah " * 50) == "Hallelujah Hallelujah Hallelujah"
    assert clean_text("Hallelujah, hallelujah! HALLELUJAH hallelujah") == "Hallelujah, hallelujah! HALLELUJAH"


def test_three_repeats_stay():
    assert clean_text("Hallelujah hallelujah hallelujah") == "Hallelujah hallelujah hallelujah"


def test_a_repeated_phrase_is_capped_at_three():
    got = clean_text("Praise him " * 20 + "all day")
    assert got == "Praise him Praise him Praise him all day"


def test_repetition_inside_a_sentence_keeps_the_rest():
    assert clean_text("Say yes yes yes yes yes to him") == "Say yes yes yes to him"


def test_clean_segments_drops_music_segments_and_keeps_timestamps():
    segs = clean_segments([
        Segment(0, 6, "Music " * 100), Segment(6, 12, "[Music]"), Segment(12, 18, "God is good [Music]"),
    ])
    assert [(s.start, s.end, s.text) for s in segs] == [(12, 18, "God is good")]


def test_music_never_reaches_the_srt_vtt_or_text():
    segs = clean_segments([Segment(0, 6, "♪"), Segment(6, 12, "Let us pray")])
    for out in (to_srt(segs), to_vtt(segs), to_text(segs)):
        assert "♪" not in out and "Let us pray" in out


def test_live_stepper_cleans_the_window():
    class T:
        outs = ["Music " * 218, "[Music] Praise the Lord " + "amen " * 9]

        def transcribe(self, window, prompt=""):
            return self.outs.pop(0)

    st = LiveStepper(T())
    assert st.step(None, "") == []
    assert st.step(None, "") == ["Praise", "the", "Lord", "amen", "amen", "amen"]


def test_an_empty_live_window_adds_nothing_to_the_service_log():
    class T:
        def transcribe(self, window, prompt=""):
            return "(upbeat music)"

    words = LiveStepper(T()).step(None, "")
    log = ServiceLog()
    assert log.add_text(" ".join(words), now=100.0) is None
    assert log.segments == []
