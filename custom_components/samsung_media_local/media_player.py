"""One local speaker entity; all displayed changes come from device reads."""

from __future__ import annotations

import math

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass, MediaPlayerEntity, MediaPlayerEntityFeature, MediaPlayerState,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, SOURCE_IDS

PARALLEL_UPDATES = 0
FEATURES = (
    MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.TURN_OFF
)


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([SamsungSoundbar(entry)])
    entity_platform.async_get_current_platform().async_register_entity_service(
        "next_input", {}, "async_next_input"
    )


class SamsungSoundbar(CoordinatorEntity, MediaPlayerEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_supported_features = FEATURES
    _attr_source_list = list(SOURCE_IDS)

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title, manufacturer="Samsung",
        )

    @property
    def state(self):
        return MediaPlayerState.ON if self.coordinator.data.power else MediaPlayerState.OFF

    @property
    def volume_level(self):
        return self.coordinator.data.volume / 100

    @property
    def is_volume_muted(self):
        return self.coordinator.data.muted

    @property
    def source(self):
        return self.coordinator.data.source

    async def async_set_volume_level(self, volume):
        if isinstance(volume, bool) or not isinstance(volume, (float, int)):
            raise ServiceValidationError("Volume must be between 0 and 1.")
        if not math.isfinite(volume) or not 0 <= volume <= 1:
            raise ServiceValidationError("Volume must be between 0 and 1.")
        await self.coordinator.command(self.coordinator.client.set_volume, round(volume * 100))

    async def async_volume_up(self):
        await self.coordinator.command(self.coordinator.client.step_volume, 1)

    async def async_volume_down(self):
        await self.coordinator.command(self.coordinator.client.step_volume, -1)

    async def async_mute_volume(self, mute):
        await self.coordinator.command(self.coordinator.client.set_mute, mute)

    async def async_select_source(self, source):
        if source not in SOURCE_IDS:
            raise ServiceValidationError("Unsupported source.")
        await self.coordinator.command(self.coordinator.client.select_source, source)

    async def async_next_input(self):
        await self.coordinator.command(self.coordinator.client.next_input)

    async def async_turn_off(self):
        await self.coordinator.command(self.coordinator.client.turn_off)
