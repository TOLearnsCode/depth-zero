"""Settings. Override any field with an env var prefixed SCRIPTURE_, e.g.
SCRIPTURE_AUDIO_DEVICE="BlackHole 2ch" or SCRIPTURE_AUTO_SUGGEST_THRESHOLD=0.7.
"""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def model_chain(primary: str, fallbacks: list[str]) -> list[str]:
    """`primary` first, then the fallbacks in order, without repeats."""
    out: list[str] = []
    for m in [primary, *fallbacks]:
        if m not in out:
            out.append(m)
    return out


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCRIPTURE_", env_file=".env", extra="ignore")

    # --- data ---
    db_path: Path = DATA / "bible.sqlite"
    index_path: Path = DATA / "verses.faiss"
    translation: str = "KJV"
    log_dir: Path = DATA / "logs"  # one JSON service log per session
    test_dir: Path = DATA / "test"  # the recording picked for 'Test with a recording' (one at a time)
    # 'Transcribe a recording': uploaded files wait here while they are transcribed (one at a time)
    transcribe_dir: Path = DATA / "transcribe"
    upload_max_bytes: int = 2 * 1024**3  # ~2 GB: a 1.5 h 16 kHz WAV is ~170 MB; phone m4a/mp3 are smaller
    words_path: Path = DATA / "words.json"  # Menu > Word list (app/words.py)
    # one tidy folder per service ("Transcriptions - Sunday 13 December 2026"),
    # refreshed after Stop and on every download
    export_dir: Path = Path.home() / "Documents" / "Service Transcriptions"

    # --- audio ---
    audio_device: str | None = None  # name or index; None = system default
    sample_rate: int = 16_000
    window_seconds: float = 6.0
    hop_seconds: float = 3.0  # a new 6 s window every 3 s: windows overlap by half
    silence_rms: float = 0.004  # windows quieter than this are skipped
    silence_warn_seconds: float = 20.0  # no sound this long while listening -> "No sound" warning
    sound_test_seconds: float = 5.0  # Menu > Sound input > Test sound listens this long
    audio_config_path: Path = DATA / "audio.json"  # the input chosen in the panel (by name)
    record_audio: bool = True  # save the feed to data/logs/<start>.wav
    post_transcribe: bool = True  # after Stop, whole-recording transcript into <start>.final.*
    # Intel (faster-whisper): transcribe the recording in ~5 minute chunks DURING the service,
    # at low priority and only while live keeps up, so after Stop just the tail is left.
    background_transcribe: bool = True
    background_chunk_seconds: float = 300.0
    background_search_seconds: float = 30.0  # look this far either side of a cut for a pause

    # --- speech to text ---
    # "mlx" (Apple Silicon, fastest), "faster" (faster-whisper: Intel Macs, Windows,
    # Linux) or "auto" (mlx on Apple Silicon, faster everywhere else).
    whisper_engine: str = "auto"
    # Live model (must keep up with speech) and after-service model (accuracy; it can
    # take as long as it needs). None = the engine's default, see app/transcribe.py:
    #   mlx:    whisper-large-v3-turbo for both
    #   faster: small.en live, large-v3-turbo after the service (same model as the M-chip
    #           Macs, so the same accuracy, only slower). "large-v3" is the most accurate.
    whisper_model: str | None = None
    final_model: str | None = None
    whisper_language: str = "en"
    # Backup models (faster-whisper names), tried in order when a model fails to load, download
    # or runs out of memory; nothing to switch on. The chain is the model above (a custom one
    # first) followed by these. After service / background: large-v3-turbo -> distil-large-v3
    # -> small.en. Live: small.en -> base.en. Pre-downloaded by the installer.
    live_fallback_models: list[str] = ["base.en"]
    final_fallback_models: list[str] = ["distil-large-v3", "small.en"]
    # CPU threads for faster-whisper; 0 = half the cores, leaving the rest for OBS etc.
    cpu_threads: int = 0
    # Most tokens Whisper may write for one LIVE window (whole-file passes are not capped).
    # A 6 s window of fast preaching (~3.5 words/s, ~1.3 tokens a word, plus timestamps) is
    # ~35 tokens; on music Whisper once wrote "Music" 218 times, each token slowing it down.
    live_max_tokens: int = 64
    fake_transcriber: bool = False  # use FakeTranscriber (no Mac needed)
    # Apple Silicon, whole-recording pass: skip long stretches without speech (app/speech.py),
    # so Whisper does not invent words over music and silence. (faster-whisper has its own.)
    speech_filter: bool = True
    # Other Whisper filters for the same pass; compare them with scripts/compare_filters.py.
    # Off: each stretch is decoded on its own, so one bad guess (a loop, lost punctuation
    # during singing) is not carried into the next. Measured Dec 2026, see compare_filters.py.
    whisper_condition_on_previous: bool = False
    whisper_hallucination_silence: float = 0.0  # seconds; 0 = off (needs word times: slower)
    whisper_drop_bad_segments: bool = False  # low avg_logprob or very repetitive
    # Primes Whisper's vocabulary/style (Bible names, punctuation). Keep it short, and
    # never put verse references in it: Whisper sometimes echoes the prompt during
    # silence, which would be detected as a scripture.
    whisper_prompt: str = (
        "A church sermon with Bible readings. Abraham, Isaac, Jacob, Nebuchadnezzar, "
        "Melchizedek, Nicodemus, Gethsemane, Pharisees, Philippians, Thessalonians, Hallelujah."
    )

    # --- detection ---
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    semantic_enabled: bool = True
    # paraphrase engine: "auto" or "onnx" (the ONNX bge-small, every Mac) or "off". ONNX
    # threads are capped: Whisper is using the same CPU.
    semantic_engine: str = "auto"
    semantic_threads: int = 1
    semantic_top_k: int = 5
    semantic_floor: float = 0.55  # cosine sim mapped to confidence 0
    semantic_ceiling: float = 0.85  # cosine sim mapped to confidence 1
    # A paraphrase is only suggested when its verse beats the next-best verse by this much.
    # Measured on two real services (18 Dec 2026): generic praise/thanks talk never cleared
    # 0.045 (64 windows, all wrong), while 26 of 28 real paraphrases cleared 0.05.
    semantic_min_margin: float = 0.05
    quote_min_score: float = 80.0  # rapidfuzz partial_ratio cut-off
    quote_min_words: int = 5
    auto_suggest_threshold: float = 0.60  # highlight in operator panel
    auto_live_threshold: float | None = None  # if set, send live automatically
    # In the documents, a verse found ONLY by likeness of words (never said as a reference,
    # sent live or backed by paraphrase matching) needs this confidence to be printed as
    # certain; below it, it is listed under "Possible matches, please check". Chosen on three
    # real sermons (Dec 2026): every unrelated match that stood on its own scored under
    # 0.72 ("make a joyful noise" reached 0.71). Some real short quotes do too, and land in
    # that list to be checked.
    document_quote_min_confidence: float = 0.72
    suggestion_cooldown_seconds: float = 20.0  # don't re-suggest same verse

    # --- ProPresenter ---
    propresenter_enabled: bool = False
    propresenter_host: str = "127.0.0.1"
    propresenter_port: int = 1025
    propresenter_mode: str = "message"  # "message" or "stage"
    propresenter_message_id: str = "Scripture"  # message name, UUID or index
    propresenter_text_token: str = "Text"
    propresenter_reference_token: str = "Reference"
    # /display backgrounds (app/backgrounds.py): own uploads, the chosen one, upload size cap
    backgrounds_dir: Path = DATA / "backgrounds"
    display_config_path: Path = DATA / "display.json"
    background_max_bytes: int = 25 * 1024 * 1024
    # Saved by Menu > Connect ProPresenter (host, port, theme); overrides the values above.
    propresenter_config_path: Path = DATA / "propresenter.json"


settings = Settings()
