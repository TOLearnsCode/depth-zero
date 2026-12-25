import json
import time

import pytest
from fastapi.testclient import TestClient

from app import server
from app.detector import Detector
from app.service_log import ServiceLog


@pytest.fixture
def client(bible, quotes, tmp_path):
    server.hub.detector = Detector(bible, quotes)
    server.hub.suggestions.clear()
    server.hub.live = None
    server.hub.log = ServiceLog(tmp_path / "logs")
    with TestClient(server.app) as c:
        yield c


def test_pages(client):
    assert "Send live" in client.get("/").text
    assert "/ws/display" in client.get("/display").text


def test_inject_and_send_live(client):
    with client.websocket_connect("/ws/operator") as op, client.websocket_connect("/ws/display") as disp:
        assert op.receive_json()["type"] == "state"
        assert disp.receive_json()["type"] == "background"  # a display is told its background first
        r = client.post("/api/inject", json={"text": "turn to Romans 8:28"})
        item = r.json()["new_suggestions"][0]
        assert item["reference"] == "Romans 8:28"
        op.send_json({"type": "send_live", "item": item})
        msg = disp.receive_json()
        assert msg["type"] == "live" and msg["reference"] == "Romans 8:28"
        assert "all things work together for good" in msg["text"]
        op.send_json({"type": "clear"})
        assert disp.receive_json()["type"] == "clear"


def test_lookup_and_nudge(client):
    with client.websocket_connect("/ws/operator") as op:
        op.receive_json()
        op.send_json({"type": "lookup", "query": "John 3:16"})
        item = op.receive_json()["item"]
        assert item["reference"] == "John 3:16"
        op.send_json({"type": "nudge", "item": item, "delta": 1})
        assert op.receive_json()["item"]["reference"] == "John 3:17"


def test_timestamps_logged_and_exported(client, tmp_path):
    server.hub.log.start(now=time.time() - 754)  # service began 12:34 ago
    item = client.post("/api/inject", json={"text": "turn to Romans 8:28"}).json()["new_suggestions"][0]
    assert item["time"] == "12:34"
    log = client.get("/api/log").json()["entries"]
    assert [(e["reference"], e["time"]) for e in log] == [("Romans 8:28", "12:34")]
    with client.websocket_connect("/ws/operator") as op:
        assert op.receive_json()["log"][0]["reference"] == "Romans 8:28"
        op.send_json({"type": "send_live", "item": item})
        msg = op.receive_json()
        assert msg["type"] == "log" and msg["entries"][0]["live_times"] == ["12:34"]
    assert client.get("/api/log.txt").text == "12:34 Romans 8:28\n"
    assert "Romans 8:28" in client.get("/api/log.csv").text
    assert list((tmp_path / "logs").glob("*.json"))


def test_live_transcript_exports(client):
    server.hub.log.start()
    client.post("/api/inject", json={"text": "Good morning. Turn to Romans 8:28 with me."})
    txt = client.get("/api/transcript.txt").text
    assert txt.startswith("Service transcript")
    assert "[00:00] Good morning. Turn to Romans 8:28 with me. [Romans 8:28]" in " ".join(txt.split())
    assert "Good morning" in client.get("/api/transcript.srt").text
    assert client.get("/api/transcript.vtt").text.startswith("WEBVTT")
    jsonl = next(server.hub.log.directory.glob("*.transcript.jsonl")).read_text()
    assert "Romans 8:28" in jsonl


def test_final_transcript_endpoints(client, tmp_path):
    assert client.get("/api/final/txt").status_code == 404
    f = tmp_path / "x.final.txt"
    f.write_text("[00:00] Hello")
    server.hub.post = {"state": "done", "files": {".txt": f}, "error": None, "service": "x"}
    assert client.get("/api/final/txt").text == "[00:00] Hello"
    assert client.get("/api/final/..%2Fsecret").status_code == 404
    assert client.get("/api/state").json()["post"]["state"] == "done"
    server.hub.post = {"state": "idle", "files": {}, "error": None, "service": None}


def test_every_display_gets_the_verse(client):
    """Several Macs can each open /display; Send live reaches all of them."""
    with client.websocket_connect("/ws/operator") as op, \
            client.websocket_connect("/ws/display") as d1, \
            client.websocket_connect("/ws/display") as d2:
        op.receive_json()
        assert d1.receive_json()["type"] == d2.receive_json()["type"] == "background"
        item = client.post("/api/inject", json={"text": "turn to John 3:16"}).json()["new_suggestions"][0]
        op.send_json({"type": "send_live", "item": item})
        assert d1.receive_json()["reference"] == d2.receive_json()["reference"] == "John 3:16"
        with client.websocket_connect("/ws/display") as late:  # a Mac that joins later
            assert late.receive_json()["type"] == "background"
            assert late.receive_json()["reference"] == "John 3:16"


def test_connect_propresenter_flow(client, monkeypatch):
    """Menu > Connect ProPresenter: find it, pick a theme, create the message, test verse."""
    import httpx

    from app.config import settings
    from tests.test_propresenter import FakePro

    fake = FakePro(port=50000, look_messages=False)
    monkeypatch.setattr(server, "pp_transport", httpx.MockTransport(fake))
    monkeypatch.setattr(server.hub, "propresenter", None)

    r = client.post("/api/propresenter/connect", json={"host": "127.0.0.1"}).json()
    assert r["connected"] and r["port"] == 50000
    assert [t["name"] for t in r["themes"]] == ["Bible", "Sermon"]
    assert server.hub.status["propresenter"]["connected"] is True

    r = client.post("/api/propresenter/setup", json={"uuid": "t-bible", "name": "Bible"}).json()
    assert r["ok"] and r["result"] == "created"
    assert any("Messages" in w for w in r["warnings"])  # the Look hides Messages

    r = client.post("/api/propresenter/test").json()
    assert r["ok"]
    trigger = [c for c in fake.calls if c[1].endswith("/trigger")][-1]
    assert trigger[1] == "/v1/message/Scripture/trigger"
    assert {"name": "Reference", "text": {"text": "John 3:16"}} in trigger[2]

    saved = json.loads(settings.propresenter_config_path.read_text())
    assert saved["port"] == 50000 and saved["theme"]["name"] == "Bible"
    assert client.get("/api/propresenter").json()["theme"]["name"] == "Bible"

    client.post("/api/propresenter/disconnect")
    assert not settings.propresenter_config_path.exists()
    assert server.hub.propresenter is None


def test_connect_propresenter_not_found(client, monkeypatch):
    import httpx

    from tests.test_propresenter import FakePro

    monkeypatch.setattr(server, "pp_transport", httpx.MockTransport(FakePro(port=9)))
    r = client.post("/api/propresenter/connect", json={"host": "127.0.0.1"}).json()
    assert r["connected"] is False and "Enable Network" in r["error"]


def test_quit_refuses_while_busy(client, monkeypatch):
    calls = []
    monkeypatch.setattr(server, "quit_server", lambda: calls.append("quit"))
    monkeypatch.setattr(server.hub, "listening", True)
    r = client.post("/api/quit").json()
    assert r["ok"] is False and "Stop" in r["error"]
    monkeypatch.setattr(server.hub, "listening", False)
    monkeypatch.setattr(server.hub, "post", {**server.hub.post, "state": "running"})
    assert "transcript" in client.post("/api/quit").json()["error"]
    monkeypatch.setattr(server.hub, "post", {**server.hub.post, "state": "done"})
    assert client.post("/api/quit").json()["ok"] is True
    time.sleep(0.5)
    assert calls == ["quit"]


def test_stop_endpoint_stops_listening(client, monkeypatch):
    """POST /api/stop is what the native window's close dialog calls."""
    monkeypatch.setattr(server.hub, "listening", True)
    stopped = []
    monkeypatch.setattr(server.hub, "stop",
                        lambda: (stopped.append(1), setattr(server.hub, "listening", False)))
    assert client.post("/api/stop").json() == {"ok": True}
    assert client.get("/api/state").json()["listening"] is False
    assert stopped


def test_stop_endpoint_refuses_other_websites(client, monkeypatch):
    called = []
    monkeypatch.setattr(server.hub, "stop", lambda: called.append(1))
    r = client.post("/api/stop", headers={"Origin": "http://evil.example.com"})
    assert r.status_code == 403 and not called
