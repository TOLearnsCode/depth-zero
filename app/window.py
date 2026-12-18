"""Scripture's own Mac window (run by Scripture.app: `python -m app.window [url]`).

Shows the operator panel in a native window (pywebview -> WKWebView) so the Dock and menu
bar say "Scripture". The server is not started here and keeps running after the window
closes, so the after-service transcript still finishes; opening the app again reattaches.

If pywebview is missing or the window won't start, the panel opens in Chrome/Edge/Brave
(--app) or the default browser instead: nobody is ever stuck. pywebview is imported lazily.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

TITLE = "Scripture"
DEFAULT_PORT = 8000
ICON = Path(__file__).parent / "assets" / "icon" / "icon-1024.png"
BROWSERS = ("Google Chrome", "Microsoft Edge", "Brave Browser")
QUESTION = "Stop listening and quit?"
DETAIL = "The recording is kept and the transcript is still made."


def target_url(argv: list[str], env=None) -> str:
    """The panel's address: the launcher's argument, else this app's port. Only a page on
    this Mac is accepted (the window is never pointed anywhere else)."""
    env = os.environ if env is None else env
    default = f"http://localhost:{env.get('SCRIPTURE_APP_PORT') or DEFAULT_PORT}/"
    if not argv:
        return default
    try:
        parts = urlsplit(argv[0].strip())
        ok = parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1") and parts.port != 0
    except ValueError:
        ok = False
    return argv[0].strip() if ok else default


def api_base(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class Server:
    """The two calls the window needs. Plain localhost requests with no Origin header, so
    the app's own checks (app/access.py) see an ordinary local client."""

    def __init__(self, base: str, opener=urllib.request.urlopen):
        self.base, self._open = base, opener

    def listening(self) -> bool:
        try:
            with self._open(urllib.request.Request(self.base + "/api/state"), timeout=2) as r:
                return bool(json.load(r).get("listening"))
        except (OSError, ValueError, urllib.error.URLError):
            return False  # server not there: nothing is listening

    def stop(self) -> bool:
        try:
            req = urllib.request.Request(self.base + "/api/stop", data=b"", method="POST")
            with self._open(req, timeout=8):
                return True
        except (OSError, urllib.error.URLError):
            return False


class CloseGuard:
    """pywebview `closing` handler: asks first when listening. Returns False to keep the
    window open; None lets it close. `ask(message, yes_button)` -> bool is the dialog."""

    def __init__(self, server: Server, ask):
        self.server, self.ask = server, ask

    def __call__(self):
        if not self.server.listening():
            return None
        try:
            if not self.ask(f"{QUESTION}\n\n{DETAIL}", "Stop and quit"):
                return False
            if self.server.stop():
                return None
            return None if self.ask("Scripture couldn't stop listening. It keeps listening "
                                    "in the background.\n\nClose the window anyway?", "Close window") else False
        except Exception:  # a broken dialog must never trap the window open
            return None


def ask_native(message: str, yes: str) -> bool:
    """A native two-button alert. The `closing` event runs on the main thread, where
    pywebview's own create_confirmation_dialog would deadlock, so show it directly."""
    from AppKit import NSAlert, NSAlertFirstButtonReturn, NSApplication, NSWarningAlertStyle

    app = NSApplication.sharedApplication()
    app.activateIgnoringOtherApps_(True)
    head, _, detail = message.partition("\n\n")
    alert = NSAlert.alloc().init()
    alert.setMessageText_(head)
    if detail:
        alert.setInformativeText_(detail)
    alert.addButtonWithTitle_(yes)
    alert.addButtonWithTitle_("Cancel")
    alert.setAlertStyle_(NSWarningAlertStyle)
    if app.applicationIconImage() is not None:
        alert.setIcon_(app.applicationIconImage())
    return alert.runModal() == NSAlertFirstButtonReturn


def brand_app() -> None:
    """Dock and menu bar say "Scripture" with its icon, not "Python". Best effort."""
    try:
        from AppKit import NSApplication, NSImage
        from Foundation import NSBundle

        info = NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = TITLE
            info["CFBundleDisplayName"] = TITLE
        if ICON.is_file():
            image = NSImage.alloc().initByReferencingFile_(str(ICON))
            NSApplication.sharedApplication().setApplicationIconImage_(image)
    except Exception:
        pass


def open_in_browser(url: str, run=subprocess.run) -> bool:
    """The old way: its own window in Chrome/Edge/Brave, else the default browser."""
    try:
        for name in BROWSERS:
            if run(["open", "-Ra", name], capture_output=True).returncode == 0:
                run(["open", "-na", name, "--args", f"--app={url}", "--new-window"])
                return True
        return run(["open", url]).returncode == 0
    except OSError:
        return False


def run_native(url: str) -> bool:
    """Show the window and wait until it closes. False if it could not be shown."""
    try:
        import webview  # lazy: optional dependency

        brand_app()
        # off by default in pywebview: without it Menu > Download, the transcripts and the
        # document would do nothing in this window
        webview.settings["ALLOW_DOWNLOADS"] = True
        win = webview.create_window(TITLE, url, width=1280, height=800, min_size=(900, 600),
                                    resizable=True)
        win.events.closing += CloseGuard(Server(api_base(url)), ask_native)
        webview.start(icon=str(ICON) if ICON.is_file() else None)
        return True
    except Exception as e:
        print(f"Scripture: no native window ({e}); using the browser.", file=sys.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    url = target_url(sys.argv[1:] if argv is None else argv)
    if run_native(url):
        return 0
    return 0 if open_in_browser(url) else 1


if __name__ == "__main__":
    sys.exit(main())
