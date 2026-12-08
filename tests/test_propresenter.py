import asyncio
import json

import httpx

from app.propresenter import ProPresenter


def run(coro):
    return asyncio.run(coro)


def make(mode, calls):
    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path, req.content.decode()))
        return httpx.Response(200, json={"name": "ProPresenter"} if req.url.path == "/version" else None)

    pp = ProPresenter("pp.local", 1025, mode=mode)
    pp.client = httpx.AsyncClient(base_url=pp.base, transport=httpx.MockTransport(handler))
    return pp


def test_message_mode():
    calls = []
    pp = make("message", calls)
    run(pp.show("John 3:16", "For God so loved"))
    run(pp.clear())
    method, path, body = calls[0]
    assert (method, path) == ("POST", "/v1/message/Scripture/trigger")
    assert json.loads(body) == [{"name": "Text", "text": {"text": "For God so loved"}},
                                {"name": "Reference", "text": {"text": "John 3:16"}}]
    assert calls[1][:2] == ("GET", "/v1/message/Scripture/clear")


def test_stage_mode_and_status():
    calls = []
    pp = make("stage", calls)
    run(pp.show("John 3:16", "For God"))
    assert calls[0][:2] == ("PUT", "/v1/stage/message")
    assert run(pp.status())["connected"] is True


# ----------------------------------------------------------------- setup (fake ProPresenter)

THEMES = [{"id": {"uuid": "g1", "name": "Group", "index": 0},
           "themes": [{"id": {"uuid": "t-bible", "name": "Bible", "index": 0}, "slides": []}],
           "groups": [{"id": {"uuid": "g2", "name": "Sub", "index": 0},
                       "themes": [{"id": {"uuid": "t-sermon", "name": "Sermon", "index": 1},
                                   "slides": []}]}]}]


class FakePro:
    """Answers like ProPresenter 7.9+ on one port; records every request."""

    def __init__(self, port=50001, messages=None, look_messages=True):
        self.port, self.messages, self.look_messages = port, list(messages or []), look_messages
        self.calls = []

    def __call__(self, req: httpx.Request):
        path, method = req.url.path, req.method
        if req.url.port != self.port:
            raise httpx.ConnectError("refused", request=req)
        body = json.loads(req.content) if req.content else None
        self.calls.append((method, path, body))
        if path == "/version":
            return httpx.Response(200, json={"name": "ProPresenter", "api_version": "v1",
                                              "platform": "mac", "os_version": "15",
                                              "host_description": "ProPresenter 7.16"})
        if path == "/v1/themes":
            return httpx.Response(200, json=THEMES)
        if path == "/v1/look/current":
            return httpx.Response(200, json={"id": {"uuid": "l", "name": "Default", "index": 0},
                                             "screens": [{"messages": self.look_messages}]})
        if path == "/v1/messages" and method == "GET":
            return httpx.Response(200, json=self.messages)
        if path == "/v1/messages" and method == "POST":
            self.messages.append({**body, "id": {**body["id"], "uuid": "m-new"}})
            return httpx.Response(200, json=self.messages[-1])
        return httpx.Response(200, json=None)


def test_find_port_tries_common_ports():
    from app.propresenter import find_port

    fake = FakePro(port=50001)
    assert run(find_port("127.0.0.1", transport=httpx.MockTransport(fake))) == 50001
    assert run(find_port("127.0.0.1", ports=(1025,), transport=httpx.MockTransport(fake))) is None


def test_themes_are_flattened_from_groups():
    fake = FakePro(port=1025)
    pp = ProPresenter("127.0.0.1", 1025)
    pp.client = httpx.AsyncClient(base_url=pp.base, transport=httpx.MockTransport(fake))
    assert [t["name"] for t in run(pp.themes())] == ["Bible", "Sermon"]


def test_ensure_message_creates_then_updates():
    fake = FakePro(port=1025)
    pp = ProPresenter("127.0.0.1", 1025)
    pp.client = httpx.AsyncClient(base_url=pp.base, transport=httpx.MockTransport(fake))
    theme = {"uuid": "t-bible", "name": "Bible", "index": 0}
    assert run(pp.ensure_message(theme)) == "created"
    _, _, body = fake.calls[-1]
    assert body["id"]["name"] == "Scripture" and body["theme"] == theme
    assert body["message"] == "{Text}\n{Reference}"
    assert [t["name"] for t in body["tokens"]] == ["Text", "Reference"]
    # Second time it re-themes the existing message instead of making a duplicate.
    assert run(pp.ensure_message({"uuid": "t-sermon", "name": "Sermon", "index": 1})) == "updated"
    method, path, body = fake.calls[-1]
    assert (method, path) == ("PUT", "/v1/message/m-new") and body["theme"]["name"] == "Sermon"
    assert len(fake.messages) == 1


def test_messages_layer_check():
    for visible in (True, False):
        fake = FakePro(port=1025, look_messages=visible)
        pp = ProPresenter("127.0.0.1", 1025)
        pp.client = httpx.AsyncClient(base_url=pp.base, transport=httpx.MockTransport(fake))
        assert run(pp.messages_visible()) is visible
