"""Exercise the HA glue with interface doubles, without installing Home Assistant."""

import importlib.util
from enum import IntFlag, StrEnum, auto
import sys
import types
import unittest
from unittest.mock import patch

from support import FakeSoundbar, PACKAGE, ROOT, api


class ActionError(Exception):
    pass


class Features(IntFlag):
    VOLUME_SET = auto()
    VOLUME_STEP = auto()
    VOLUME_MUTE = auto()
    SELECT_SOURCE = auto()
    TURN_OFF = auto()
    TURN_ON = auto()


class State(StrEnum):
    ON = "on"
    OFF = "off"


class Entity:
    def __init__(self, coordinator):
        self.coordinator = coordinator


class Flow:
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__()

    async def async_set_unique_id(self, value):
        self.unique_id = value

    def _abort_if_unique_id_configured(self):
        pass

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}


class Coordinator:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, logger, **kwargs):
        self.data = None

    def async_set_updated_data(self, data):
        self.data = data

    async def async_config_entry_first_refresh(self):
        self.data = await self._async_update_data()


def load_adapter(name):
    modules = {}

    def module(path, **attrs):
        obj = types.ModuleType(path)
        obj.__dict__.update(attrs)
        modules[path] = obj

    module("probatio", Schema=lambda value: value, Required=lambda value: value)
    module("homeassistant.config_entries", ConfigFlow=Flow, ConfigEntry=object)
    module("homeassistant.const", CONF_HOST="host", Platform=types.SimpleNamespace(MEDIA_PLAYER="media_player"))
    module("homeassistant.core", HomeAssistant=object)
    module("homeassistant.exceptions", HomeAssistantError=ActionError, ServiceValidationError=ActionError)
    module("homeassistant.helpers.config_validation", config_entry_only_config_schema=lambda domain: {})
    module("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: None)
    module("homeassistant.helpers.update_coordinator", CoordinatorEntity=Entity,
           DataUpdateCoordinator=Coordinator, UpdateFailed=ActionError)
    module("homeassistant.helpers.device_registry", DeviceInfo=dict)
    module("homeassistant.helpers.entity_platform")
    module("homeassistant.helpers", config_validation=modules["homeassistant.helpers.config_validation"],
           entity_platform=modules["homeassistant.helpers.entity_platform"])
    module("homeassistant.components.media_player", MediaPlayerDeviceClass=types.SimpleNamespace(SPEAKER="speaker"),
           MediaPlayerEntity=object, MediaPlayerEntityFeature=Features, MediaPlayerState=State)
    filename = "__init__.py" if name == "adapter_init" else f"{name}.py"
    spec = importlib.util.spec_from_file_location(
        f"{PACKAGE}.{name}", ROOT / "custom_components/samsung_media_local" / filename
    )
    spec.submodule_search_locations = None
    adapter = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(adapter)
    return adapter


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.device = FakeSoundbar()

    async def test_config_stores_only_host_not_local_token(self):
        flow_module = load_adapter("config_flow")
        flow = flow_module.SamsungMediaConfigFlow()
        flow.hass = object()
        with patch.object(flow_module, "make_post", return_value=self.device.post):
            result = await flow.async_step_user({"host": "10.0.0.10"})
        self.assertEqual(result["data"], {"host": "10.0.0.10"})
        self.assertTrue(all(set(p) <= {"AccessToken"} for _, p in self.device.calls))
        self.assertNotIn("synthetic-private", repr(result))

    async def test_config_rejects_url_without_contacting_device(self):
        module = load_adapter("config_flow")
        flow = module.SamsungMediaConfigFlow()
        result = await flow.async_step_user({"host": "https://10.0.0.10/"})
        self.assertEqual(result["errors"], {"host": "invalid_host"})

    async def test_config_failure_stays_form_and_hides_device_error(self):
        module = load_adapter("config_flow")
        flow = module.SamsungMediaConfigFlow()
        flow.hass = object()
        self.device.always_reject = "powerControl"
        with patch.object(module, "make_post", return_value=self.device.post):
            result = await flow.async_step_user({"host": "10.0.0.10"})
        self.assertEqual(result["errors"], {"base": "cannot_connect"})
        self.assertNotIn("synthetic-private", repr(result))

    def coordinator(self):
        module = load_adapter("adapter_init")
        entry = types.SimpleNamespace(data={"host": "10.0.0.10"}, entry_id="test-entry", title="Test speaker")
        with patch.object(module, "make_post", return_value=self.device.post):
            entry.runtime_data = module.SoundbarCoordinator(object(), entry)
        return module, entry

    async def test_entity_exposes_confirmed_values_and_no_turn_on(self):
        _, entry = self.coordinator()
        entry.runtime_data.data = await entry.runtime_data._async_update_data()
        module = load_adapter("media_player")
        entity = module.SamsungSoundbar(entry)
        self.assertEqual(entity.state, State.ON)
        self.assertEqual(entity.volume_level, 0.1)
        self.assertEqual(entity.source, "TV ARC")
        self.assertFalse(entity._attr_supported_features & Features.TURN_ON)
        self.assertEqual(entity._attr_unique_id, "test-entry")

    async def test_entity_controls_publish_device_readback(self):
        _, entry = self.coordinator()
        entry.runtime_data.data = await entry.runtime_data._async_update_data()
        entity = load_adapter("media_player").SamsungSoundbar(entry)
        await entity.async_set_volume_level(0.14)
        self.assertEqual(entity.volume_level, 0.14)
        await entity.async_volume_down()
        self.assertEqual(entity.volume_level, 0.13)
        await entity.async_mute_volume(True)
        self.assertTrue(entity.is_volume_muted)
        await entity.async_select_source("D.IN")
        await entity.async_next_input()
        self.assertEqual(entity.source, "TV ARC")
        await entity.async_turn_off()
        self.assertEqual(entity.state, State.OFF)

    async def test_failed_command_does_not_publish_success(self):
        _, entry = self.coordinator()
        entry.runtime_data.data = await entry.runtime_data._async_update_data()
        entity = load_adapter("media_player").SamsungSoundbar(entry)
        self.device.ignore_input = True
        before = entry.runtime_data.data
        with self.assertRaises(ActionError):
            await entity.async_select_source("D.IN")
        self.assertIs(entry.runtime_data.data, before)

    async def test_invalid_slider_values_send_no_requests(self):
        _, entry = self.coordinator()
        entity = load_adapter("media_player").SamsungSoundbar(entry)
        for value in (True, -0.1, 1.1, "0.1", float("nan"), float("inf")):
            with self.assertRaises(ActionError):
                await entity.async_set_volume_level(value)
        self.assertEqual(self.device.calls, [])

    async def test_poll_error_is_sanitized_for_coordinator(self):
        _, entry = self.coordinator()
        self.device.always_reject = "powerControl"
        with self.assertRaises(ActionError) as error:
            await entry.runtime_data._async_update_data()
        self.assertEqual(str(error.exception), "Local soundbar status unavailable.")
