"""Backgrounds for the app's own full-screen page (/display).

Built-in ones are listed in app/static/backgrounds/manifest.json (see below); the church's
own uploads live in settings.backgrounds_dir. The chosen one is remembered in
settings.display_config_path. ProPresenter draws its own look: nothing here touches it.

manifest.json:
    {"backgrounds": [{"id": "deep-red", "name": "Deep red glow",
                      "css": "radial-gradient(...)",     # a CSS background (no image), OR
                      "file": "waves.jpg",                # an image next to the manifest
                      "darken": 0.15,                     # 0..0.9 black overlay so text stays readable
                      "credit": "...", "licence": "..."}]}   # credit/licence optional
The first entry is the default when nothing (valid) is chosen.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .config import ROOT, settings

BUILTIN_DIR = ROOT / "app" / "static" / "backgrounds"
BUILTIN_URL = "/static/backgrounds/"
OWN_URL = "/backgrounds/own/"
OWN_DEFAULT_DARKEN = 0.4
MAX_DARKEN = 0.9
IMAGE_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
OWN_FILE = re.compile(r"^[a-z0-9-]+\.(jpg|png|webp)$")
OWN_ID = re.compile(r"^own-[a-z0-9-]+$")
FALLBACK = {"id": "fallback", "name": "Dark red", "kind": "builtin", "css": "#1a0606",
            "url": None, "darken": 0.0, "credit": "", "licence": ""}


def sniff_type(head: bytes) -> str | None:
    """jpg/png/webp by the file's first bytes (the file name and Content-Type are not trusted)."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def own_filename(original: str, digest: str, ext: str) -> str:
    """A safe file name from the uploaded one: lowercase a-z 0-9 and hyphens, plus a short
    content hash so two different pictures never collide and the same one is stored once."""
    slug = re.sub(r"[^a-z0-9]+", "-", Path(original or "").stem.lower()).strip("-")[:40].strip("-")
    return f"{slug or 'background'}-{digest[:8]}.{ext}"


def _own_name(stem: str) -> str:
    """'sunrise-over-lake-1a2b3c4d' -> 'Sunrise over lake'."""
    base = re.sub(r"-[0-9a-f]{8}$", "", stem).replace("-", " ").strip()
    return (base[:1].upper() + base[1:]) or "My background"


def _unit(v, default: float) -> float:
    try:
        return min(MAX_DARKEN, max(0.0, float(v)))
    except (TypeError, ValueError):
        return default


def builtin() -> list[dict]:
    """The manifest's entries that make sense (a missing image or bad entry is skipped, not fatal)."""
    try:
        raw = json.loads((BUILTIN_DIR / "manifest.json").read_text())["backgrounds"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict):
            continue
        bid, name = str(e.get("id") or ""), str(e.get("name") or "")
        file, css = e.get("file"), e.get("css")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", bid) or bid.startswith("own-") or bid in seen or not name:
            continue
        if file:
            if Path(str(file)).name != file or not (BUILTIN_DIR / file).is_file():
                continue
        elif not isinstance(css, str) or not css.strip():
            continue
        seen.add(bid)
        out.append({"id": bid, "name": name, "kind": "builtin", "css": None if file else css,
                    "url": BUILTIN_URL + file if file else None, "darken": _unit(e.get("darken"), 0.0),
                    "credit": str(e.get("credit") or ""), "licence": str(e.get("licence") or "")})
    return out


def own() -> list[dict]:
    d = Path(settings.backgrounds_dir)
    if not d.is_dir():
        return []
    files = sorted(p for p in d.iterdir() if p.is_file() and OWN_FILE.match(p.name))
    return [{"id": "own-" + p.stem, "name": _own_name(p.stem), "kind": "own", "css": None,
             "url": OWN_URL + p.name, "darken": OWN_DEFAULT_DARKEN, "credit": "", "licence": ""}
            for p in files]


def all_backgrounds() -> list[dict]:
    return builtin() + own()


def get(bid: str) -> dict | None:
    return next((b for b in all_backgrounds() if b["id"] == bid), None)


def _read_config() -> dict:
    try:
        cfg = json.loads(Path(settings.display_config_path).read_text())
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def chosen() -> dict:
    """The chosen background; the first built-in one if none is chosen or it no longer exists."""
    items = all_backgrounds()
    want = _read_config().get("background")
    return next((b for b in items if b["id"] == want), items[0] if items else FALLBACK)


def choose(bid: str) -> dict | None:
    """Remember `bid` across restarts. None if there is no such background."""
    b = get(bid)
    if b is None:
        return None
    path = Path(settings.display_config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({**_read_config(), "background": bid}, indent=2))
    os.replace(tmp, path)
    return b


def delete_own(bid: str) -> bool:
    if not OWN_ID.match(bid):
        return False
    d = Path(settings.backgrounds_dir)
    hit = [p for p in d.glob(bid[4:] + ".*") if OWN_FILE.match(p.name)] if d.is_dir() else []
    for p in hit:
        p.unlink(missing_ok=True)
    return bool(hit)


def own_path(name: str) -> Path | None:
    """File behind /backgrounds/own/<name>, or None (anything but our own safe names)."""
    if not OWN_FILE.match(name):
        return None
    p = Path(settings.backgrounds_dir) / name
    return p if p.is_file() else None


def listing() -> dict:
    cur = chosen()["id"]
    return {"chosen": cur, "backgrounds": [{**b, "chosen": b["id"] == cur, "deletable": b["kind"] == "own"}
                                           for b in all_backgrounds()]}


def message(b: dict) -> dict:
    """What every /display page receives (WebSocket) to paint its background."""
    return {"type": "background", "id": b["id"], "name": b["name"], "css": b["css"],
            "url": b["url"], "darken": b["darken"]}

