"""Carlo Gavazzi EM24-E1 integration."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, CONF_INTERVAL, CONF_UNIT, CONF_ENABLE_CONTROLS
from .protocol import MeterClient, MeterError, Identity, Scalar

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SELECT, Platform.BUTTON]


@dataclass
class Runtime:
    client: MeterClient
    coordinator: DataUpdateCoordinator
    identity: Identity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = entry.data
    client = MeterClient(data[CONF_HOST], data[CONF_PORT], data[CONF_UNIT],
                         expected_serial=entry.unique_id,
                         allow_controls=data.get(CONF_ENABLE_CONTROLS, False))

    async def update() -> dict[str, Scalar]:
        try:
            _, values = await client.poll()
            return values
        except MeterError as err:
            raise UpdateFailed(str(err)) from err

    coordinator = DataUpdateCoordinator(
        hass, _LOGGER, config_entry=entry, name=f"{DOMAIN}_{entry.unique_id}",
        update_method=update, update_interval=timedelta(seconds=data[CONF_INTERVAL]),
        always_update=False,
    )
    try:
        await coordinator.async_config_entry_first_refresh()
        identity = client.identity
        if identity is None:
            raise UpdateFailed("Meter identification missing")
        entry.runtime_data = Runtime(client, coordinator, identity)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await client.close()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.client.close()
        return True
    return False
