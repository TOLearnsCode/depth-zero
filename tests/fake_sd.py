"""A stand-in for the sounddevice module: no hardware, blocks arrive from a thread."""
import threading
import time

import numpy as np


class FakePortAudioError(Exception):
    """Looks like sounddevice.PortAudioError: the text carries PortAudio's code."""


class FakeStream:
    def __init__(self, sd, device, channels, samplerate, dtype, blocksize, callback):
        if sd.open_error:
            raise sd.open_error
        self.sd, self.device, self.callback = sd, device, callback
        self.sr, self.blocksize = samplerate, blocksize
        self.active = False
        self.closed = False
        self._stop = threading.Event()
        sd.opened.append(device)

    def start(self):
        self.active = True
        threading.Thread(target=self._feed, daemon=True).start()

    def _feed(self):
        while not self._stop.is_set():
            n = max(1, int(self.blocksize))
            block = np.full((n, 1), self.sd.level, dtype=np.float32)
            self.callback(block, n, None, None)
            time.sleep(self.sd.block_delay)
        self.active = False

    def stop(self):
        self._stop.set()
        self.active = False

    def close(self):
        self.stop()
        self.closed = True

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.close()


class FakeSD:
    def __init__(self):
        self.devices = [
            {"name": "MacBook Pro Microphone", "max_input_channels": 1, "default_samplerate": 48000.0},
            {"name": "Behringer UMC202HD", "max_input_channels": 2, "default_samplerate": 48000.0},
            {"name": "MacBook Pro Speakers", "max_input_channels": 0, "default_samplerate": 48000.0},
        ]
        self.default_input = 0
        self.level = 0.1          # constant signal level the "desk" delivers
        self.block_delay = 0.01   # real seconds between blocks
        self.open_error = None    # set an exception to fail InputStream(...)
        self.opened = []
        self.refreshed = 0

    def query_devices(self, device=None, kind=None):
        if kind == "input":
            return self.devices[self.default_input]
        return list(self.devices)

    def InputStream(self, device=None, channels=1, samplerate=16000, dtype="float32",
                    blocksize=0, callback=None):
        return FakeStream(self, device, channels, samplerate, dtype, blocksize, callback)

    def _terminate(self):
        pass

    def _initialize(self):
        self.refreshed += 1
