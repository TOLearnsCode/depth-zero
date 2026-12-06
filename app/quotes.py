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
        self.index: dict[str, list[int]] = defaultdict(list)
        df: Counter[str] = Counter()
        for i, v in enumerate(bible.verses):
            words = norm_words(v.text)
            self.norm_text.append(" ".join(words))
            for w in set(words):
                if w not in STOPWORDS and len(w) > 2:
                    self.index[w].append(i)
                    df[w] += 1
        n = len(bible.verses)
        self.idf = {w: math.log(n / c) for w, c in df.items()}

    def _candidates(self, words: list[str]) -> list[int]:
        scores: Counter[int] = Counter()
        for w in set(words):
            idf = self.idf.get(w)
            if idf is None or idf < 2.0:  # skip very common content words
                continue
            for i in self.index[w]:
                scores[i] += idf
        # require overlap on more than one rare word
        return [i for i, s in scores.most_common(self.max_candidates) if s >= 6.0]

    FRAG = 8  # words per verse fragment
    STEP = 4

    def _score(self, verse_text: str, speech: str) -> tuple[float, int]:
        """Return (best fuzzy score, approx. number of verse words matched).

        Short verses are matched whole. Long verses are also cut into overlapping
        8-word fragments so a partial quote surrounded by preaching still scores.
        """
        vwords = verse_text.split()
        best, span = 0.0, 0
        if len(verse_text) <= len(speech):
            s = fuzz.partial_ratio(verse_text, speech, score_cutoff=self.min_score)
            if s:
                best, span = s, len(vwords)
        if len(vwords) > self.FRAG + 2:
            good, fbest = 0, 0.0
            for k in range(0, len(vwords) - self.FRAG + 1, self.STEP):
                frag = " ".join(vwords[k:k + self.FRAG])
                s = fuzz.partial_ratio(frag, speech, score_cutoff=self.min_score)
                if s:
                    good += 1
                    fbest = max(fbest, s)
            if good:
                fspan = min(len(vwords), self.FRAG + self.STEP * (good - 1))
                if fspan >= span:
                    best, span = max(best, fbest), fspan
        return best, span

    def match(self, text: str, limit: int = 3) -> list[QuoteMatch]:
        words = norm_words(text)
        if len(words) < self.min_words:
            return []
        speech = " ".join(words)
        out: list[QuoteMatch] = []
        for i in self._candidates(words):
            score, span_words = self._score(self.norm_text[i], speech)
            if score < self.min_score or span_words < self.min_words:
                continue
            # Confidence: score 80..100 -> 0.55..1.0, damped for short spans.
            base = 0.55 + 0.45 * (score - self.min_score) / (100 - self.min_score)
            length_factor = min(1.0, span_words / 10)
            conf = base * (0.75 + 0.25 * length_factor)
            out.append(QuoteMatch(self.bible.verses[i], round(score, 1), round(conf, 3)))
        out.sort(key=lambda m: (m.confidence, m.score), reverse=True)
        return out[:limit]
