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
