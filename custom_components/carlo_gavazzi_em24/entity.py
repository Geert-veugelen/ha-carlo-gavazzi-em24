"""Common device identity and coordinator for all platforms."""
from homeassistant.const import CONF_NAME
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class EM24Entity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, entry, key):
        runtime = entry.runtime_data
        super().__init__(runtime.coordinator)
        identity = runtime.identity
        self.client = runtime.client
        self._attr_unique_id = f"{identity.serial}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identity.serial)},
            name=entry.data[CONF_NAME], manufacturer="Carlo Gavazzi",
            model=identity.model, serial_number=identity.serial,
            sw_version=identity.firmware,
        )
