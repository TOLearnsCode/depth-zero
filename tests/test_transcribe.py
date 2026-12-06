from app.transcribe import merge_overlap


def test_merge_overlap_suffix_prefix():
    prev = "for god so loved the world".split()
    new = "loved the world that he gave".split()
    assert merge_overlap(prev, new) == "that he gave".split()


def test_merge_overlap_tolerates_cut_word_and_punctuation():
    prev = "For God so loved the world,".split()
    new = "ved the world, that he gave his".split()
    assert merge_overlap(prev, new) == "that he gave his".split()


def test_merge_no_overlap():
    assert merge_overlap(["a", "b"], ["c", "d"]) == ["c", "d"]
    assert merge_overlap([], ["x"]) == ["x"]
