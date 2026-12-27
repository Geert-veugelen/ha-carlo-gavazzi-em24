"""Explicit tariff selection (meter DMD counters reset on a change)."""
from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .entity import EM24Entity
from .protocol import MeterError, TARIFFS, TARIFF_APPLICATIONS


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EM24Tariff(entry)])


class EM24Tariff(EM24Entity, SelectEntity):
    _attr_translation_key = "tariff"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(TARIFFS)
    _attr_icon = "mdi:counter"

    def __init__(self, entry):
        super().__init__(entry, "tariff_control")

    @property
    def current_option(self):
        return (self.coordinator.data or {}).get("active_tariff")

    @property
    def available(self):
        data = self.coordinator.data or {}
        return (super().available and self.client.allow_controls
                and data.get("application_mode") in TARIFF_APPLICATIONS
                and self.current_option in TARIFFS)

    async def async_select_option(self, option):
        if not self.available or option not in TARIFFS:
            raise HomeAssistantError("Tariff control unavailable; enable controls and check application mode")
        try:
            await self.client.set_tariff(TARIFFS.index(option))
        except MeterError as err:
            await self.coordinator.async_request_refresh()
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()
