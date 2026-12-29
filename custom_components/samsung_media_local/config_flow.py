"""Host-only setup. Validation authenticates and reads; no control writes."""

from __future__ import annotations

import probatio

from homeassistant.config_entries import ConfigFlow
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SoundbarClient, SoundbarError, make_post, normalize_host
from .const import DOMAIN


class SamsungMediaConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                host = normalize_host(user_input[CONF_HOST])
            except ValueError:
                errors[CONF_HOST] = "invalid_host"
            else:
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                client = SoundbarClient(make_post(async_get_clientsession(self.hass), host))
                try:
                    await client.get_state()
                except SoundbarError:
                    errors["base"] = "cannot_connect"
                else:
                    return self.async_create_entry(
                        title="Samsung soundbar", data={CONF_HOST: host}
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema({probatio.Required(CONF_HOST): str}),
            errors=errors,
        )
