"""Is sound reaching the app? Input picker, silence warning, plain errors, 'Test sound'.
Fakes only (tests/fake_sd.py): no hardware, nothing written outside tmp_path."""
import asyncio
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import audio, server, sound
from app.audio import AudioWindows, InputLost
from app.config import settings
from app.detector import Detector
from app.service_log import ServiceLog

from .fake_sd import FakePortAudioError
from .test_testrun import LiveFake


def until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


# ------------------------------------------------------------ remembered input

def test_the_chosen_input_is_remembered_by_name(tmp_path):
    path = tmp_path / "sub" / "audio.json"
    assert sound.load_pref(path) is None
    sound.save_pref(path, "Behringer UMC202HD")
    assert sound.load_pref(path) == "Behringer UMC202HD"
    sound.save_pref(path, None)  # "use the default" forgets it
    assert sound.load_pref(path) is None and not path.exists()


def test_a_damaged_audio_file_means_the_default(tmp_path):
    path = tmp_path / "audio.json"
    for junk in ("{not json", "[]", '{"device": 5}', '{"device": "  "}'):
        path.write_text(junk)
        assert sound.load_pref(path) is None


def test_saved_input_is_picked_by_name_not_by_index(fake_sd):
    assert sound.pick_input("Behringer UMC202HD").index == 1
    fake_sd.devices.insert(0, {"name": "BlackHole 2ch", "max_input_channels": 2,
                               "default_samplerate": 48000.0})  # indexes shifted after a reboot
    c = sound.pick_input("Behringer UMC202HD")
    assert (c.index, c.name, c.missing) == (2, "Behringer UMC202HD", None)


def test_a_missing_input_falls_back_to_the_default_and_says_so(fake_sd):
    c = sound.pick_input("Behringer UMC202HD")
    fake_sd.devices.pop(1)  # unplugged
    c = sound.pick_input("Behringer UMC202HD")
    assert c.index is None and c.name == "MacBook Pro Microphone"
    assert c.missing == "Behringer UMC202HD"
    assert "Behringer UMC202HD" in c.notice and "isn't plugged in" in c.notice
    assert "MacBook Pro Microphone" in c.notice


def test_configured_device_is_used_when_nothing_was_chosen(fake_sd):
    c = sound.pick_input(None, "umc202")  # SCRIPTURE_AUDIO_DEVICE: part of the name
    assert (c.index, c.missing) == (1, None)
    assert sound.pick_input(None, None).index is None


def test_no_device_list_at_all_claims_nothing(fake_sd):
    fake_sd.devices = []
    c = sound.pick_input("Behringer UMC202HD")
    assert c.missing is None and c.notice == ""


# ------------------------------------------------------------ plain-English errors

@pytest.mark.parametrize("exc, code, words", [
    (FakePortAudioError("Error opening InputStream: Unanticipated host error [PaErrorCode -9999]"),
     "permission", "System Settings > Privacy & Security > Microphone"),
    (PermissionError("microphone permission denied"), "permission", "Privacy & Security > Microphone"),
    (FakePortAudioError("Error opening InputStream: Invalid device [PaErrorCode -9996]"),
     "not_found", "Plug it in"),
    (ValueError("No input device matching 'x'. Available: []"), "not_found", "Plug it in"),
    (FakePortAudioError("Invalid number of channels [PaErrorCode -9998]"), "no_input", "no sound input"),
    (FakePortAudioError("Device unavailable [PaErrorCode -9985]"), "unavailable", "busy or was unplugged"),
    (InputLost("The audio input stopped"), "unplugged", "plugged in"),
    (RuntimeError("something odd"), "other", "something odd"),
])
def test_each_input_problem_gets_its_own_plain_line(exc, code, words):
    got, message = sound.describe_input_error(exc, "Desk feed")
    assert got == code and words in message
    assert "\n" not in message and "Traceback" not in message


# ------------------------------------------------------------ silence detection

def _audio(silence_rms=0.01):
    a = AudioWindows(None, silence_rms=silence_rms)
    a.started_at = 100.0
    return a


def test_silence_counts_from_when_listening_began():
    a = _audio()
    assert a.silent_for(now=100.0) == 0
    assert a.silent_for(now=119.9) == pytest.approx(19.9)
    assert a.silent_for(now=120.0) == pytest.approx(20.0)


def test_loud_blocks_reset_the_silence_clock(monkeypatch):
    a = _audio()
    monkeypatch.setattr(audio.time, "monotonic", lambda: 115.0)
    a._note_block(np.full(100, 0.2, dtype=np.float32))  # a word at 15 s
    assert a.heard_at == 115.0 and a.blocks == 1
    assert a.silent_for(now=130.0) == pytest.approx(15.0)  # a pause, not silence
    a._note_block(np.full(100, 0.001, dtype=np.float32))  # quiet blocks don't reset it
    assert a.heard_at == 115.0 and a.blocks == 2


def test_a_short_pause_never_warns(fake_sd):
    hub = server.Hub()
    hub.listening = True
    hub._audio = _audio()
    hub._audio._note_block(np.full(10, 0.3, dtype=np.float32))
    assert hub.sound_info()["state"] == "receiving"


# ------------------------------------------------------------ Hub.sound_info

def test_idle_names_the_input_and_warns_before_start_if_it_is_unplugged(fake_sd):
    hub = server.Hub()
    info = hub.sound_info()
    assert info["state"] == "idle" and info["device"] == "MacBook Pro Microphone"
    assert info["message"] == "" and info["missing"] is None
    sound.save_pref(settings.audio_config_path, "Behringer UMC202HD")
    assert hub.sound_info()["device"] == "Behringer UMC202HD"
    fake_sd.devices.pop(1)
    info = hub.sound_info()
    assert info["state"] == "idle" and info["missing"] == "Behringer UMC202HD"
    assert "isn't plugged in" in info["message"] and "MacBook Pro Microphone" in info["message"]
    assert hub.state()["sound"]["missing"] == "Behringer UMC202HD"


def test_state_message_shape(fake_sd):
    info = server.Hub().sound_info()
    assert set(info) == {"type", "state", "device", "rms", "message", "code", "missing"}
    assert info["type"] == "sound"


# ------------------------------------------------------------ a real pipeline run, faked input

@pytest.fixture
def rig(bible, quotes, tmp_path, monkeypatch, fake_sd):
    from app import transcribe as t

    monkeypatch.setattr(settings, "window_seconds", 0.5)
    monkeypatch.setattr(settings, "hop_seconds", 0.1)
    monkeypatch.setattr(settings, "background_transcribe", False)
    monkeypatch.setattr(settings, "post_transcribe", False)
    monkeypatch.setattr(t, "describe", lambda: "fake engine")
    hub = server.Hub()
    hub.detector = Detector(bible, quotes)
    hub.log = ServiceLog(tmp_path / "logs")
    hub.transcriber_factory = LiveFake
    hub.sent = []

    async def collect(msg):
        hub.sent.append(msg)

    hub.to_operators = collect
    hub.from_thread = lambda coro: asyncio.run(coro)
    yield hub
    hub.stop()
    if hub._worker:
        hub._worker.join(5)


def kinds(hub, kind):
    return [m for m in list(hub.sent) if m["type"] == "sound" and m["state"] == kind]


def test_sound_is_receiving_while_the_desk_delivers_audio(rig, fake_sd):
    fake_sd.level = 0.2
    rig.start()
    assert until(lambda: kinds(rig, "receiving"))
    m = kinds(rig, "receiving")[-1]
    assert m["device"] == "MacBook Pro Microphone" and m["rms"] == pytest.approx(0.2, abs=0.01)
    assert any(x["type"] == "level" and x["rms"] > 0 for x in rig.sent)  # level keeps flowing
    rig.stop()
    assert rig.sound_info()["state"] == "idle"


def test_no_sound_for_n_seconds_turns_to_silent_with_the_message(rig, fake_sd, monkeypatch):
    monkeypatch.setattr(settings, "silence_warn_seconds", 0.4)
    fake_sd.level = 0.0
    rig.start()
    assert until(lambda: kinds(rig, "silent"))
    assert kinds(rig, "silent")[-1]["message"] == "No sound for 0 seconds — check the desk cable, the input, or that Scripture is allowed the microphone (System Settings > Privacy & Security > Microphone)."
    assert not kinds(rig, "receiving")


def test_silent_message_uses_the_configured_seconds():
    assert sound.silent_message(20) == "No sound for 20 seconds — check the desk cable, the input, or that Scripture is allowed the microphone (System Settings > Privacy & Security > Microphone)."


def test_sound_comes_back_when_the_audio_returns(rig, fake_sd, monkeypatch):
    monkeypatch.setattr(settings, "silence_warn_seconds", 0.4)
    fake_sd.level = 0.0
    rig.start()
    assert until(lambda: kinds(rig, "silent"))
    fake_sd.level = 0.2
    assert until(lambda: kinds(rig, "receiving"))


def test_an_input_that_cannot_open_is_an_error_in_plain_english(rig, fake_sd):
    fake_sd.open_error = FakePortAudioError(
        "Error opening InputStream: Unanticipated host error [PaErrorCode -9999]")
    rig.start()
    assert until(lambda: not rig.listening)
    info = rig.sound_info()
    assert info["state"] == "error" and info["code"] == "permission"
    assert "System Settings > Privacy & Security > Microphone" in info["message"]
    assert rig.status["error"] == info["message"]  # no "PortAudioError: ..." for the volunteer
    assert any(m["type"] == "state" and m["sound"]["state"] == "error" for m in rig.sent)
    fake_sd.open_error = None  # the next Start begins clean
    rig.start()
    assert until(lambda: kinds(rig, "receiving"))
    assert rig.sound_error is None


def test_the_input_unplugged_mid_service_is_reported(rig, fake_sd):
    rig.start()
    assert until(lambda: kinds(rig, "receiving"))
    rig._audio._stream.active = False  # CoreAudio stopped the stream
    rig._audio._stream._stop.set()
    assert until(lambda: not rig.listening)
    assert rig.sound_info()["code"] == "unplugged"


def test_start_with_the_remembered_input_unplugged_uses_the_default_and_keeps_saying_so(rig, fake_sd):
    sound.save_pref(settings.audio_config_path, "Behringer UMC202HD")
    fake_sd.devices.pop(1)
    rig.start()
    assert until(lambda: kinds(rig, "receiving"))
    m = kinds(rig, "receiving")[-1]
    assert m["device"] == "MacBook Pro Microphone" and m["missing"] == "Behringer UMC202HD"
    assert "isn't plugged in" in m["message"]
    assert fake_sd.opened == [None]  # the Mac's default was opened


def test_the_remembered_input_is_the_one_opened(rig, fake_sd):
    sound.save_pref(settings.audio_config_path, "Behringer UMC202HD")
    rig.start()
    assert until(lambda: kinds(rig, "receiving"))
    assert fake_sd.opened == [1] and kinds(rig, "receiving")[-1]["device"] == "Behringer UMC202HD"


# ------------------------------------------------------------ Test sound

@pytest.fixture
def quick_test(monkeypatch):
    monkeypatch.setattr(settings, "sound_test_seconds", 0.5)


def finished(hub):
    return [m for m in list(hub.sent) if m["type"] == "sound_test" and m["done"]]


def test_test_sound_streams_levels_and_reports_it_heard_sound(rig, fake_sd, quick_test):
    fake_sd.level = 0.2
    assert rig.start_sound_test() is None
    assert until(lambda: finished(rig))
    done = finished(rig)[-1]
    assert done["heard"] is True and done["peak"] == pytest.approx(0.2, abs=0.01)
    assert done["message"] == "Sound is reaching Scripture." and done["device"] == "MacBook Pro Microphone"
    levels = [m for m in rig.sent if m["type"] == "sound_test" and not m["done"]]
    assert levels and all(m["rms"] > 0 for m in levels)


def test_test_sound_says_when_nothing_is_heard(rig, fake_sd, quick_test):
    fake_sd.level = 0.0
    rig.start_sound_test()
    assert until(lambda: finished(rig))
    assert finished(rig)[-1]["heard"] is False
    assert "No sound heard" in finished(rig)[-1]["message"]


def test_test_sound_reports_an_input_that_will_not_open(rig, fake_sd, quick_test):
    fake_sd.open_error = FakePortAudioError("Invalid device [PaErrorCode -9996]")
    rig.start_sound_test()
    assert until(lambda: finished(rig))
    done = finished(rig)[-1]
    assert done["error"] is True and done["code"] == "not_found" and "Plug it in" in done["message"]


def test_test_sound_starts_no_service(rig, fake_sd, quick_test, tmp_path):
    before = (rig.log.started_at, rig.recorder, rig.last_recording)
    rig.start_sound_test()
    assert until(lambda: finished(rig))
    assert (rig.log.started_at, rig.recorder, rig.last_recording) == before
    assert not rig.listening and rig.log.path(".wav") is None
    assert not (tmp_path / "logs").exists() or list((tmp_path / "logs").iterdir()) == []


def test_test_sound_never_runs_while_listening_or_during_a_test_run(rig, fake_sd, tmp_path):
    rig.listening = True
    assert "Press Stop first" in rig.start_sound_test()
    rig.test_file = tmp_path / "sermon.mp3"
    assert "test recording" in rig.start_sound_test()
    rig.listening = False
    rig.test_file = None
    assert fake_sd.opened == []


def test_test_sound_is_one_at_a_time_and_can_be_cancelled(rig, fake_sd, monkeypatch):
    monkeypatch.setattr(settings, "sound_test_seconds", 30)
    assert rig.start_sound_test() is None
    assert until(lambda: fake_sd.opened)
    assert "already running" in rig.start_sound_test()
    rig.stop_sound_test()
    assert not finished(rig) and rig.sound_test is None


def test_start_listening_ends_a_sound_test_first(rig, fake_sd, monkeypatch):
    monkeypatch.setattr(settings, "sound_test_seconds", 30)
    rig.start_sound_test()
    until(lambda: fake_sd.opened)
    test = rig.sound_test
    rig.start()
    assert not test.running
    assert until(lambda: kinds(rig, "receiving"))


# ------------------------------------------------------------ HTTP API + access

@pytest.fixture
def client(bible, quotes, tmp_path, monkeypatch):
    server.hub.detector = Detector(bible, quotes)
    server.hub.log = ServiceLog(tmp_path / "logs")
    server.hub.listening = False
    server.hub.sound_error = None
    monkeypatch.setattr(settings, "sound_test_seconds", 0.5)
    with TestClient(server.app) as c:
        yield c
    server.hub.stop_sound_test()


def test_devices_lists_inputs_and_marks_the_current_one(client, fake_sd):
    body = client.get("/api/devices").json()
    assert [d["name"] for d in body["devices"]] == ["MacBook Pro Microphone", "Behringer UMC202HD"]
    assert [d["index"] for d in body["devices"]] == [0, 1]
    assert body["devices"][1]["channels"] == 2
    assert [d["current"] for d in body["devices"]] == [True, False]  # nothing chosen: the default
    assert body["current"] == "MacBook Pro Microphone" and body["saved"] is None
    assert fake_sd.refreshed >= 1  # re-scanned so a freshly plugged-in cable shows up


def test_choosing_an_input_remembers_it(client, tmp_path):
    r = client.post("/api/audio/device", json={"name": "Behringer UMC202HD"})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.json()["current"] == "Behringer UMC202HD"
    assert (tmp_path / "audio.json").exists()
    assert sound.load_pref(settings.audio_config_path) == "Behringer UMC202HD"
    body = client.get("/api/devices").json()
    assert [d["current"] for d in body["devices"]] == [False, True] and body["saved"] == "Behringer UMC202HD"
    # ...and null goes back to the Mac's default
    assert client.post("/api/audio/device", json={"name": None}).json()["ok"] is True
    assert sound.load_pref(settings.audio_config_path) is None


def test_choosing_an_unplugged_input_is_refused(client, fake_sd):
    r = client.post("/api/audio/device", json={"name": "Not Plugged In"})
    assert r.status_code == 404 and r.json()["ok"] is False
    assert "isn't plugged in" in r.json()["error"]
    assert sound.load_pref(settings.audio_config_path) is None


def test_the_input_cannot_change_while_listening(client):
    server.hub.listening = True
    try:
        r = client.post("/api/audio/device", json={"name": "Behringer UMC202HD"})
    finally:
        server.hub.listening = False
    assert r.status_code == 409 and "Press Stop first" in r.json()["error"]
    assert sound.load_pref(settings.audio_config_path) is None


def test_choosing_an_input_updates_the_status_line_on_the_panel(client):
    with client.websocket_connect("/ws/operator") as op:
        assert op.receive_json()["sound"]["device"] == "MacBook Pro Microphone"
        client.post("/api/audio/device", json={"name": "Behringer UMC202HD"})
        msg = op.receive_json()
        assert msg["type"] == "sound" and msg["device"] == "Behringer UMC202HD"


def test_test_sound_over_http(client, fake_sd):
    fake_sd.level = 0.2
    with client.websocket_connect("/ws/operator") as op:
        op.receive_json()
        r = client.post("/api/audio/test")
        assert r.json() == {"ok": True, "seconds": 0.5}
        msgs = []
        while not (msgs and msgs[-1]["type"] == "sound_test" and msgs[-1]["done"]):
            msgs.append(op.receive_json())
    assert msgs[-1]["heard"] is True
    assert any(m["type"] == "sound_test" and not m["done"] and m["rms"] > 0 for m in msgs)


def test_test_sound_is_refused_while_listening(client):
    server.hub.listening = True
    try:
        r = client.post("/api/audio/test")
    finally:
        server.hub.listening = False
    assert r.status_code == 409 and "Press Stop first" in r.json()["error"]


def test_new_endpoints_obey_the_access_rules(client, monkeypatch):
    monkeypatch.setattr(server, "_local", lambda conn: False)  # another device on the Wi-Fi
    assert client.get("/api/devices").status_code == 403
    assert client.post("/api/audio/device", json={"name": None}).status_code == 403
    assert client.post("/api/audio/test").status_code == 403
    assert client.post("/api/audio/test/stop").status_code == 403


def test_another_website_cannot_use_the_new_endpoints(client):
    evil = {"Origin": "http://evil.example"}
    for path, body in (("/api/audio/device", {"name": "Behringer UMC202HD"}),
                       ("/api/audio/test", None), ("/api/audio/test/stop", None)):
        r = client.post(path, json=body, headers=evil)
        assert r.status_code == 403, path
    assert sound.load_pref(settings.audio_config_path) is None
