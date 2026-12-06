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
    assert "[00:00] Good morning. Turn to Romans 8:28 with me. [Romans 8:28]" in txt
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
        item = client.post("/api/inject", json={"text": "turn to John 3:16"}).json()["new_suggestions"][0]
        op.send_json({"type": "send_live", "item": item})
        assert d1.receive_json()["reference"] == d2.receive_json()["reference"] == "John 3:16"
        with client.websocket_connect("/ws/display") as late:  # a Mac that joins later
            assert late.receive_json()["reference"] == "John 3:16"
