"""Import only the dependency-free protocol, without loading Home Assistant."""

import importlib
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "_samsung_media_protocol_tests"
if PACKAGE not in sys.modules:
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(ROOT / "custom_components/samsung_media_local")]
    sys.modules[PACKAGE] = package
api = importlib.import_module(f"{PACKAGE}.api")


class FakeSoundbar:
    """In-memory device with independently mutable state and wire failures."""

    def __init__(self):
        self.power = "powerOn"
        self.volume = 10
        self.mute = False
        self.source = "E_ARC"
        self.calls = []
        self.tokens = 0
        self.setter_mode = "normal"
        self.ignore_keys = False
        self.ignore_input = False
        self.input_read_lag = 0
        self._stale_input_reads = 0
        self._previous_source = self.source
        self.ignore_power = False
        self.ignore_mute = False
        self.reject_once = None
        self.always_reject = None
        self.overrides = {}
        self.active = 0
        self.max_active = 0

    async def post(self, payload):
        import asyncio

        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0)
            return self.respond(payload)
        finally:
            self.active -= 1

    def respond(self, payload):
        method = payload["method"]
        params = payload.get("params", {})
        self.calls.append((method, dict(params)))
        if method == "createAccessToken":
            self.tokens += 1
            return {"result": {"AccessToken": f"synthetic-private-token-{self.tokens}"}}
        if self.reject_once == method or self.always_reject == method:
            self.reject_once = None
            return {"code": -32700, "message": "synthetic-private-error-content"}
        if method in self.overrides:
            return self.overrides[method]
        if method == "getVolume":
            return {"result": {"volume": str(self.volume)}}
        if method == "getMute":
            return {"result": {"mute": self.mute}}
        if method == "powerControl":
            if "power" in params and not self.ignore_power:
                self.power = params["power"]
            return {"result": {"power": self.power}}
        if method == "inputSelectControl":
            if "inputSource" in params and not self.ignore_input:
                self._previous_source = self.source
                self.source = params["inputSource"]
                self._stale_input_reads = self.input_read_lag
            elif "inputSource" not in params and self._stale_input_reads:
                self._stale_input_reads -= 1
                return {"result": {"inputSource": self._previous_source}}
            return {"result": {"inputSource": self.source}}
        if method == "volumeControl":
            if self.setter_mode == "unsupported":
                return {"error": {"code": -32601, "message": "unsupported"}}
            if self.setter_mode == "normal":
                self.volume = params["volume"]
        elif method == "remoteKeyControl" and not self.ignore_keys:
            self.volume += 1 if params["remoteKey"] == "VOL_UP" else -1
        elif method == "muteControl" and not self.ignore_mute:
            self.mute = params["mute"]
        return {"result": {"success": True}}


class FakeContent:
    def __init__(self, chunks):
        self.chunks = chunks

    async def iter_chunked(self, size):
        for chunk in self.chunks:
            yield chunk


class FakeResponse:
    def __init__(self, chunks=(b'{"result":{}}',), status=200):
        self.status = status
        self.content = FakeContent(chunks)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response
