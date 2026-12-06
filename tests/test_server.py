import pytest
from fastapi.testclient import TestClient

from app import server
from app.detector import Detector


@pytest.fixture
def client(bible, quotes, monkeypatch):
    server.hub.detector = Detector(bible, quotes)
    server.hub.suggestions.clear()
    server.hub.live = None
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
