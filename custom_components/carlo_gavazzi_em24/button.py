"""Reset only the partial active and reactive energy counters."""
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .entity import EM24Entity
from .protocol import MeterError, PARTIAL_APPLICATIONS


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EM24PartialReset(entry)])


class EM24PartialReset(EM24Entity, ButtonEntity):
    _attr_translation_key = "partial_reset"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:restart"

    def __init__(self, entry):
        super().__init__(entry, "partial_reset")

    @property
    def available(self):
        return (super().available and self.client.allow_controls
                and (self.coordinator.data or {}).get("application_mode") in PARTIAL_APPLICATIONS)

    async def async_press(self):
        if not self.available:
            raise HomeAssistantError("Partial reset unavailable; enable controls and check application mode")
        try:
            await self.client.reset_partial()
        except MeterError as err:
            await self.coordinator.async_request_refresh()
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()
