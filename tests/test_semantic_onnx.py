"""Paraphrase matching on every Mac: the ONNX embedder, engine choice, the numpy index file
and the 'never fail to start' rule. No model download and no onnxruntime needed: a fake
session and tokenizer stand in for them."""
from types import SimpleNamespace

import numpy as np
import pytest

from app import semantic
from app.semantic import (OnnxEmbedder, SemanticMatcher, _NumpyIndex, choose_engine, load_index,
                          save_index)

DIM = 4


class FakeEncoding:
    def __init__(self, ids):
        self.ids = ids
        self.attention_mask = [1] * len(ids)
        self.type_ids = [0] * len(ids)


class FakeTokenizer:
    """One 'token' per word; the id is the word's length, so batches really have ragged lengths."""

    def __init__(self):
        self.batches = []

    def encode_batch(self, texts):
        self.batches.append(list(texts))
        return [FakeEncoding([101] + [len(w) for w in t.split()] + [102]) for t in texts]


class FakeSession:
    """last_hidden_state[b, t] = [id, position, sum of the row's real ids, 1]: the CLS vector
    of a text is [101, 0, S, 1] whatever batch it lands in, and mean pooling would differ."""

    def __init__(self, names=("input_ids", "attention_mask", "token_type_ids")):
        self.names = names
        self.feeds = []

    def get_inputs(self):
        return [SimpleNamespace(name=n) for n in self.names]

    def run(self, _outputs, feed):
        self.feeds.append(feed)
        ids = feed["input_ids"]
        b, t = ids.shape
        out = np.zeros((b, t, DIM), dtype="float32")
        for i in range(b):
            for j in range(t):
                out[i, j] = [ids[i, j], j, (ids[i] * feed["attention_mask"][i]).sum(), 1]
        return [out]


def test_onnx_embedder_uses_cls_token_and_l2_normalises():
    emb = OnnxEmbedder(FakeSession(), FakeTokenizer())
    vec = emb.encode(["in the beginning"])
    assert vec.shape == (1, DIM) and vec.dtype == np.float32
    expected = np.array([101, 0, 101 + 2 + 3 + 9 + 102, 1], dtype="float32")
    assert np.allclose(vec[0], expected / np.linalg.norm(expected))
    assert np.isclose(np.linalg.norm(vec[0]), 1.0)


def test_onnx_embedder_returns_rows_in_input_order_despite_length_batching():
    tok = FakeTokenizer()
    sess = FakeSession()
    emb = OnnxEmbedder(sess, tok, batch_size=2)
    texts = ["a b c d e f", "a", "a b c", "a b", "a b c d"]
    one_by_one = np.vstack([OnnxEmbedder(FakeSession(), FakeTokenizer()).encode([t]) for t in texts])
    batched = emb.encode(texts)
    assert np.allclose(batched, one_by_one)
    assert len(sess.feeds) == 3  # 5 texts in batches of 2
    assert max(f["input_ids"].shape[0] for f in sess.feeds) == 2


def test_onnx_embedder_pads_and_masks_each_batch_to_its_longest_text():
    sess = FakeSession()
    OnnxEmbedder(sess, FakeTokenizer(), batch_size=8).encode(["a b c d", "a"])
    feed = sess.feeds[0]
    assert feed["input_ids"].shape == (2, 6)
    assert feed["input_ids"].dtype == np.int64
    assert sorted(feed["attention_mask"].sum(axis=1).tolist()) == [3, 6]
    assert set(feed) == {"input_ids", "attention_mask", "token_type_ids"}


def test_onnx_embedder_only_feeds_inputs_the_model_declares():
    sess = FakeSession(names=("input_ids", "attention_mask"))
    OnnxEmbedder(sess, FakeTokenizer()).encode(["hello there"])
    assert set(sess.feeds[0]) == {"input_ids", "attention_mask"}


def test_onnx_embedder_empty_input():
    assert OnnxEmbedder(FakeSession(), FakeTokenizer()).encode([]).shape == (0, 0)


# --- engine choice -------------------------------------------------------------------

@pytest.mark.parametrize("setting,onnx_ok,expected", [
    ("auto", True, "onnx"),     # every Mac, M-chip included: no PyTorch
    ("auto", False, None),      # nothing installed (macOS 10.12-10.14): paraphrase stays off
    ("onnx", True, "onnx"),
    ("onnx", False, None),
    ("torch", True, "onnx"),    # an old setting: same vectors, so ONNX does it
    ("off", True, None),
])
def test_choose_engine(setting, onnx_ok, expected):
    assert choose_engine(setting, onnx_ok) == expected


def test_paraphrase_never_imports_pytorch(bible, tmp_path, monkeypatch, embedder):
    """M-chip Macs used sentence-transformers + PyTorch; the ONNX engine gives the same vectors."""
    import sys
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setattr(semantic, "_installed", lambda module: True)
    monkeypatch.setattr(semantic.OnnxEmbedder, "load", classmethod(lambda cls, *a, **k: embedder))
    save_index(_NumpyIndex(embedder.encode([v.text for v in bible.verses])), tmp_path / "verses.faiss")
    assert SemanticMatcher.from_settings(bible, _settings(tmp_path, "auto")).match(bible.verses[3].text)
    assert not hasattr(semantic, "SentenceTransformerEmbedder")


# --- numpy index file ----------------------------------------------------------------

def test_numpy_index_saves_and_loads_without_faiss(tmp_path):
    vecs = np.eye(3, dtype="float32")
    save_index(_NumpyIndex(vecs), tmp_path / "verses.faiss")
    assert (tmp_path / "verses.npy").exists()
    loaded = load_index(tmp_path / "verses.faiss")
    sims, idx = loaded.search(np.array([[0, 1, 0]], dtype="float32"), 2)
    assert idx[0][0] == 1 and np.isclose(sims[0][0], 1.0)


def test_load_index_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_index(tmp_path / "verses.faiss")


def test_numpy_index_returns_top_k_sorted():
    rng = np.random.default_rng(0)
    vecs = rng.normal(size=(200, 8)).astype("float32")
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    sims, idx = _NumpyIndex(vecs).search(vecs[7:8], 5)
    assert idx[0][0] == 7
    assert list(sims[0]) == sorted(sims[0], reverse=True)
    assert list(idx[0]) == list(np.argsort(-(vecs @ vecs[7]))[:5])


# --- SemanticMatcher.from_settings ---------------------------------------------------

def _settings(tmp_path, engine="onnx"):
    return SimpleNamespace(embedding_model="x/y", index_path=tmp_path / "verses.faiss",
                           semantic_floor=0.55, semantic_ceiling=0.85,
                           semantic_engine=engine, semantic_threads=1)


@pytest.mark.parametrize("engine", ["onnx", "auto"])
def test_from_settings_off_when_no_engine_is_installed(bible, tmp_path, monkeypatch, engine):
    monkeypatch.setattr(semantic, "_installed", lambda module: False)
    with pytest.raises(semantic.ParaphraseUnavailable):
        SemanticMatcher.from_settings(bible, _settings(tmp_path, engine))


def test_from_settings_onnx_needs_a_prebuilt_index(bible, tmp_path, monkeypatch, embedder):
    """Embedding 31k verses while the app starts would freeze it for minutes on an Intel Mac."""
    monkeypatch.setattr(semantic, "_installed", lambda module: True)
    monkeypatch.setattr(semantic.OnnxEmbedder, "load", classmethod(lambda cls, *a, **k: embedder))
    with pytest.raises(semantic.ParaphraseUnavailable, match="index"):
        SemanticMatcher.from_settings(bible, _settings(tmp_path))


def test_from_settings_onnx_with_prebuilt_index_matches(bible, tmp_path, monkeypatch, embedder):
    monkeypatch.setattr(semantic, "_installed", lambda module: True)
    monkeypatch.setattr(semantic.OnnxEmbedder, "load", classmethod(lambda cls, *a, **k: embedder))
    vecs = embedder.encode([v.text for v in bible.verses])
    save_index(_NumpyIndex(vecs), tmp_path / "verses.faiss")
    m = SemanticMatcher.from_settings(bible, _settings(tmp_path))
    verse = bible.verses[3]
    hits = m.match(verse.text)
    assert hits and hits[0].verse.id == verse.id


def test_from_settings_rejects_an_index_for_another_bible(bible, tmp_path, monkeypatch, embedder):
    monkeypatch.setattr(semantic, "_installed", lambda module: True)
    monkeypatch.setattr(semantic.OnnxEmbedder, "load", classmethod(lambda cls, *a, **k: embedder))
    save_index(_NumpyIndex(embedder.encode(["only", "two verses"])), tmp_path / "verses.faiss")
    with pytest.raises(semantic.ParaphraseUnavailable, match="verses"):
        SemanticMatcher.from_settings(bible, _settings(tmp_path))


def test_from_settings_turns_a_model_load_failure_into_unavailable(bible, tmp_path, monkeypatch):
    monkeypatch.setattr(semantic, "_installed", lambda module: True)

    def boom(cls, *a, **k):
        raise OSError("model files missing")
    monkeypatch.setattr(semantic.OnnxEmbedder, "load", classmethod(boom))
    with pytest.raises(semantic.ParaphraseUnavailable, match="model files missing"):
        SemanticMatcher.from_settings(bible, _settings(tmp_path))


# --- the app never fails to start because of paraphrase matching ----------------------

@pytest.mark.parametrize("error", [semantic.ParaphraseUnavailable("no model"), ImportError("x"),
                                   RuntimeError("onnxruntime crashed")])
def test_server_starts_without_paraphrase_matching(monkeypatch, tmp_path, bible, error):
    from app import server
    monkeypatch.setattr(server, "Bible", lambda path: bible)
    server.hub.status["semantic"] = True  # stale from an earlier start
    monkeypatch.setattr(server.settings, "semantic_enabled", True)

    def boom(cls, *a, **k):
        raise error
    monkeypatch.setattr(semantic.SemanticMatcher, "from_settings", classmethod(boom))
    detector = server.build_detector()
    assert detector.semantic is None
    assert server.hub.status["semantic"] is False
    assert detector.feed("and turn with me to John 3:16 tonight")  # references still work


def test_onnx_embedder_truncates_to_the_model_limit():
    sess = FakeSession()
    OnnxEmbedder(sess, FakeTokenizer()).encode([" ".join(["w"] * 700)])
    assert sess.feeds[0]["input_ids"].shape == (1, semantic.MAX_TOKENS)


# --- installer: the ONNX model is pre-downloaded wherever onnxruntime runs ------------

def _download_models_module():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "download_models", Path(__file__).parent.parent / "scripts" / "download_models.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("kind,wanted", [("intel", True), ("intel-old", False), ("mlx", True)])
def test_download_script_fetches_the_onnx_model_except_on_old_intel(kind, wanted):
    got = []
    _download_models_module().main([kind], fetch=lambda engine, model: got.append((engine, model)))
    assert (("onnx", "BAAI/bge-small-en-v1.5") in got) is wanted


def test_a_failed_onnx_download_only_warns(capsys):
    def fetch(engine, model):
        if engine == "onnx":
            raise OSError("offline")
    assert _download_models_module().main(["intel"], fetch=fetch) == 0
    assert "bge-small" in capsys.readouterr().out


def test_search_never_uses_faiss_even_when_installed(tmp_path, monkeypatch):
    """faiss's OpenMP threads next to PyTorch's crashed the server on an M4 (SIGSEGV in libomp)."""
    import sys
    import types
    import numpy as np
    from app.semantic import _NumpyIndex, build_index, load_index, save_index

    boom = types.ModuleType("faiss")
    boom.IndexFlatIP = lambda *a: pytest.fail("faiss must not be used for searching")
    monkeypatch.setitem(sys.modules, "faiss", boom)
    vecs = np.eye(3, 4, dtype=np.float32)
    index = build_index(vecs)
    assert isinstance(index, _NumpyIndex)
    save_index(index, tmp_path / "verses.faiss")
    assert isinstance(load_index(tmp_path / "verses.faiss"), _NumpyIndex)


def test_an_old_faiss_file_is_converted_once_to_numpy(tmp_path, monkeypatch):
    import sys
    import types
    import numpy as np
    from app import semantic

    vecs = np.eye(3, 4, dtype=np.float32)
    old = types.SimpleNamespace(ntotal=3, reconstruct_n=lambda start, n: vecs[start:start + n])
    fake = types.ModuleType("faiss")
    fake.read_index = lambda path: old
    monkeypatch.setitem(sys.modules, "faiss", fake)
    monkeypatch.setattr(semantic, "_installed", lambda name: True)
    (tmp_path / "verses.faiss").write_bytes(b"old")
    index = semantic.load_index(tmp_path / "verses.faiss")
    assert isinstance(index, semantic._NumpyIndex) and np.array_equal(index.vectors, vecs)
    assert (tmp_path / "verses.npy").exists()  # next start loads the .npy directly
