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
