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


def test_live_stepper_prompts_with_recent_words_and_drops_overlap():
    from app.transcribe import LiveStepper

    class Echo:
        def __init__(self, outs):
            self.outs, self.prompts = list(outs), []

        def transcribe(self, window, prompt=""):
            self.prompts.append(prompt)
            return self.outs.pop(0)

    tr = Echo(["for god so loved", "so loved the world that he gave"])
    st = LiveStepper(tr, "Sermon.")
    assert st.step(None, "") == ["for", "god", "so", "loved"]
    assert st.step(None, " ".join(st.prev[-30:])) == ["the", "world", "that", "he", "gave"]
    assert tr.prompts == ["Sermon.", "Sermon. for god so loved"]
