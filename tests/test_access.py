import pytest
from fastapi.testclient import TestClient

from app import server
from app.access import is_local
from app.detector import Detector
from app.service_log import ServiceLog


@pytest.fixture(autouse=True)
def _hub(bible, quotes, tmp_path):
    server.hub.detector = Detector(bible, quotes)
    server.hub.log = ServiceLog(tmp_path / "logs")


@pytest.fixture
def client():
    with TestClient(server.app) as c:
        yield c


# ---- the pure local check
def test_loopback_is_local():
    assert is_local("127.0.0.1", "192.168.1.5", "localhost:8000")
    assert is_local("::1", "::1", "[::1]:8000")
    assert is_local("::ffff:127.0.0.1", "192.168.1.5", "127.0.0.1:8000")


def test_same_ip_as_server_is_local():
    assert is_local("192.168.1.5", "192.168.1.5", "mac.local:8000")
    assert is_local("192.168.1.5", "192.168.1.5", "192.168.1.5:8000")


def test_other_lan_device_is_not_local():
    assert not is_local("192.168.1.9", "192.168.1.5", "mac.local:8000")
    assert not is_local(None, "192.168.1.5", "localhost")


def test_rebinding_host_header_is_rejected():
    assert not is_local("127.0.0.1", "192.168.1.5", "evil.example.com:8000")
    assert not is_local("127.0.0.1", "192.168.1.5", "localhost.evil.com")
    assert not is_local("127.0.0.1", "192.168.1.5", None)


# ---- remote devices
@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setattr(server, "_local", lambda conn: False)
    with TestClient(server.app) as c:
        yield c


def test_other_devices_can_only_watch(remote):
    r = remote.get("/")
    assert r.status_code == 403 and "only works on the Mac running it" in r.text
    for path in ("/api/state", "/api/download.zip", "/api/propresenter"):
        assert remote.get(path).status_code == 403
    for path in ("/api/quit", "/api/propresenter/connect", "/api/inject"):
        assert remote.post(path, json={}).status_code == 403
    assert remote.get("/display").status_code == 200
    assert remote.get("/static/operator.css").status_code == 200
    with remote.websocket_connect("/ws/display"):
        pass
    with pytest.raises(Exception):
        with remote.websocket_connect("/ws/operator"):
            pass


def test_this_mac_can_operate(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/state").status_code == 200
