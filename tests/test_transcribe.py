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


def test_merge_with_a_three_second_overlap_keeps_every_word_once():
    """6 s windows every 3 s: each window repeats ~3 s (8-10 words) of the last one,
    with Whisper's punctuation and casing differing and the first word cut."""
    from app.transcribe import LiveStepper

    class Script:
        def __init__(self, outs):
            self.outs = list(outs)

        def transcribe(self, window, prompt=""):
            return self.outs.pop(0)

    windows = [
        "For God so loved the world, that he gave his only",       # 0-6 s
        "that he gave his only begotten Son, that whosoever believeth",  # 3-9 s
        "Son that whosoever believeth in him should not perish,",   # 6-12 s
        "ieveth in him should not perish, but have everlasting life.",  # 9-15 s (cut word)
    ]
    st = LiveStepper(Script(windows))
    said = []
    for _ in windows:
        said += st.step(None, "")
    assert " ".join(said) == ("For God so loved the world, that he gave his only begotten Son, "
                              "that whosoever believeth in him should not perish, "
                              "but have everlasting life.")


def test_live_windows_overlap_by_half():
    from app.config import settings
    assert settings.hop_seconds == 3.0
    assert settings.window_seconds == 2 * settings.hop_seconds
