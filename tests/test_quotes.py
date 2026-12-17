def refs(matches):
    return [m.verse.reference for m in matches]


def test_exact_short_verse(quotes):
    m = quotes.match("the lord is my shepherd i shall not want")
    assert refs(m)[0] == "Psalms 23:1"
    assert m[0].confidence > 0.9


def test_partial_quote_inside_sermon(quotes):
    m = quotes.match("and church remember for god so loved the world that he gave his only begotten son amen")
    assert refs(m)[0] == "John 3:16"
    assert m[0].confidence > 0.8


def test_stt_noise_tolerated(quotes):
    m = quotes.match("thy word is a lamp on to my feet and a light unto my path")
    assert refs(m)[0] == "Psalms 119:105"


def test_unrelated_speech_no_match(quotes):
    assert quotes.match("we went to the store and bought bread and milk for the kids") == []


def test_too_short(quotes):
    assert quotes.match("god so loved") == []


def test_stock_phrase_is_not_a_quote(quotes):
    """'the house of the Lord' appears in hundreds of verses: on its own it must not
    count as quoting one of them (it surfaced 2 Kings 22:5 at 74%)."""
    text = ("Good morning church, it's good to be in the house of the Lord. "
            "This morning I want us to turn to Romans 8:28. And we know that all "
            "things work together for good to them that love God.")
    refs = [m.verse.reference for m in quotes.match(text)]
    assert "2 Kings 22:5" not in refs
    assert refs[0] == "Romans 8:28"


def test_real_quote_still_matches_next_to_stock_phrase(quotes):
    text = "I will dwell in the house of the Lord for ever, surely goodness and mercy shall follow me"
    assert quotes.match(text)[0].verse.reference == "Psalms 23:6"


def test_fragment_needs_content_words(quotes):
    from app.quotes import norm_words
    verse = " ".join(norm_words(
        "And let them deliver it into the hand of the doers of the work, that have the "
        "oversight of the house of the Lord: and let them give it to the doers of the work "
        "which is in the house of the Lord, to repair the breaches of the house,"))
    speech = " ".join(norm_words("Good morning church, it's good to be in the house of the Lord."))
    assert quotes._score(verse, speech)[0] == 0


def test_precheck_skips_alignment_only_when_it_could_not_match(quotes, monkeypatch):
    """The cheap substring pre-check must never drop a real quote."""
    from rapidfuzz import fuzz

    calls = []
    real = fuzz.partial_ratio_alignment
    monkeypatch.setattr(fuzz, "partial_ratio_alignment",
                        lambda *a, **k: calls.append(a) or real(*a, **k))
    assert quotes._match("the house of the lord", "good morning church the house of the lord") == 0
    assert calls == []  # stock phrase: no fuzzy alignment needed
    m = quotes.match("and church remember for god so loved the world that he gave his only begotten son amen")
    assert refs(m)[0] == "John 3:16" and calls
