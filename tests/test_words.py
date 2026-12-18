"""Menu > Word list: names Whisper should spell right. Saved in data/words.json, fed to Whisper
as part of its prompt, and never able to put a verse reference in it."""
import json

import pytest
from fastapi.testclient import TestClient

from app import offline, server, words
from app.config import settings
from app.detector import Detector
from app.incremental import BackgroundProcess
from app.transcribe import LiveStepper


# ------------------------------------------------------------------ cleaning the list

def test_one_word_or_name_per_line_blank_lines_and_notes_ignored():
    p = words.parse("Habakkuk\n\n  Zerubbabel  \n# the pastor's name goes here\nHoly Ghost\n")
    assert p.kept == ["Habakkuk", "Zerubbabel", "Holy Ghost"]
    assert p.dropped == []


def test_commas_work_like_new_lines_and_repeats_are_ignored():
    assert words.parse("Hosanna, Hallelujah\nhosanna").kept == ["Hosanna", "Hallelujah"]


@pytest.mark.parametrize("line", [
    "John 3:16", "Romans 8", "1 Corinthians", "Psalm 23", "2024",
    "John three sixteen", "First Corinthians", "Romans eight twenty eight", "Genesis chapter",
    "verse", "John 3 16",
])
def test_lines_that_could_be_a_reference_are_left_out_and_say_why(line):
    p = words.parse(f"Habakkuk\n{line}\nTithe")
    assert p.kept == ["Habakkuk", "Tithe"]
    assert [d.line for d in p.dropped] == [line]
    assert p.dropped[0].reason  # a plain-English reason


def test_reasons_are_plain_english():
    p = words.parse("John 3:16\nChapter\nJohn three")
    assert {d.line: d.reason for d in p.dropped} == {
        "John 3:16": "it has a number in it",
        "Chapter": "it has a chapter or verse word in it",
        "John three": "it has a number in it",
    }


def test_a_book_name_on_its_own_is_fine():
    assert words.parse("Habakkuk\nJohn\nPhilippians").kept == ["Habakkuk", "John", "Philippians"]


def test_a_long_line_is_left_out():
    p = words.parse("Habakkuk\nthe Lord is my shepherd I shall not want")
    assert p.kept == ["Habakkuk"]
    assert "too long" in p.dropped[0].reason


def test_the_list_has_a_length_cap_and_says_what_did_not_fit():
    letters = "abcdefghijklmnopqrstuvwxyz"
    many = [f"Name{letters[i // 26]}{letters[i % 26]}x" for i in range(200)]
    p = words.parse("\n".join(many))
    assert 0 < len(p.kept) < 200
    assert len(", ".join(p.kept)) <= words.MAX_CHARS
    assert p.kept == many[: len(p.kept)]  # the top of the list wins
    assert p.too_many == many[len(p.kept):]


# ------------------------------------------------------------------ saving

def test_the_starter_list_shows_until_the_owner_saves_their_own(tmp_path):
    assert not settings.words_path.exists()
    assert words.load_text() == words.DEFAULT_TEXT
    assert "Melchizedek" in words.parse(words.DEFAULT_TEXT).kept


def test_save_and_load_round_trip_in_words_json():
    p = words.save("Pastor Adeyemi\nHabakkuk\nJohn 3:16")
    assert p.kept == ["Pastor Adeyemi", "Habakkuk"] and len(p.dropped) == 1
    assert settings.words_path.name == "words.json"
    assert json.loads(settings.words_path.read_text())["text"].startswith("Pastor Adeyemi")
    assert words.load_text() == "Pastor Adeyemi\nHabakkuk\nJohn 3:16"
    assert words.current() == ["Pastor Adeyemi", "Habakkuk"]


def test_a_damaged_file_falls_back_to_the_starter_list():
    settings.words_path.parent.mkdir(parents=True, exist_ok=True)
    settings.words_path.write_text("{not json")
    assert words.load_text() == words.DEFAULT_TEXT


def test_an_empty_saved_list_means_no_words_not_the_starter_list():
    words.save("")
    assert words.current() == []
    assert words.effective_prompt() == settings.whisper_prompt


# ------------------------------------------------------------------ the prompt

def test_prompt_is_the_usual_prompt_then_the_words_not_already_in_it():
    words.save("Habakkuk\nabraham\nPastor Adeyemi")
    prompt = words.effective_prompt()
    assert prompt.startswith(settings.whisper_prompt)
    assert prompt.endswith("Habakkuk, Pastor Adeyemi.")
    assert prompt.lower().count("abraham") == 1  # already in the usual prompt


def test_prompt_changes_when_the_words_change():
    words.save("Habakkuk")
    a = words.effective_prompt()
    words.save("Zerubbabel")
    assert words.effective_prompt() != a


def test_echoing_the_whole_prompt_or_the_starter_words_detects_nothing(bible, quotes):
    d = Detector(bible, quotes)
    for text in (words.effective_prompt(), ", ".join(words.parse(words.DEFAULT_TEXT).kept),
                 " ".join(words.parse(words.DEFAULT_TEXT).kept)):
        assert d.feed(text, now=0) == []
        d.reset()


def test_the_real_bible_agrees_when_it_is_installed():
    """The test fixture holds a few verses; this uses the full KJV if this Mac has it."""
    from app.bible import Bible
    from app.quotes import QuoteMatcher
    real = settings.db_path
    if not real.exists():
        pytest.skip("no data/bible.sqlite here")
    bible = Bible(real)
    d = Detector(bible, QuoteMatcher(bible))
    assert d.feed(words.effective_prompt(), now=0) == []


# ------------------------------------------------------------------ where the prompt goes

def test_live_windows_use_the_word_list(monkeypatch):
    seen = []

    class T:
        def transcribe(self, audio, prompt=""):
            seen.append(prompt)
            return "hello"
    words.save("Habakkuk")
    stepper = LiveStepper(T(), words.effective_prompt())
    stepper.step([0.0], "earlier words")
    assert "Habakkuk" in seen[0] and seen[0].endswith("earlier words")


def test_the_server_gives_the_live_stepper_the_word_list(monkeypatch):
    made = []

    def stepper(transcriber, prompt):
        made.append(prompt)
        raise RuntimeError("seen enough")  # _run reports it and stops: only the prompt matters here
    monkeypatch.setattr(server, "LiveStepper", stepper)
    monkeypatch.setattr(settings, "fake_transcriber", True)
    words.save("Habakkuk")
    hub = server.Hub()
    hub._run()
    assert made and "Habakkuk" in made[0] and made[0].startswith(settings.whisper_prompt)


def test_the_background_worker_is_handed_the_words(monkeypatch):
    popen = []
    monkeypatch.setattr("app.incremental.subprocess.Popen",
                        lambda cmd, **kw: popen.append(cmd) or type("P", (), {"poll": lambda s: None})())
    words.save("Habakkuk")
    BackgroundProcess.spawn(__import__("pathlib").Path("x.wav"), words.effective_prompt())
    assert "--prompt" in popen[0]
    assert "Habakkuk" in popen[0][popen[0].index("--prompt") + 1]


def test_the_worker_uses_the_prompt_it_was_given(monkeypatch, tmp_path):
    import app.incremental as inc
    seen = {}

    class Fake:
        def __init__(self, wav, chunker, key, **kw):
            seen["prompt"], seen["key"] = kw["prompt"], key

        def advance(self, final=False):
            raise SystemExit

    monkeypatch.setattr(inc, "IncrementalTranscriber", Fake)
    chunker = lambda audio, prompt="": []  # noqa: E731
    chunker.model = "m"
    with pytest.raises(SystemExit):
        inc.run_worker(tmp_path / "a.wav", make_chunker=lambda threads, batched: chunker,
                       prompt="usual Habakkuk")
    assert seen["prompt"] == "usual Habakkuk"
    assert seen["key"] == offline.state_key("m", "usual Habakkuk")


def test_the_after_service_pass_uses_the_word_list(monkeypatch, tmp_path):
    from app import transcribe as t
    seen = []
    monkeypatch.setattr(offline, "transcribe_full", lambda path, model, lang, prompt, eng, threads:
                        seen.append(prompt) or [])
    monkeypatch.setattr(t, "final_chain", lambda: [("faster", "m")])
    monkeypatch.setattr(t, "load_first", lambda chain, load: (load("faster", "m"), "faster", "m", False))
    words.save("Habakkuk")
    offline.transcribe_with_settings(tmp_path / "a.wav", incremental=False)
    assert "Habakkuk" in seen[0]


def test_saved_progress_is_not_reused_when_the_words_change():
    words.save("Habakkuk")
    a = offline.state_key("m")
    assert offline.state_key("m") == a
    words.save("Zerubbabel")
    assert offline.state_key("m") != a


# ------------------------------------------------------------------ the panel's endpoints

@pytest.fixture
def api(bible, quotes):
    server.hub.detector = Detector(bible, quotes)
    with TestClient(server.app) as c:
        yield c


def test_get_shows_the_starter_list_and_the_rules(api):
    r = api.get("/api/words").json()
    assert r["text"] == words.DEFAULT_TEXT
    assert r["max_chars"] == words.MAX_CHARS
    assert r["dropped"] == [] and r["too_many"] == []


def test_put_saves_and_reports_what_was_left_out(api):
    r = api.put("/api/words", json={"text": "Habakkuk\nJohn 3:16\n"}).json()
    assert r["ok"] is True
    assert r["kept"] == ["Habakkuk"]
    assert r["dropped"] == [{"line": "John 3:16", "reason": "it has a number in it"}]
    assert api.get("/api/words").json()["text"] == "Habakkuk\nJohn 3:16\n"


def test_words_follow_the_access_rules(api, monkeypatch):
    monkeypatch.setattr(server, "_local", lambda conn: False)
    assert api.get("/api/words").status_code == 403
    monkeypatch.setattr(server, "_local", lambda conn: True)
    r = api.put("/api/words", json={"text": "x"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_the_panel_offers_the_word_list(api):
    html = api.get("/").text
    assert 'id="words-open"' in html and 'id="words-dialog"' in html
    assert "/api/words" in api.get("/static/operator.js").text
