"""Samsung Media Local: one coordinator per soundbar."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SoundbarClient, SoundbarError, SoundbarState, make_post
from .const import DOMAIN, POLL_SECONDS

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.MEDIA_PLAYER]
_LOGGER = logging.getLogger(__name__)


class SoundbarCoordinator(DataUpdateCoordinator[SoundbarState]):
    """Publish complete reads and command confirmations in their request order."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN,
            update_interval=timedelta(seconds=POLL_SECONDS), always_update=False,
        )
        self.client = SoundbarClient(make_post(async_get_clientsession(hass), entry.data[CONF_HOST]))
        self._operation_lock = asyncio.Lock()

    async def _async_update_data(self) -> SoundbarState:
        async with self._operation_lock:
            try:
                return await self.client.get_state()
            except SoundbarError:
                raise UpdateFailed("Local soundbar status unavailable.") from None

    async def command(self, operation, *args):
        async with self._operation_lock:
            try:
                state = await operation(*args)
            except (SoundbarError, ValueError):
                raise HomeAssistantError(
                    "Local soundbar command failed or was not confirmed."
                ) from None
            self.async_set_updated_data(state)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = SoundbarCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
    return True
