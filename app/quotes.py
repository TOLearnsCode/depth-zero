"""Exact / near-exact quote matching with rapidfuzz.

Spoken quotes are noisy (STT errors, "thee" vs "you", dropped words), so we use
fuzzy partial matching. To keep it fast over 31k verses we first shortlist verses
that share several *rare* words with the speech via an inverted index.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from rapidfuzz import fuzz

from .bible import Bible, Verse

_WORD = re.compile(r"[a-z']+")
STOPWORDS = set(
    """a an and are as at be but by for from had has have he her him his i in is it its
    me my not of on or our shall she so that the their them then there they this thou thee
    thy to unto up us was we were what when which who will with ye you your yea o all
    also into upon hath did do said say says let""".split()
)


def norm_words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


@dataclass
class QuoteMatch:
    verse: Verse
    score: float  # 0..100 rapidfuzz
    confidence: float  # 0..1


class QuoteMatcher:
    def __init__(self, bible: Bible, min_score: float = 80.0, min_words: int = 5,
                 max_candidates: int = 400):
        self.bible = bible
        self.min_score = min_score
        self.min_words = min_words
        self.max_candidates = max_candidates
        self.norm_text: list[str] = []
        self.norm_len: list[int] = []
        self.index: dict[str, list[int]] = defaultdict(list)
        df: Counter[str] = Counter()
        for i, v in enumerate(bible.verses):
            words = norm_words(v.text)
            self.norm_text.append(" ".join(words))
            self.norm_len.append(len(words))
            for w in set(words):
                if w not in STOPWORDS and len(w) > 2:
                    self.index[w].append(i)
                    df[w] += 1
        n = len(bible.verses)
        self.idf = {w: math.log(n / c) for w, c in df.items()}

    def _candidates(self, words: list[str]) -> list[int]:
        scores: dict[int, float] = defaultdict(float)
        for w in set(words):
            idf = self.idf.get(w)
            if idf is None or idf < 2.0:  # skip very common content words
                continue
            for i in self.index[w]:
                scores[i] += idf
        # require overlap on more than one rare word (filter first: most verses share one)
        kept = [(i, s) for i, s in scores.items() if s >= 6.0]
        kept.sort(key=lambda x: x[1], reverse=True)  # stable: ties keep index order
        return [i for i, _ in kept[:self.max_candidates]]

    FRAG = 8  # words per verse fragment
    STEP = 4
    MIN_CONTENT = 3   # distinct content words the matched speech must share ...
    MIN_RARITY = 7.0  # ... or a summed idf this high (two genuinely rare words)

    def _substantive(self, words: list[str], region: str) -> bool:
        """Is the overlap more than a stock phrase?

        "in the house of the Lord", "the Son of God" or "the word of the Lord" turn
        up in hundreds of verses and in everyday preaching; matching one of them is
        not quoting any particular verse. Require several shared content words, or
        rare ones ("the Lord is my shepherd": shepherd is rare).
        """
        return self._enough({w for w in words if w not in STOPWORDS and len(w) > 2}
                            & set(region.split()))

    def _enough(self, shared: set[str]) -> bool:
        if len(shared) >= self.MIN_CONTENT:
            return True
        return sum(self.idf.get(w, 0.0) for w in shared) >= self.MIN_RARITY

    def _match(self, needle: str, speech: str) -> float:
        """Fuzzy score of `needle` inside `speech`, 0 unless the overlap is substantive."""
        # Cheap pre-check, same answer: the matched region is part of `speech`, so a
        # content word it shares with `needle` is a substring of `speech`. If those
        # can't add up to a substantive overlap, skip the fuzzy alignment.
        if not self._enough({w for w in needle.split()
                             if w not in STOPWORDS and len(w) > 2 and w in speech}):
            return 0.0
        if len(needle) <= len(speech):
            al = fuzz.partial_ratio_alignment(needle, speech, score_cutoff=self.min_score)
            region = speech[al.dest_start:al.dest_end] if al else ""
        else:  # speech is a quote of part of a short verse
            al = fuzz.partial_ratio_alignment(speech, needle, score_cutoff=self.min_score)
            region = speech
        if not al or not self._substantive(needle.split(), region):
            return 0.0
        return al.score

    def _score(self, verse_text: str, speech: str, nspeech: int | None = None) -> tuple[float, int]:
        """Return (best fuzzy score, approx. number of verse words matched).

        Short verses are matched whole. Long verses are also cut into overlapping
        8-word fragments so a partial quote surrounded by preaching still scores.
        """
        vwords = verse_text.split()
        best, span = 0.0, 0
        if nspeech is None:
            nspeech = len(speech.split())
        if nspeech >= min(len(vwords), self.FRAG):
            s = self._match(verse_text, speech)
            if s:
                best, span = s, min(len(vwords), nspeech)
        if len(vwords) > self.FRAG + 2:
            good, fbest = 0, 0.0
            for k in range(0, len(vwords) - self.FRAG + 1, self.STEP):
                s = self._match(" ".join(vwords[k:k + self.FRAG]), speech)
                if s:
                    good += 1
                    fbest = max(fbest, s)
            if good:
                fspan = min(len(vwords), self.FRAG + self.STEP * (good - 1))
                if self._confidence(fbest, fspan) >= self._confidence(best, span):
                    best, span = fbest, fspan
        return best, span

    def _confidence(self, score: float, span_words: int) -> float:
        """Score 80..100 -> 0.55..1.0, damped for short spans."""
        if score < self.min_score:
            return 0.0
        base = 0.55 + 0.45 * (score - self.min_score) / (100 - self.min_score)
        return base * (0.75 + 0.25 * min(1.0, span_words / 10))

    def match(self, text: str, limit: int = 3) -> list[QuoteMatch]:
        words = norm_words(text)
        if len(words) < self.min_words:
            return []
        speech = " ".join(words)
        out: list[QuoteMatch] = []
        for i in self._candidates(words):
            score, span_words = self._score(self.norm_text[i], speech, len(words))
            if score < self.min_score or span_words < self.min_words:
                continue
            conf = self._confidence(score, span_words)
            out.append(QuoteMatch(self.bible.verses[i], round(score, 1), round(conf, 3)))
        out.sort(key=lambda m: (m.confidence, m.score), reverse=True)
        return out[:limit]
