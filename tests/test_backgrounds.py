"""Backgrounds for /display: manifest, own uploads, choosing, broadcast, access.
Fakes only: everything is written under tmp_path (conftest patches the paths)."""
import json

import pytest
from fastapi.testclient import TestClient

from app import backgrounds, server
from app.config import settings

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 64


@pytest.fixture(autouse=True)
def _hub(bible, quotes, tmp_path):
    from app.detector import Detector
    from app.service_log import ServiceLog
    server.hub.detector = Detector(bible, quotes)
    server.hub.log = ServiceLog(tmp_path / "logs")
    server.hub.live = None


@pytest.fixture
def client():
    with TestClient(server.app) as c:
        yield c


DEEP_RED = next(b for b in json.load(open(backgrounds.BUILTIN_DIR / "manifest.json"))["backgrounds"]
                if b["id"] == "deep-red")


def _upload(c, body, name="Sunrise Lake.jpg", **kw):
    return c.post("/api/backgrounds", content=body, headers={"X-Filename": name.replace(" ", "%20")}, **kw)


# ---------------------------------------------------------------- manifest
def test_shipped_manifest_defaults_to_evening_clouds_and_has_no_plain_black():
    items = backgrounds.builtin()
    assert items[0]["id"] == "evening-clouds" and items[0]["url"]  # the owner's pick is the default
    assert backgrounds.chosen()["id"] == "evening-clouds"
    assert all(b["id"] != "plain-black" for b in items)  # never a black screen
    red = next(b for b in items if b["id"] == "deep-red")
    assert red["css"] and red["url"] is None  # a no-image entry still works


def test_manifest_skips_bad_entries_and_clamps_darken(tmp_path, monkeypatch):
    (tmp_path / "ok.jpg").write_bytes(JPG)
    (tmp_path / "manifest.json").write_text(json.dumps({"backgrounds": [
        {"id": "ok", "name": "Ok", "file": "ok.jpg", "darken": 5, "credit": "Me", "licence": "CC0"},
        {"id": "missing", "name": "Gone", "file": "nope.jpg"},
        {"id": "sneaky", "name": "Up", "file": "../ok.jpg"},
        {"id": "own-fake", "name": "Fake", "css": "#000"},
        {"id": "ok", "name": "Dup", "css": "#111"},
        {"id": "nothing", "name": "Neither"},
        "junk",
    ]}))
    monkeypatch.setattr(backgrounds, "BUILTIN_DIR", tmp_path)
    items = backgrounds.builtin()
    assert [b["id"] for b in items] == ["ok"]
    assert items[0]["darken"] == backgrounds.MAX_DARKEN
    assert items[0]["url"] == "/static/backgrounds/ok.jpg" and items[0]["licence"] == "CC0"


def test_broken_or_missing_manifest_still_gives_a_background(tmp_path, monkeypatch):
    monkeypatch.setattr(backgrounds, "BUILTIN_DIR", tmp_path)
    assert backgrounds.chosen() == backgrounds.FALLBACK
    (tmp_path / "manifest.json").write_text("{not json")
    assert backgrounds.chosen()["css"]


# ---------------------------------------------------------------- listing / choosing
def test_list_marks_the_default_chosen(client):
    r = client.get("/api/backgrounds").json()
    assert r["chosen"] == r["backgrounds"][0]["id"]
    assert [b["chosen"] for b in r["backgrounds"]].count(True) == 1
    assert not any(b["deletable"] for b in r["backgrounds"])


def test_choice_is_remembered_across_restarts(client):
    r = client.put("/api/backgrounds/chosen", json={"id": "deep-red"})
    assert r.status_code == 200 and r.json()["chosen"] == "deep-red"
    assert json.loads(settings.display_config_path.read_text())["background"] == "deep-red"
    assert backgrounds.chosen()["id"] == "deep-red"  # a new process reads the same file
    assert client.get("/api/backgrounds").json()["chosen"] == "deep-red"


def test_choosing_something_unknown_is_refused(client):
    r = client.put("/api/backgrounds/chosen", json={"id": "nope"})
    assert r.status_code == 404 and r.json()["ok"] is False
    assert not settings.display_config_path.exists()


def test_a_chosen_background_that_vanished_falls_back_to_the_default(client):
    settings.display_config_path.write_text(json.dumps({"background": "own-gone-12345678"}))
    assert backgrounds.chosen()["id"] == backgrounds.builtin()[0]["id"]


# ---------------------------------------------------------------- uploads
@pytest.mark.parametrize("body,ext", [(JPG, "jpg"), (PNG, "png"), (WEBP, "webp")])
def test_upload_checks_magic_bytes_and_names_the_file_safely(client, body, ext):
    r = _upload(client, body, name="../../My Sunrise!!.gif")  # the claimed name/type is ignored
    assert r.status_code == 201
    b = r.json()["background"]
    assert b["kind"] == "own" and b["id"].startswith("own-my-sunrise-")
    saved = list(settings.backgrounds_dir.iterdir())
    assert len(saved) == 1 and saved[0].suffix == "." + ext and saved[0].read_bytes() == body
    assert saved[0].parent == settings.backgrounds_dir
    assert b["url"] == "/backgrounds/own/" + saved[0].name
    assert b["name"] == "My sunrise" and b["darken"] == backgrounds.OWN_DEFAULT_DARKEN


def test_upload_rejects_non_images_even_with_an_image_name(client):
    for body in (b"<svg onload=alert(1)>", b"GIF89a....", b"", b"short"):
        r = _upload(client, body, name="evil.jpg")
        assert r.status_code == 415 and r.json()["ok"] is False
    assert list(settings.backgrounds_dir.iterdir()) == []  # no leftovers, no .part files


def test_upload_over_the_cap_is_refused_and_cleaned_up(client, monkeypatch):
    monkeypatch.setattr(settings, "background_max_bytes", 100)
    r = _upload(client, JPG + b"\x00" * 200)
    assert r.status_code == 413
    assert not settings.backgrounds_dir.exists() or list(settings.backgrounds_dir.iterdir()) == []


def test_upload_cap_also_holds_when_the_size_is_not_announced(client, monkeypatch):
    monkeypatch.setattr(settings, "background_max_bytes", 100)
    r = _upload(client, iter([JPG, b"\x00" * 200]))  # chunked: no Content-Length to check early
    assert r.status_code == 413
    assert list(settings.backgrounds_dir.iterdir()) == []  # the half-written file is gone


def test_same_picture_twice_is_stored_once(client):
    _upload(client, JPG)
    _upload(client, JPG)
    assert len(list(settings.backgrounds_dir.iterdir())) == 1


def test_uploads_are_listed_deletable_and_chosen_by_id(client):
    bid = _upload(client, PNG).json()["background"]["id"]
    listed = client.get("/api/backgrounds").json()["backgrounds"]
    mine = next(b for b in listed if b["id"] == bid)
    assert mine["deletable"] and not mine["chosen"]
    assert client.put("/api/backgrounds/chosen", json={"id": bid}).json()["chosen"] == bid


# ---------------------------------------------------------------- delete
def test_delete_own_upload(client):
    bid = _upload(client, JPG).json()["background"]["id"]
    r = client.delete(f"/api/backgrounds/{bid}")
    assert r.status_code == 200 and all(b["id"] != bid for b in r.json()["backgrounds"])
    assert list(settings.backgrounds_dir.iterdir()) == []
    assert client.delete(f"/api/backgrounds/{bid}").status_code == 404


def test_built_in_backgrounds_and_odd_ids_cannot_be_deleted(client):
    assert client.delete("/api/backgrounds/deep-red").status_code == 400
    assert backgrounds.get("deep-red")
    outside = settings.backgrounds_dir.parent / "secret.jpg"
    outside.write_bytes(JPG)
    settings.backgrounds_dir.mkdir(exist_ok=True)
    for bad in ("own-..%2Fsecret", "own-../secret", "..%2Fsecret", "own-.."):
        assert client.delete(f"/api/backgrounds/{bad}").status_code in (400, 404)
    assert outside.exists()


def test_deleting_the_chosen_one_falls_back_and_tells_the_screens(client):
    bid = _upload(client, JPG).json()["background"]["id"]
    client.put("/api/backgrounds/chosen", json={"id": bid})
    with client.websocket_connect("/ws/display") as d:
        assert d.receive_json()["id"] == bid
        client.delete(f"/api/backgrounds/{bid}")
        assert d.receive_json()["id"] == backgrounds.builtin()[0]["id"]


# ---------------------------------------------------------------- serving own images
def test_own_images_are_served_with_the_right_type(client):
    b = _upload(client, PNG).json()["background"]
    r = client.get(b["url"])
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"


def test_serving_refuses_traversal_and_foreign_files(client):
    _upload(client, JPG)
    (settings.backgrounds_dir / "notes.txt").write_text("x")
    secret = settings.backgrounds_dir.parent / "secret.jpg"
    secret.write_bytes(JPG)
    for bad in ("../secret.jpg", "..%2Fsecret.jpg", "%2e%2e%2fsecret.jpg", "notes.txt", "UPPER.jpg",
                "a.jpg.part", "missing-12345678.jpg"):
        assert client.get("/backgrounds/own/" + bad).status_code == 404, bad


# ---------------------------------------------------------------- display behaviour
def test_display_gets_the_background_first_before_any_verse(client):
    with client.websocket_connect("/ws/display") as d:
        m = d.receive_json()
    assert m["type"] == "background" and m["id"] == backgrounds.chosen()["id"]
    assert set(m) == {"type", "id", "name", "css", "url", "darken"}


def test_choosing_reaches_every_open_display_and_operator(client):
    with client.websocket_connect("/ws/display") as a, client.websocket_connect("/ws/display") as b, \
            client.websocket_connect("/ws/operator") as op:
        a.receive_json(), b.receive_json(), op.receive_json()
        client.put("/api/backgrounds/chosen", json={"id": "deep-red"})
        for d in (a, b):
            assert d.receive_json() == {"type": "background", "id": "deep-red", "name": DEEP_RED["name"],
                                        "css": DEEP_RED["css"], "url": None, "darken": DEEP_RED["darken"]}
        assert op.receive_json()["chosen"] == "deep-red"


def test_clear_removes_only_the_verse_never_the_background(client):
    server.hub.live = {"reference": "John 3:16", "text": "For God so loved", "key": 1,
                       "translation": "KJV", "at": 0}
    with client.websocket_connect("/ws/display") as d, client.websocket_connect("/ws/operator") as op:
        assert d.receive_json()["type"] == "background"
        assert d.receive_json()["type"] == "live"
        op.receive_json()
        op.send_json({"type": "clear"})
        assert d.receive_json() == {"type": "clear"}  # a verse-only message
    assert server.hub.live is None
    with client.websocket_connect("/ws/display") as late:  # opens after the clear: still painted
        assert late.receive_json()["type"] == "background"


def test_display_page_paints_the_background_separately_from_the_verse(client):
    html = client.get("/display").text
    assert 'id="bg"' in html and 'id="bg-shade"' in html and 'id="stage"' in html
    assert '"background"' in html  # handles the background message
    clear_fn = html.split("function clear()")[1].split("}")[0]
    assert "bg" not in clear_fn  # clear only touches the verse


# ---------------------------------------------------------------- access
@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setattr(server, "_local", lambda conn: False)
    with TestClient(server.app) as c:
        yield c


def test_other_devices_can_see_pictures_but_not_manage_them(client, monkeypatch):
    b = _upload(client, JPG).json()["background"]
    monkeypatch.setattr(server, "_local", lambda conn: False)
    assert client.get(b["url"]).status_code == 200  # /display on another Mac needs it
    assert client.get("/api/backgrounds").status_code == 403
    assert client.put("/api/backgrounds/chosen", json={"id": "deep-red"}).status_code == 403
    assert _upload(client, JPG).status_code == 403
    assert client.delete(f"/api/backgrounds/{b['id']}").status_code == 403
    with client.websocket_connect("/ws/display") as d:
        assert d.receive_json()["type"] == "background"


def test_other_websites_cannot_change_or_upload_backgrounds(client):
    evil = {"Origin": "https://evil.example"}
    assert client.put("/api/backgrounds/chosen", json={"id": "deep-red"}, headers=evil).status_code == 403
    assert client.post("/api/backgrounds", content=JPG, headers=evil).status_code == 403
    assert client.delete("/api/backgrounds/own-x", headers=evil).status_code == 403
