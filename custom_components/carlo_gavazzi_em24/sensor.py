"""One device with a sensor for each EM24-E1 measurement."""
from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .protocol import REGISTERS, DERIVED, Register


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback):
    async_add_entities(EM24Sensor(entry, spec) for spec in (*REGISTERS, *DERIVED))


class EM24Sensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, spec: Register):
        runtime = entry.runtime_data
        super().__init__(runtime.coordinator)
        identity = runtime.identity
        self.entity_description = SensorEntityDescription(
            key=spec.key, translation_key=spec.key,
            device_class=SensorDeviceClass(spec.device_class) if spec.device_class else None,
            native_unit_of_measurement=spec.unit,
            state_class=SensorStateClass(spec.state_class) if spec.state_class else None,
            suggested_display_precision=spec.digits if spec.unit is not None or spec.device_class == "power_factor" else None,
            entity_registry_enabled_default=spec.enabled,
        )
        self._attr_unique_id = f"{identity.serial}_{spec.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identity.serial)},
            name=entry.data[CONF_NAME],
            manufacturer="Carlo Gavazzi",
            model=identity.model,
            serial_number=identity.serial,
            sw_version=identity.firmware,
        )
        if spec.key == "phase_sequence":
            self._attr_options = ["normal", "reverse"]
        self._key = spec.key

    @property
    def available(self) -> bool:
        return super().available and self._key in (self.coordinator.data or {}) and self.native_value is not None

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self._key)
