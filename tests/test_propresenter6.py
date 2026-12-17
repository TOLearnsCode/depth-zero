"""ProPresenter 6 Remote client against a fake ProPresenter 6 (a real WebSocket server on
127.0.0.1, on a free port, in its own thread)."""
import asyncio
import json
import os
import stat
import threading

import httpx
import pytest
import websockets

from app import server
from app.config import settings
from app.propresenter6 import (PP6AuthError, PP6NoMessage, PP6Unreachable, ProPresenter6,
                               map_tokens, pick_message, tokens_of)

MESSAGES = [
    {"messageTitle": "Welcome", "messageComponents": ["hello ", "${Name}"]},
    {"messageTitle": "Scripture", "messageComponents": ["${Verse}", "\n", "${Reference}"]},
]


class FakePP6:
    """Speaks the ProPresenter 6 remote protocol as the community docs describe it."""

    def __init__(self, password="secret", messages=None):
        self.password, self.messages = password, MESSAGES if messages is None else messages
        self.received, self.connections = [], 0
        self.silent = False            # never answer messageRequest
        self.auth_reply = None         # override the authenticate reply
        self._open = set()

    async def _handler(self, ws):
        self.connections += 1
        self._open.add(ws)
        try:
            async for raw in ws:
                msg = json.loads(raw)
                self.received.append(msg)
                if msg["action"] == "authenticate":
                    ok = msg.get("password") == self.password and msg.get("protocol") == "600"
                    reply = self.auth_reply or {"controller": int(ok), "authenticated": int(ok),
                                                "error": "" if ok else "Wrong password"}
                    await ws.send(json.dumps({**reply, "action": "authenticate"}))
                elif msg["action"] == "messageRequest" and not self.silent:
                    await ws.send(json.dumps({"action": "messageRequest", "messages": self.messages}))
        except websockets.ConnectionClosed:
            pass
        finally:
            self._open.discard(ws)

    def start(self):
        ready = threading.Event()

        def run():
            self.loop = asyncio.new_event_loop()

            async def main():
                self.stop_event = asyncio.Event()
                async with websockets.serve(self._handler, "127.0.0.1", 0) as srv:
                    self.port = srv.sockets[0].getsockname()[1]
                    ready.set()
                    await self.stop_event.wait()

            self.loop.run_until_complete(main())

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        assert ready.wait(5)
        return self

    def stop(self):
        self.loop.call_soon_threadsafe(self.stop_event.set)
        self.thread.join(5)

    def drop(self):
        """Close every client connection (the server stays up)."""
        async def close_all():
            for ws in list(self._open):
                await ws.close()
        asyncio.run_coroutine_threadsafe(close_all(), self.loop).result(5)

    def actions(self, name):
        return [m for m in self.received if m["action"] == name]


@pytest.fixture
def pp6():
    fake = FakePP6().start()
    yield fake
    fake.stop()


def client(fake, password="secret", **kw):
    return ProPresenter6("127.0.0.1", fake.port, password, timeout=kw.pop("timeout", 2.0), **kw)


def run(coro):
    return asyncio.run(coro)


# ----------------------------------------------------------------- pure helpers

def test_tokens_and_message_choice():
    assert tokens_of(["x ", "${Verse}", 5, "${ Reference }", "${Verse}"]) == ["Verse", "Reference"]
    assert tokens_of(None) == []
    assert pick_message(MESSAGES)["index"] == 1
    assert pick_message([{"messageTitle": "SCRIPTURE", "messageComponents": ["${X}"]}])["index"] == 0
    other = [{"messageTitle": "Hi", "messageComponents": ["${Name}"]},
             {"messageTitle": "Bible", "messageComponents": ["${text}"]}]
    assert pick_message(other)["index"] == 1  # fallback: first with a Verse/Text/Scripture token
    assert pick_message([{"messageTitle": "Hi", "messageComponents": ["${Name}"]}]) is None
    assert pick_message("garbage") is None


def test_token_mapping():
    assert map_tokens(["Verse", "Reference"], "John 3:16", "For God") == (
        ["Verse", "Reference"], ["For God", "John 3:16"])
    assert map_tokens(["REF", "Scripture"], "John 3:16", "For God") == (
        ["REF", "Scripture"], ["John 3:16", "For God"])
    assert map_tokens(["Message"], "John 3:16", "For God") == (["Message"], ["For God — John 3:16"])
    assert map_tokens(["Verse", "Other"], "R", "V") == (["Verse"], ["V"])
    with pytest.raises(PP6NoMessage):
        map_tokens(["Reference", "Other"], "R", "V")


# ----------------------------------------------------------------- the client

def test_auth_success_and_status(pp6):
    pp = client(pp6)
    st = run(pp.status())
    assert st["connected"] is True and "password" not in json.dumps(st)
    auth = pp6.actions("authenticate")[0]
    assert auth == {"action": "authenticate", "protocol": "600", "password": "secret"}


def test_auth_failure_is_human(pp6):
    pp = client(pp6, password="nope")
    st = run(pp.status())
    assert st["connected"] is False and st["found"] is True
    assert "password" in st["error"].lower() and "nope" not in st["error"]
    with pytest.raises(PP6AuthError):
        run(pp.show("John 3:16", "x"))


def test_protocol_out_of_date_and_view_only(pp6):
    pp6.auth_reply = {"authenticated": 0, "error": "Protocol out of date. Update application"}
    assert "out of date" in run(client(pp6).status())["error"]
    pp6.auth_reply = {"authenticated": 1, "controller": 0, "error": ""}
    assert "control password" in run(client(pp6).status())["error"]


def test_show_two_tokens(pp6):
    async def go():
        pp = client(pp6)
        await pp.show("John 3:16", "For God so loved the world")
        await pp.aclose()
    run(go())
    send = pp6.actions("messageSend")[0]
    assert send == {"action": "messageSend", "messageIndex": 1,
                    "messageKeys": ["Verse", "Reference"],
                    "messageValues": ["For God so loved the world", "John 3:16"]}


def test_show_one_token(pp6):
    pp6.messages = [{"messageTitle": "Scripture", "messageComponents": ["${Message}"]}]
    run(client(pp6).show("John 3:16", "For God"))
    send = pp6.actions("messageSend")[0]
    assert send["messageKeys"] == ["Message"] and send["messageValues"] == ["For God — John 3:16"]


def test_clear_sends_int_index(pp6):
    async def go():
        pp = client(pp6)
        await pp.show("John 3:16", "x")
        await pp.clear()
        # a fresh client (nothing shown yet) finds the message first
        await client(pp6).clear()
    run(go())
    hides = pp6.actions("messageHide")
    assert [h["messageIndex"] for h in hides] == [1, 1]
    assert all(type(h["messageIndex"]) is int for h in hides)
    assert pp6.actions("clearAll") == []


def test_one_connection_is_reused(pp6):
    async def go():
        pp = client(pp6)
        await pp.show("A 1:1", "a")
        await pp.show("B 2:2", "b")
        await pp.clear()
        await pp.aclose()
    run(go())
    assert pp6.connections == 1


def test_missing_message(pp6):
    pp6.messages = [{"messageTitle": "Welcome", "messageComponents": ["${Name}"]}]
    with pytest.raises(PP6NoMessage, match='"Scripture"'):
        run(client(pp6).show("John 3:16", "x"))
    with pytest.raises(PP6NoMessage):
        run(client(pp6).find_message())


def test_reconnects_once_after_server_drops(pp6):
    async def go():
        pp = client(pp6)
        await pp.show("A 1:1", "a")
        await asyncio.get_running_loop().run_in_executor(None, pp6.drop)
        await pp.show("B 2:2", "b")  # first send hits the dead socket, then reconnects
        await pp.aclose()
    run(go())
    assert pp6.connections == 2
    assert [m["messageValues"][1] for m in pp6.actions("messageSend")] == ["A 1:1", "B 2:2"]


def test_unreachable_is_human_and_bounded():
    pp = ProPresenter6("127.0.0.1", 1, "x", timeout=0.5)  # nothing listens on port 1
    st = run(pp.status())
    assert st["connected"] is False and st["found"] is False
    assert "Preferences > Network" in st["error"]
    with pytest.raises(PP6Unreachable):
        run(pp.show("A 1:1", "a"))


def test_silent_server_times_out(pp6):
    pp6.silent = True
    pp = client(pp6, timeout=0.3)

    async def go():
        loop = asyncio.get_running_loop()
        t = loop.time()
        with pytest.raises(PP6Unreachable):
            await pp.show("A 1:1", "a")
        return loop.time() - t
    assert run(go()) < 3  # two tries of 0.3 s, never forever


def test_no_auth_reply_times_out():
    async def mute(ws):
        await asyncio.sleep(5)

    async def go():
        async with websockets.serve(mute, "127.0.0.1", 0) as srv:
            pp = ProPresenter6("127.0.0.1", srv.sockets[0].getsockname()[1], "x", timeout=0.3)
            return await pp.status()
    st = run(go())
    assert st["connected"] is False and "reach" in st["error"]


# ----------------------------------------------------------------- app endpoints

@pytest.fixture
def api(bible, quotes, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.detector import Detector
    from app.service_log import ServiceLog

    server.hub.detector = Detector(bible, quotes)
    server.hub.log = ServiceLog(tmp_path / "logs")
    monkeypatch.setattr(server.hub, "propresenter", None)
    monkeypatch.setattr(server, "pp6_options", {"timeout": 1.0})
    # No ProPresenter 7 anywhere: every HTTP call is refused.
    def refuse(req):
        raise httpx.ConnectError("refused", request=req)
    monkeypatch.setattr(server, "pp_transport", httpx.MockTransport(refuse))
    with TestClient(server.app) as c:
        yield c


def test_detects_pp6_when_not_pp7_and_saves_0600(api, pp6):
    r = api.post("/api/propresenter/connect",
                 json={"host": "127.0.0.1", "port": pp6.port, "password": "secret"}).json()
    assert r["connected"] and r["version"] == 6 and r["themes"] == []
    assert r["message"]["tokens"] == ["Verse", "Reference"]
    path = settings.propresenter_config_path
    saved = json.loads(path.read_text())
    assert saved == {"version": 6, "host": "127.0.0.1", "port": pp6.port, "password": "secret"}
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert server.hub.propresenter.version == 6

    # test verse goes through the message; the password never leaves the app
    assert api.post("/api/propresenter/test").json()["ok"] is True
    assert pp6.actions("messageSend")[-1]["messageKeys"] == ["Verse", "Reference"]
    for url in ("/api/state", "/api/propresenter"):
        body = api.get(url).text
        assert "secret" not in body, url
    assert api.get("/api/propresenter").json()["password_set"] is True
    assert "secret" not in json.dumps(r)

    # setup (a PP7 thing) politely declines
    assert api.post("/api/propresenter/setup", json={"uuid": "x", "name": "y"}).json()["ok"] is False
    api.post("/api/propresenter/disconnect")
    assert not path.exists()


def test_pp7_still_wins_when_it_answers(api, monkeypatch, pp6):
    from tests.test_propresenter import FakePro

    monkeypatch.setattr(server, "pp_transport", httpx.MockTransport(FakePro(port=50000)))
    r = api.post("/api/propresenter/connect", json={"host": "127.0.0.1"}).json()
    assert r["connected"] and r["version"] == 7 and r["port"] == 50000
    saved = json.loads(settings.propresenter_config_path.read_text())
    assert saved["version"] == 7 and "password" not in saved
    assert stat.S_IMODE(os.stat(settings.propresenter_config_path).st_mode) == 0o600


def test_pp6_wrong_password_and_missing_message(api, pp6):
    r = api.post("/api/propresenter/connect",
                 json={"host": "127.0.0.1", "port": pp6.port, "password": "bad"}).json()
    assert r["connected"] is False and "password" in r["error"].lower()
    assert not settings.propresenter_config_path.exists()

    pp6.messages = []
    r = api.post("/api/propresenter/connect",
                 json={"host": "127.0.0.1", "port": pp6.port, "password": "secret"}).json()
    assert r["connected"] is False and '"Scripture"' in r["error"]
    assert not settings.propresenter_config_path.exists()


def test_pp6_unreachable(api):
    r = api.post("/api/propresenter/connect", json={"host": "127.0.0.1", "port": 1}).json()
    assert r["connected"] is False and "Enable Network" in r["error"]


def test_old_saved_file_without_version_is_pp7(api):
    settings.propresenter_config_path.write_text(json.dumps({"host": "10.0.0.5", "port": 50001}))
    assert server.load_pp_config()["version"] == 7
    assert api.get("/api/propresenter").json()["version"] == 7
    assert server._pp_client("h", 1, 7).version == 7
    assert server._pp_client("h", 1, 6, "p").version == 6
