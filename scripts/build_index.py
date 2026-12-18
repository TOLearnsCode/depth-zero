"""Embed every verse with bge-small and write the verse index next to the database.

Run once after build_bible_db.py. M-chip Mac: sentence-transformers on the GPU, data/verses.npy
(about 1-2 min). Intel Mac: onnxruntime on the CPU, data/verses.npy (a few minutes; the
installer runs it). If this Mac can't do paraphrase matching it says so and exits 1; the app
works without it.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.bible import Bible  # noqa: E402
from app.config import settings  # noqa: E402
from app.semantic import ParaphraseUnavailable, build_index, load_embedder, save_index  # noqa: E402


def main() -> int:
    bible = Bible(settings.db_path)
    print(f"Preparing paraphrase matching: reading {len(bible)} verses ({bible.translation}) ...",
          flush=True)
    t = time.time()
    try:
        # the installer runs this alone, so it may use every core (the app itself uses 1)
        engine, emb = load_embedder(settings, download=True, threads=os.cpu_count() or 2)
        texts = [v.text for v in bible.verses]
        if engine == "onnx":
            last = [0.0]

            def progress(done: int, total: int) -> None:
                if time.time() - last[0] > 15 or done == total:
                    last[0] = time.time()
                    print(f"  {done * 100 // total}% done ({time.time() - t:.0f}s so far)", flush=True)
            vectors = emb.encode(texts, progress=progress)
        else:
            vectors = emb.encode(texts)
        save_index(build_index(vectors), settings.index_path)
    except ParaphraseUnavailable as e:
        print(f"Paraphrase matching will stay off on this Mac ({e}).")
        print("Scripture works without it: spoken references and exact quotes are still found.")
        return 1
    print(f"Done: paraphrase matching is ready ({vectors.shape[0]} verses, {time.time() - t:.0f}s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
