"""The scoring behind scripts/compare_filters.py (invented text; nothing is transcribed)."""
from app.transcript import Segment
from scripts import compare_filters as cf


def test_word_error_rate_counts_substitutions_insertions_and_deletions():
    ref = "the river runs past the old mill"
    assert cf.word_error_rate(ref, ref) == 0
    assert cf.word_error_rate(ref, "The river runs past the old mill.") == 0  # case, punctuation
    # one swapped, one dropped, one added: 3 errors over 7 words
    assert cf.word_error_rate(ref, "the liver runs past old mill today") == 3 / 7
    assert cf.word_error_rate(ref, "") == 1.0


def test_words_in_non_speech_are_counted_by_their_estimated_time():
    segs = [Segment(0, 4, "one two three four"), Segment(20, 24, "five six")]
    assert cf.words_outside(segs, [(0.0, 2.0)]) == 4  # three, four, five, six
    assert cf.words_outside(segs, [(0.0, 30.0)]) == 0


def test_runaway_repeats_are_phrases_said_more_than_three_times_running():
    assert cf.runaway_repeats("go on go on go on go on now") == 1
    assert cf.runaway_repeats("holy holy holy is the hill") == 0
    assert cf.runaway_repeats("la la la la la and then so so so so") == 2


def test_differences_give_the_time_and_both_wordings():
    a = [Segment(0, 5, "we walked to the green hill"), Segment(60, 65, "and then we went home")]
    b = [Segment(0, 5, "we walked to the green hill"),
         Segment(60, 65, "and then we sang a loud song and went home")]
    [d] = cf.differences(a, b)
    assert 60 <= d.time <= 65
    assert "we went home" in d.left and "sang a loud song" in d.right


def test_report_says_it_shows_differences_not_accuracy_without_a_reference():
    base = cf.Result("before", 10.0, [Segment(0, 2, "plain words here")], 0, {"John 3:16"})
    other = cf.Result("vad", 8.0, [Segment(0, 2, "plain words there")], 0, set())
    text = cf.report([base, other], speech=[(0.0, 2.0)])
    assert "differences, not accuracy" in text and "John 3:16" in text and "WER" not in text
    scored = cf.report([base, other], speech=[(0.0, 2.0)], reference="plain words here")
    assert "WER" in scored and "0.0%" in scored and "33.3%" in scored
