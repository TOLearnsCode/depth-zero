"""Paraphrase matching: bge-small sentence embeddings + an inner-product index.

Two engines make the same embeddings (CLS pooling, L2-normalised, so inner product ==
cosine similarity):
  torch  sentence-transformers + PyTorch, FAISS index (Apple Silicon: requirements-mac.txt)
  onnx   onnxruntime + HF tokenizers, plain numpy index (Intel Macs: PyTorch has no wheels
         for them, but onnxruntime is already there for faster-whisper)
Build the index once with `python scripts/build_index.py`; it is stored alongside the DB.
Anything missing raises ParaphraseUnavailable and the app carries on without paraphrases.
"""
from __future__ import annotations

import importlib.util
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from .bible import Bible, Verse

# bge models recommend this prefix on the *query* side for retrieval.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class ParaphraseUnavailable(Exception):
    """Paraphrase matching can't run here (missing packages, model or index). Not an error:
    references and exact quotes still work."""


class Embedder(Protocol):
    def encode(self, texts: list[str]) -> np.ndarray: ...


def _installed(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _is_apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def choose_engine(setting: str, apple_silicon: bool, torch_ok: bool, onnx_ok: bool) -> str | None:
    """'torch', 'onnx' or None (paraphrase off). auto: an M-chip Mac keeps PyTorch; every other
    machine prefers ONNX (lighter), and either one is used if it is the only one installed."""
    available = {"torch": torch_ok, "onnx": onnx_ok}
    if setting == "off":
        return None
    if setting in available:
        return setting if available[setting] else None
    order = ("torch", "onnx") if apple_silicon else ("onnx", "torch")
    return next((e for e in order if available[e]), None)


MAX_TOKENS = 512  # the model's limit; no verse or spoken window comes near it
ONNX_FILES = ["onnx/model.onnx", "tokenizer.json", "tokenizer_config.json",
              "special_tokens_map.json", "config.json", "vocab.txt"]


def onnx_model_dir(model_name: str, download: bool = False) -> Path:
    """Folder holding the official ONNX export (BAAI ships onnx/model.onnx in the same repo).
    At app start download=False: nothing is fetched, a missing model means paraphrase is off."""
    from huggingface_hub import snapshot_download  # lazy

    path = Path(snapshot_download(model_name, allow_patterns=ONNX_FILES,
                                  local_files_only=not download))
    if not (path / "onnx" / "model.onnx").exists():
        raise FileNotFoundError(f"{model_name}: onnx/model.onnx is not downloaded")
    return path


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # lazy: heavy import

        self.model = SentenceTransformer(model_name, device=_best_device())

    def encode(self, texts: list[str]) -> np.ndarray:
        return self.model.encode(
            texts, batch_size=128, normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=len(texts) > 1000,
        ).astype("float32")


class OnnxEmbedder:
    """bge-small through onnxruntime. Same vectors as SentenceTransformerEmbedder (cosine
    >= 0.999 in practice): CLS token of the last layer, then L2 normalisation."""

    def __init__(self, session, tokenizer, batch_size: int = 32):
        self.session = session
        self.tokenizer = tokenizer
        self.batch_size = batch_size
        self._inputs = [i.name for i in session.get_inputs()]

    @classmethod
    def load(cls, model_name: str, threads: int = 1, download: bool = False) -> "OnnxEmbedder":
        import onnxruntime as ort  # lazy: heavy imports
        from tokenizers import Tokenizer

        folder = onnx_model_dir(model_name, download)
        opts = ort.SessionOptions()
        # a few threads at most: Whisper is transcribing on the same CPU
        opts.intra_op_num_threads = max(1, threads)
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        session = ort.InferenceSession(str(folder / "onnx" / "model.onnx"), opts,
                                       providers=["CPUExecutionProvider"])
        # bge's tokenizer.json sets no padding or truncation; both are done here, per batch
        return cls(session, Tokenizer.from_file(str(folder / "tokenizer.json")))

    def encode(self, texts: list[str],
               progress: Callable[[int, int], None] | None = None) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype="float32")
        encodings = self.tokenizer.encode_batch(list(texts))
        order = sorted(range(len(texts)), key=lambda i: len(encodings[i].ids))  # little padding
        out: np.ndarray | None = None
        for start in range(0, len(order), self.batch_size):
            rows = order[start:start + self.batch_size]
            vecs = self._embed([encodings[i] for i in rows])
            if out is None:
                out = np.zeros((len(texts), vecs.shape[1]), dtype="float32")
            out[rows] = vecs
            if progress:
                progress(min(start + self.batch_size, len(order)), len(order))
        return out

    def _embed(self, encodings) -> np.ndarray:
        rows = [e.ids[:MAX_TOKENS] for e in encodings]
        ids = np.zeros((len(rows), max(len(r) for r in rows)), dtype=np.int64)
        mask = np.zeros_like(ids)
        for r, tokens in enumerate(rows):
            ids[r, :len(tokens)] = tokens
            mask[r, :len(tokens)] = 1
        feed = {"input_ids": ids, "attention_mask": mask,
                "token_type_ids": np.zeros_like(ids)}
        hidden = self.session.run(None, {k: feed[k] for k in self._inputs if k in feed})[0]
        cls = np.asarray(hidden[:, 0, :], dtype="float32")  # bge: CLS pooling
        norms = np.linalg.norm(cls, axis=1, keepdims=True)
        return cls / np.maximum(norms, 1e-12)


def _best_device() -> str:
    try:
        import torch

        if torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


class _NumpyIndex:
    """Brute-force index, no faiss needed (31k x 384 is a ~10 ms matmul)."""

    def __init__(self, vectors: np.ndarray):
        self.vectors = vectors

    @property
    def ntotal(self) -> int:
        return len(self.vectors)

    def search(self, q: np.ndarray, k: int):
        sims = q @ self.vectors.T
        k = min(k, sims.shape[1])
        top = np.argpartition(-sims, k - 1, axis=1)[:, :k]  # no full sort of 31k
        top_sims = np.take_along_axis(sims, top, axis=1)
        order = np.argsort(-top_sims, axis=1)
        return np.take_along_axis(top_sims, order, axis=1), np.take_along_axis(top, order, axis=1)


def build_index(vectors: np.ndarray):
    """Always the numpy index. faiss is never used for searching: on an M-chip Mac its OpenMP
    threads next to PyTorch's own OpenMP crashed the server (SIGSEGV in libomp) on the first
    paraphrase search, and brute force over 31k verses takes under a millisecond anyway."""
    return _NumpyIndex(np.ascontiguousarray(vectors, dtype=np.float32))


def _npy_path(path: Path) -> Path:
    return Path(path).with_suffix(".npy")


def save_index(index, path: Path) -> None:
    """The verse vectors go in a .npy file next to `path` (settings.index_path)."""
    np.save(_npy_path(path), np.asarray(index.vectors, dtype=np.float32))


def load_index(path: Path):
    path = Path(path)
    if _npy_path(path).exists():
        return _NumpyIndex(np.load(_npy_path(path)))
    if path.exists() and _installed("faiss"):
        # an install from before: convert its FAISS file once (single-threaded), then search
        # with numpy only (see build_index for why)
        import faiss

        old = faiss.read_index(str(path))
        index = _NumpyIndex(np.ascontiguousarray(old.reconstruct_n(0, old.ntotal), dtype=np.float32))
        try:
            save_index(index, path)
        except OSError:
            pass
        return index
    raise FileNotFoundError(f"no verse index at {path} (run scripts/build_index.py)")


def _index_size(index) -> int:
    return int(index.ntotal)


def load_embedder(settings, download: bool = False, threads: int | None = None):
    """(engine, embedder) for this machine, or ParaphraseUnavailable. `download` only for the
    installer / build_index.py: the running app never fetches anything."""
    engine = choose_engine(getattr(settings, "semantic_engine", "auto"), _is_apple_silicon(),
                           _installed("sentence_transformers"),
                           _installed("onnxruntime") and _installed("tokenizers")
                           and _installed("huggingface_hub"))
    if engine is None:
        raise ParaphraseUnavailable("needs sentence-transformers (M-chip Macs) or "
                                    "onnxruntime + tokenizers (Intel Macs)")
    try:
        if engine == "onnx":
            n = threads or getattr(settings, "semantic_threads", 1)
            return engine, OnnxEmbedder.load(settings.embedding_model, n, download)
        return engine, SentenceTransformerEmbedder(settings.embedding_model)
    except Exception as e:  # noqa: BLE001  missing model files, bad install, out of memory
        raise ParaphraseUnavailable(f"{type(e).__name__}: {e}") from e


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
        """Raises ParaphraseUnavailable (never anything else) when this machine can't do it."""
        engine, embedder = load_embedder(settings)
        try:
            try:
                index = load_index(settings.index_path)
            except FileNotFoundError:
                if engine == "onnx":  # embedding 31k verses at start-up would freeze the app
                    raise ParaphraseUnavailable(
                        "the verse index is not built yet (run scripts/build_index.py)") from None
                index = None  # torch: built in memory, as before
            if index is not None and _index_size(index) != len(bible.verses):
                raise ParaphraseUnavailable(
                    f"the verse index has {_index_size(index)} verses but the Bible has "
                    f"{len(bible.verses)}; rebuild it with scripts/build_index.py")
            return cls(bible, embedder, index, settings.semantic_floor, settings.semantic_ceiling)
        except ParaphraseUnavailable:
            raise
        except Exception as e:  # noqa: BLE001  bad index file, out of memory...
            raise ParaphraseUnavailable(f"{type(e).__name__}: {e}") from e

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
