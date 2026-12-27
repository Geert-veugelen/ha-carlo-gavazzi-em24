"""UI configuration and reconfiguration for the EM24-E1."""
from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT

from .const import DOMAIN, CONF_UNIT, CONF_INTERVAL, CONF_ENABLE_CONTROLS, DEFAULT_PORT, DEFAULT_UNIT, DEFAULT_INTERVAL
from .protocol import MeterClient, MeterError, UnsupportedMeter


def schema(defaults):
    return vol.Schema({
        vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, "EM24-E1")): str,
        vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
        vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Required(CONF_UNIT, default=defaults.get(CONF_UNIT, DEFAULT_UNIT)): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=247)),
        vol.Required(CONF_INTERVAL, default=defaults.get(CONF_INTERVAL, DEFAULT_INTERVAL)): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=300)),
        vol.Required(CONF_ENABLE_CONTROLS, default=defaults.get(CONF_ENABLE_CONTROLS, False)): bool,
    })


async def probe(data):
    client = MeterClient(data[CONF_HOST], data[CONF_PORT], data[CONF_UNIT])
    try:
        identity, _ = await client.poll()
        return identity
    finally:
        await client.close()


class EM24ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        return await self._form("user", user_input, {})

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        return await self._form("reconfigure", user_input, dict(entry.data), entry)

    async def _form(self, step, user_input, defaults, entry=None):
        errors = {}
        if user_input is not None:
            data = dict(user_input)
            data[CONF_HOST] = data[CONF_HOST].strip()
            data[CONF_NAME] = data[CONF_NAME].strip()
            defaults = data
            if (not data[CONF_HOST] or len(data[CONF_HOST]) > 253
                    or any(c.isspace() for c in data[CONF_HOST]) or "/" in data[CONF_HOST]):
                errors[CONF_HOST] = "invalid_host"
            elif not data[CONF_NAME] or len(data[CONF_NAME]) > 80:
                errors[CONF_NAME] = "invalid_name"
            else:
                try:
                    identity = await probe(data)
                except UnsupportedMeter:
                    errors["base"] = "unsupported_meter"
                except MeterError:
                    errors["base"] = "cannot_connect"
                else:
                    if entry is not None:
                        if identity.serial != entry.unique_id:
                            errors["base"] = "wrong_meter"
                        else:
                            return self.async_update_reload_and_abort(
                                entry, title=data[CONF_NAME], data_updates=data
                            )
                    else:
                        await self.async_set_unique_id(identity.serial)
                        self._abort_if_unique_id_configured()
                        return self.async_create_entry(title=data[CONF_NAME], data=data)
        return self.async_show_form(step_id=step, data_schema=schema(defaults), errors=errors)
