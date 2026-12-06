"""Embed every verse with bge-small and write the FAISS index (data/verses.faiss).

Run once after build_bible_db.py (≈1–2 min on an M4 using the MPS backend).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.bible import Bible  # noqa: E402
from app.config import settings  # noqa: E402
from app.semantic import SentenceTransformerEmbedder, build_index, save_index  # noqa: E402


def main() -> None:
    bible = Bible(settings.db_path)
    print(f"Embedding {len(bible)} verses ({bible.translation}) with {settings.embedding_model}")
    t = time.time()
    emb = SentenceTransformerEmbedder(settings.embedding_model)
    vectors = emb.encode([v.text for v in bible.verses])
    index = build_index(vectors)
    save_index(index, settings.index_path)
    print(f"Wrote {settings.index_path} ({vectors.shape}) in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
