from app.detector import Detector
from app.semantic import SemanticMatcher


def test_reference_suggestion(bible, quotes):
    d = Detector(bible, quotes)
    out = d.feed("please turn with me to John 3:16", now=0)
    assert out[0].reference == "John 3:16"
    assert out[0].sources == ["reference"]
    assert out[0].confidence >= 0.95
    assert out[0].text.startswith("For God so loved")


def test_passage_and_chapter_only(bible, quotes):
    d = Detector(bible, quotes)
    out = d.feed("first Corinthians thirteen four to seven", now=0)
    assert out[0].reference == "1 Corinthians 13:4-7"
    assert out[0].verse_end == 7
    out = d.feed("turn to Psalm 23", now=100)
    assert out[0].chapter_only and out[0].reference == "Psalms 23"


def test_reference_plus_quote_agree(bible, quotes):
    d = Detector(bible, quotes)
    d.feed("open your bibles to John chapter 3", now=0)
    out = d.feed("for god so loved the world that he gave his only begotten son", now=5)
    top = out[0]
    assert top.reference == "John 3:16"
    assert "quote" in top.sources
    assert top.confidence == 1.0  # quote + chapter-context bonus


def test_cooldown_suppresses_repeats(bible, quotes):
    d = Detector(bible, quotes, cooldown=20)
    assert d.feed("John 3:16", now=0)
    assert not [s for s in d.feed("John 3:16", now=5) if s.reference == "John 3:16"]
    assert [s for s in d.feed("John 3:16 again", now=30) if s.reference == "John 3:16"]


def test_threshold_filters(bible, quotes):
    d = Detector(bible, quotes, suggest_threshold=0.9)
    assert d.feed("turn to Psalm 23", now=0) == []  # chapter-only is 0.8


def test_missing_verse_ignored(bible, quotes):
    d = Detector(bible, quotes)
    assert d.feed("John 3:99", now=0) == []


def test_reference_split_across_windows(bible, quotes):
    d = Detector(bible, quotes)
    assert d.feed("let's read from Romans", now=0) == []
    out = d.feed("8:28 together", now=2)
    assert out[0].reference == "Romans 8:28"


def test_paraphrase(bible, quotes, embedder):
    sem = SemanticMatcher(bible, embedder, floor=0.2, ceiling=0.6)
    d = Detector(bible, quotes, sem, suggest_threshold=0.3)
    out = d.feed("they that wait upon the lord renew strength mount wings eagles run weary", now=0)
    assert any(s.reference == "Isaiah 40:31" for s in out)


class _StubSemantic:
    """Returns fixed (verse id, similarity) matches, best first, like SemanticMatcher.match."""

    def __init__(self, bible, hits):
        self.bible, self.hits = bible, hits

    def match(self, text, k=5):
        from app.semantic import SemanticMatch
        return [SemanticMatch(self.bible.by_id[vid], sim, round((sim - 0.55) / 0.3, 3))
                for vid, sim in self.hits[:k]]


def test_paraphrase_needs_a_clear_winner(bible, quotes):
    # Generic praise talk sits about equally close to many verses: suggest nothing.
    sem = _StubSemantic(bible, [(19023001, 0.81), (43003016, 0.80), (45008028, 0.79)])
    d = Detector(bible, quotes, sem, semantic_min_margin=0.05)
    assert d.feed("praise the lord hallelujah give thanks to god amen", now=0) == []


def test_paraphrase_suggests_only_the_clear_winner(bible, quotes):
    sem = _StubSemantic(bible, [(23040031, 0.90), (19023001, 0.78), (43003016, 0.77)])
    d = Detector(bible, quotes, sem, semantic_min_margin=0.05)
    out = d.feed("those who wait on the lord get new strength like eagles", now=0)
    assert [s.reference for s in out] == ["Isaiah 40:31"]
    assert out[0].sources == ["paraphrase"]


def test_manual_lookup(bible, quotes):
    d = Detector(bible, quotes)
    s = d.parse_manual("rom 8 28-30")
    assert s.reference == "Romans 8:28-30"
    assert d.parse_manual("nonsense") is None


def test_detector_from_settings_uses_every_detector_setting(bible):
    from types import SimpleNamespace

    from app.detector import Detector

    s = SimpleNamespace(quote_min_score=82.0, quote_min_words=6, auto_suggest_threshold=0.7,
                        suggestion_cooldown_seconds=12.0, semantic_top_k=9,
                        semantic_min_margin=0.07)
    d = Detector.from_settings(bible, s)
    assert d.semantic_min_margin == 0.07 and d.fresh().semantic_min_margin == 0.07
    assert (d.quotes.min_score, d.quotes.min_words) == (82.0, 6)
    assert (d.suggest_threshold, d.cooldown, d.semantic_top_k) == (0.7, 12.0, 9)
    assert Detector.from_settings(bible, s, suggest_threshold=0.0).suggest_threshold == 0.0
