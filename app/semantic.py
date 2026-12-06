"""Paraphrase matching: bge-small sentence embeddings + a FAISS inner-product index.

Build the index once with `python scripts/build_index.py`; it is stored alongside the
DB. Vectors are L2-normalised so inner product == cosine similarity.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from .bible import Bible, Verse

# bge models recommend this prefix on the *query* side for retrieval.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    def encode(self, texts: list[str]) -> np.ndarray: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # lazy: heavy import

        self.model = SentenceTransformer(model_name, device=_best_device())

    def encode(self, texts: list[str]) -> np.ndarray:
        return self.model.encode(
            texts, batch_size=128, normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=len(texts) > 1000,
        ).astype("float32")


def _best_device() -> str:
    try:
        import torch

        if torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


class _NumpyIndex:
    """Fallback when faiss isn't installed (fine for 31k x 384)."""

    def __init__(self, vectors: np.ndarray):
        self.vectors = vectors

    def search(self, q: np.ndarray, k: int):
        sims = q @ self.vectors.T
        idx = np.argsort(-sims, axis=1)[:, :k]
        return np.take_along_axis(sims, idx, axis=1), idx


def build_index(vectors: np.ndarray):
    try:
        import faiss

        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return index
    except ImportError:
        return _NumpyIndex(vectors)


def save_index(index, path: Path) -> None:
    import faiss

    faiss.write_index(index, str(path))


def load_index(path: Path):
    import faiss

    return faiss.read_index(str(path))


@dataclass
class SemanticMatch:
    verse: Verse
    similarity: float
    confidence: float


class SemanticMatcher:
    def __init__(self, bible: Bible, embedder: Embedder, index=None,
                 floor: float = 0.55, ceiling: float = 0.85):
        self.bible = bible
        self.embedder = embedder
        self.floor = floor
        self.ceiling = ceiling
        if index is None:
            index = build_index(embedder.encode([v.text for v in bible.verses]))
        self.index = index

    @classmethod
    def from_settings(cls, bible: Bible, settings) -> "SemanticMatcher":
        embedder = SentenceTransformerEmbedder(settings.embedding_model)
        index = load_index(settings.index_path) if Path(settings.index_path).exists() else None
        return cls(bible, embedder, index, settings.semantic_floor, settings.semantic_ceiling)

    def to_confidence(self, sim: float) -> float:
        c = (sim - self.floor) / (self.ceiling - self.floor)
        return float(max(0.0, min(1.0, c)))

    def match(self, text: str, k: int = 5) -> list[SemanticMatch]:
        if len(text.split()) < 4:
            return []
        q = self.embedder.encode([QUERY_PREFIX + text])
        sims, idx = self.index.search(q, k)
        out = []
        for s, i in zip(sims[0], idx[0]):
            if i < 0:
                continue
            conf = self.to_confidence(float(s))
            if conf > 0:
                out.append(SemanticMatch(self.bible.verses[int(i)], float(s), round(conf, 3)))
        return out
