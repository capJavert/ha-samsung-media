"""Local soundbar protocol. No Home Assistant imports or external dependencies."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from ipaddress import ip_address
import json

from .const import SOURCE_IDS

Post = Callable[[dict], Awaitable[dict]]
MAX_REPLY_BYTES = 65536
MAX_VOLUME_STEPS = 25
REQUEST_SECONDS = 4
OPERATION_SECONDS = 25
SOURCE_CONFIRM_ATTEMPTS = 5
SOURCE_CONFIRM_DELAY = 0.5


class SoundbarError(Exception):
    """Fixed, credential-free messages only."""


class ConnectionFailed(SoundbarError):
    """No usable local HTTP response."""


class Rejected(SoundbarError):
    """The API rejected a request; never retain its raw error message."""

    def __init__(self, code: int | None = None):
        super().__init__("The soundbar rejected the request.")
        self.code = code if type(code) is int else None


class NotConfirmed(SoundbarError):
    """A subsequent read did not confirm the requested value."""


@dataclass(frozen=True, slots=True)
class SoundbarState:
    power: bool
    volume: int
    muted: bool
    source: str | None


def normalize_host(value: str) -> str:
    """Allow a literal LAN address only: no URL, credentials, DNS or redirect."""
    try:
        address = ip_address(value.strip())
    except (ValueError, AttributeError):
        raise ValueError("Enter the soundbar's LAN IP address.") from None
    if (
        not address.is_private
        or address.is_loopback
        or address.is_unspecified
        or address.is_multicast
        or "%" in str(address)
    ):
        raise ValueError("Enter the soundbar's LAN IP address.")
    return str(address)


def make_post(session, host: str) -> Post:
    """Adapt HA's shared aiohttp session, bounded and without raw error logging."""
    host = normalize_host(host)
    authority = f"[{host}]" if ":" in host else host
    url = f"https://{authority}:1516/"

    async def post(payload: dict) -> dict:
        try:
            async with asyncio.timeout(REQUEST_SECONDS):
                # Only this device connection accepts Samsung's self-signed cert.
                async with session.post(
                    url,
                    json=payload,
                    headers={"Accept": "application/json"},
                    ssl=False,
                    allow_redirects=False,
                ) as response:
                    if response.status != 200:
                        raise ConnectionFailed("Local HTTP request failed.")
                    raw = bytearray()
                    async for chunk in response.content.iter_chunked(4096):
                        raw.extend(chunk)
                        if len(raw) > MAX_REPLY_BYTES:
                            raise ConnectionFailed("Local HTTP response was too large.")
                    data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise ConnectionFailed("Local HTTP response was invalid.")
                    return data
        except SoundbarError:
            raise
        except Exception:
            # aiohttp errors and decoder errors can include URLs or body content.
            # CancelledError remains uncaught so unloading can cancel requests.
            raise ConnectionFailed("Local HTTP request failed.") from None

    return post


class SoundbarClient:
    """One client, one in-memory token and one lock for reads and commands."""

    def __init__(self, post: Post):
        self._post = post
        self._token: str | None = None
        self._lock = asyncio.Lock()
        self._arc_id = "E_ARC"

    @asynccontextmanager
    async def _operation(self):
        async with self._lock:
            try:
                async with asyncio.timeout(OPERATION_SECONDS):
                    yield
            except TimeoutError:
                raise ConnectionFailed("Local operation timed out.") from None

    @staticmethod
    def _result(data: dict) -> dict:
        error = data.get("error")
        if error is not None or "result" not in data:
            code = error.get("code") if isinstance(error, dict) else data.get("code")
            raise Rejected(code)
        result = data["result"]
        if not isinstance(result, dict) or result.get("success") is False:
            raise Rejected()
        return result

    async def _authenticate(self):
        self._token = None
        data = await self._post({"jsonrpc": "2.0", "id": 1, "method": "createAccessToken"})
        token = self._result(data).get("AccessToken")
        if not isinstance(token, str) or not token or len(token) > 4096:
            raise Rejected()
        self._token = token

    async def _call(self, method: str, **params) -> dict:
        for attempt in range(2):
            if self._token is None:
                await self._authenticate()
            data = await self._post({
                "jsonrpc": "2.0", "id": 1, "method": method,
                "params": {**params, "AccessToken": self._token},
            })
            try:
                return self._result(data)
            except Rejected as error:
                # These firmware errors may mean a stale credential OR an
                # unsupported call. Try one renewal, never an unbounded loop.
                # A transport timeout is never retried, especially for key steps.
                if attempt or error.code not in {-32700, -32000, -32001}:
                    raise
                self._token = None
        raise Rejected()

    async def _volume(self) -> int:
        value = (await self._call("getVolume")).get("volume")
        if isinstance(value, str):
            if not (1 <= len(value) <= 3 and value.isascii() and value.isdigit()):
                raise Rejected()
            value = int(value)
        if type(value) is not int or not 0 <= value <= 100:
            raise Rejected()
        return value

    async def _state(self) -> SoundbarState:
        power = (await self._call("powerControl")).get("power")
        volume = await self._volume()
        mute = (await self._call("getMute")).get("mute")
        raw_source = (await self._call("inputSelectControl")).get("inputSource")
        if power not in ("powerOn", "powerOff") or type(mute) is not bool:
            raise Rejected()
        if raw_source in ("ARC", "E_ARC"):
            self._arc_id = raw_source
        labels = {wire: label for label, wire in SOURCE_IDS.items()}
        labels.update({"ARC": "TV ARC", "WIFI": "Wi-Fi",
                       "WIFI_SPOTIFY": "Wi-Fi", "WIFI_SPOIFY": "Wi-Fi"})
        source = labels.get(raw_source) if isinstance(raw_source, str) else None
        return SoundbarState(power == "powerOn", volume, mute, source)

    async def get_state(self) -> SoundbarState:
        async with self._operation():
            return await self._state()

    async def _set_volume(self, target: int) -> SoundbarState:
        current = await self._volume()
        if current != target:
            try:
                await self._call("volumeControl", volume=target)
            except Rejected as error:
                if error.code != -32601:
                    raise
            current = await self._volume()
            if abs(target - current) > MAX_VOLUME_STEPS:
                raise NotConfirmed("Volume fallback exceeds the 25-step limit.")
            for _ in range(MAX_VOLUME_STEPS):
                if current == target:
                    break
                key = "VOL_UP" if current < target else "VOL_DOWN"
                await self._call("remoteKeyControl", remoteKey=key)
                await asyncio.sleep(0.1)
                updated = await self._volume()
                if updated == current:
                    raise NotConfirmed("The soundbar did not change volume.")
                current = updated
        state = await self._state()
        if state.volume != target:
            raise NotConfirmed("The soundbar did not confirm the requested volume.")
        return state

    async def set_volume(self, target: int) -> SoundbarState:
        if type(target) is not int or not 0 <= target <= 100:
            raise ValueError("Volume must be an integer from 0 to 100.")
        async with self._operation():
            return await self._set_volume(target)

    async def step_volume(self, direction: int) -> SoundbarState:
        if type(direction) is not int or direction not in (-1, 1):
            raise ValueError("Volume step must be -1 or 1.")
        async with self._operation():
            target = min(100, max(0, await self._volume() + direction))
            return await self._set_volume(target)

    async def set_mute(self, mute: bool) -> SoundbarState:
        if type(mute) is not bool:
            raise ValueError("Mute must be a boolean.")
        async with self._operation():
            current = await self._state()
            if current.muted != mute:
                await self._call("muteControl", mute=mute)
                current = await self._state()
            if current.muted != mute:
                raise NotConfirmed("The soundbar did not confirm mute.")
            return current

    async def _select_source(self, source: str) -> SoundbarState:
        wire = self._arc_id if source == "TV ARC" else SOURCE_IDS[source]
        await self._call("inputSelectControl", inputSource=wire)
        for attempt in range(SOURCE_CONFIRM_ATTEMPTS):
            if attempt:
                await asyncio.sleep(SOURCE_CONFIRM_DELAY)
            state = await self._state()
            if state.source == source:
                return state
        raise NotConfirmed("The soundbar did not confirm the requested input.")

    async def select_source(self, source: str) -> SoundbarState:
        if source not in SOURCE_IDS:
            raise ValueError("Unsupported source.")
        async with self._operation():
            return await self._select_source(source)

    async def next_input(self) -> SoundbarState:
        async with self._operation():
            state = await self._state()
            if state.source is None:
                raise Rejected()
            sources = list(SOURCE_IDS)
            return await self._select_source(sources[(sources.index(state.source) + 1) % len(sources)])

    async def turn_off(self) -> SoundbarState:
        async with self._operation():
            state = await self._state()
            if state.power:
                await self._call("powerControl", power="powerOff")
                state = await self._state()
            if state.power:
                raise NotConfirmed("The soundbar did not confirm power off.")
            return state
