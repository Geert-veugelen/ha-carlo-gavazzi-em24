"""One device with a sensor for each EM24-E1 measurement."""
from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import EM24Entity
from .protocol import REGISTERS, DERIVED, Register, STATUS_OPTIONS, relevant_measurement


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback):
    async_add_entities([
        *(EM24Sensor(entry, spec) for spec in (*REGISTERS, *DERIVED)),
        *(EM24Status(entry, key, options) for key, options in STATUS_OPTIONS.items()),
        EM24DemandInterval(entry),
    ])


class EM24Sensor(EM24Entity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, spec: Register):
        super().__init__(entry, spec.key)
        self.entity_description = SensorEntityDescription(
            key=spec.key, translation_key=spec.key,
            device_class=SensorDeviceClass(spec.device_class) if spec.device_class else None,
            native_unit_of_measurement=spec.unit,
            state_class=SensorStateClass(spec.state_class) if spec.state_class else None,
            suggested_display_precision=spec.digits if spec.unit is not None or spec.device_class == "power_factor" else None,
            entity_registry_enabled_default=spec.enabled and relevant_measurement(spec.key, self.coordinator.data or {}),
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


class EM24Status(EM24Entity, SensorEntity):
    """Read-only meter configuration/status; never writes."""
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry, key, options):
        super().__init__(entry, key)
        self._attr_translation_key = key
        self._attr_options = list(options)
        self._key = key

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self._key)

    @property
    def available(self):
        return super().available and self.native_value is not None

    
class EM24DemandInterval(EM24Entity, SensorEntity):
    """Configured demand integration time, in minutes; read-only."""
    _attr_translation_key = "dmd_interval"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = "min"

    def __init__(self, entry):
        super().__init__(entry, "dmd_interval")

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("dmd_interval")

    @property
    def available(self):
        return super().available and self.native_value is not None
