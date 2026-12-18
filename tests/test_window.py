"""The native window (app/window.py): close confirmation, URL handling, browser fallback.

No pywebview and no Mac needed: the server, the dialog and the window are all fakes."""
import io
import json
import sys
import urllib.error

import pytest

from app import window


# --------------------------------------------------------------------------- URL / port

def test_url_defaults_to_port_8000(monkeypatch):
    monkeypatch.delenv("SCRIPTURE_APP_PORT", raising=False)
    assert window.target_url([]) == "http://localhost:8000/"


def test_url_uses_the_port_the_launcher_uses(monkeypatch):
    monkeypatch.setenv("SCRIPTURE_APP_PORT", "8123")
    assert window.target_url([]) == "http://localhost:8123/"


def test_url_argument_wins_and_is_a_local_page(monkeypatch):
    monkeypatch.setenv("SCRIPTURE_APP_PORT", "8123")
    assert window.target_url(["http://localhost:9000/"]) == "http://localhost:9000/"


@pytest.mark.parametrize("bad", ["", "not a url", "file:///etc/passwd", "javascript:alert(1)",
                                 "http://evil.example.com/"])
def test_url_refuses_anything_but_this_mac(bad, monkeypatch):
    monkeypatch.delenv("SCRIPTURE_APP_PORT", raising=False)
    assert window.target_url([bad]) == "http://localhost:8000/"


def test_api_base_drops_the_path():
    assert window.api_base("http://localhost:8000/display?x=1") == "http://localhost:8000"


# --------------------------------------------------------------------------- talking to the server

class FakeHTTP:
    """Stands in for urllib's urlopen: records requests, answers from a table."""

    def __init__(self, listening=False, stop_status=200, down=False):
        self.listening, self.stop_status, self.down = listening, stop_status, down
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append((req.get_method(), req.full_url, dict(req.header_items())))
        if self.down:
            raise urllib.error.URLError("connection refused")
        if req.full_url.endswith("/api/state"):
            return io.BytesIO(json.dumps({"listening": self.listening}).encode())
        if req.full_url.endswith("/api/stop"):
            if self.stop_status != 200:
                raise urllib.error.HTTPError(req.full_url, self.stop_status, "x", {}, None)
            return io.BytesIO(b'{"ok": true}')
        raise AssertionError(req.full_url)


def test_server_reports_listening():
    assert window.Server("http://localhost:8000", FakeHTTP(listening=True)).listening() is True
    assert window.Server("http://localhost:8000", FakeHTTP(listening=False)).listening() is False


def test_server_down_counts_as_not_listening():
    assert window.Server("http://localhost:8000", FakeHTTP(down=True)).listening() is False


def test_stop_is_a_post_with_no_foreign_origin():
    http = FakeHTTP()
    assert window.Server("http://localhost:8000", http).stop() is True
    method, url, headers = http.requests[-1]
    assert (method, url) == ("POST", "http://localhost:8000/api/stop")
    assert "Origin" not in headers and "origin" not in {k.lower() for k in headers}


def test_stop_failure_is_reported():
    assert window.Server("http://localhost:8000", FakeHTTP(stop_status=500)).stop() is False
    assert window.Server("http://localhost:8000", FakeHTTP(down=True)).stop() is False


# --------------------------------------------------------------------------- close confirmation

def guard(listening, answers):
    """A CloseGuard with a fake server and a dialog that gives the queued answers."""
    http = FakeHTTP(listening=listening)
    asked = []

    def ask(message, yes):
        asked.append((message, yes))
        return answers.pop(0)

    return window.CloseGuard(window.Server("http://localhost:8000", http), ask), http, asked


def test_closing_while_not_listening_closes_with_no_dialog():
    g, http, asked = guard(False, [])
    assert g() is None  # None / True = let the window close; False cancels it
    assert asked == []
    assert all(m != "POST" for m, *_ in http.requests)


def test_closing_while_listening_asks_to_stop_and_quit():
    g, _, asked = guard(True, [False])
    g()
    assert len(asked) == 1
    assert "Stop listening and quit?" in asked[0][0]
    assert asked[0][1] == "Stop and quit"


def test_cancel_keeps_the_window_open_and_listening():
    g, http, _ = guard(True, [False])
    assert g() is False
    assert all(m != "POST" for m, *_ in http.requests)


def test_confirm_stops_then_closes():
    g, http, _ = guard(True, [True])
    assert g() is None
    assert [r[:2] for r in http.requests if r[0] == "POST"] == [("POST", "http://localhost:8000/api/stop")]


def test_failed_stop_asks_before_closing_anyway():
    http = FakeHTTP(listening=True, stop_status=500)
    answers = [True, False]  # yes stop; then "close anyway?" -> no
    asked = []
    g = window.CloseGuard(window.Server("http://localhost:8000", http),
                          lambda m, y: (asked.append(m), answers.pop(0))[1])
    assert g() is False  # stays open
    assert len(asked) == 2 and "couldn't" in asked[1].lower()


def test_dialog_error_never_traps_the_user():
    def boom(message, yes):
        raise RuntimeError("no AppKit")

    g = window.CloseGuard(window.Server("http://localhost:8000", FakeHTTP(listening=True)), boom)
    assert g() is None


# --------------------------------------------------------------------------- fallback

def test_browser_fallback_prefers_chrome_app_window():
    ran = []

    def run(cmd, **kw):
        ran.append(cmd)
        return type("R", (), {"returncode": 0})()

    assert window.open_in_browser("http://localhost:8000/", run) is True
    assert ran[0][:3] == ["open", "-Ra", "Google Chrome"]
    assert ran[1] == ["open", "-na", "Google Chrome", "--args", "--app=http://localhost:8000/", "--new-window"]


def test_browser_fallback_uses_default_browser_when_no_chromium():
    ran = []

    def run(cmd, **kw):
        ran.append(cmd)
        return type("R", (), {"returncode": 1 if cmd[:2] == ["open", "-Ra"] else 0})()

    window.open_in_browser("http://localhost:8000/", run)
    assert ran[-1] == ["open", "http://localhost:8000/"]
    assert len(ran) == 4  # three browsers probed, then the plain open


def test_missing_pywebview_falls_back_to_the_browser(monkeypatch):
    monkeypatch.setitem(sys.modules, "webview", None)  # import webview -> ImportError
    opened = []
    monkeypatch.setattr(window, "open_in_browser", lambda url, *a: opened.append(url) or True)
    assert window.main(["http://localhost:8000/"]) == 0
    assert opened == ["http://localhost:8000/"]


def test_window_that_fails_to_start_falls_back_to_the_browser(monkeypatch):
    class Boom:
        def create_window(self, *a, **k):
            raise RuntimeError("no display")

    monkeypatch.setitem(sys.modules, "webview", Boom())
    opened = []
    monkeypatch.setattr(window, "open_in_browser", lambda url, *a: opened.append(url) or True)
    assert window.main(["http://localhost:8000/"]) == 0
    assert opened == ["http://localhost:8000/"]


def test_native_window_is_titled_scripture_and_guarded(monkeypatch):
    calls = {}

    class Closing:
        def __iadd__(self, f):
            calls["closing"] = f
            return self

    class FakeWebview:
        settings = {"ALLOW_DOWNLOADS": False}

        def create_window(self, title, url, **kw):
            calls.update(title=title, url=url, kw=kw)
            w = type("Win", (), {})()
            w.events = type("E", (), {"closing": Closing()})()
            calls["win"] = w
            return w

        def start(self, **kw):
            calls["started"] = True

    monkeypatch.setitem(sys.modules, "webview", FakeWebview())
    monkeypatch.setattr(window, "brand_app", lambda: calls.setdefault("branded", True))
    monkeypatch.setattr(window, "open_in_browser", lambda *a: pytest.fail("no browser expected"))
    assert window.main(["http://localhost:8123/"]) == 0
    assert calls["title"] == "Scripture" and calls["url"] == "http://localhost:8123/"
    assert calls["kw"]["resizable"] is True and calls["kw"]["min_size"][0] >= 600
    assert calls["branded"] and calls["started"]
    assert callable(calls["closing"])
    assert sys.modules["webview"].settings["ALLOW_DOWNLOADS"] is True  # Menu > Download works
