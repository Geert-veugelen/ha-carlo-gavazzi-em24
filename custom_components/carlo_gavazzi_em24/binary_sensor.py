"""Connectivity status that remains visible when measurement polling fails."""
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .entity import EM24Entity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EM24Connectivity(entry)])


class EM24Connectivity(EM24Entity, BinarySensorEntity):
    _attr_translation_key = "connectivity"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry):
        super().__init__(entry, "connectivity")

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.last_update_success
