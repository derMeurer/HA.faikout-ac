"""Number: manual override demand value."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FaikoutConfigEntry
from .entity import FaikoutEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add numbers."""
    async_add_entities([DemandOverrideValue(entry.runtime_data)])


class DemandOverrideValue(FaikoutEntity, RestoreNumber):
    """Demand sent while the manual override is on."""

    _attr_native_min_value = 30
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, device) -> None:
        super().__init__(device, "demand_override_value")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            await self.device.async_set_override(value=last.native_value)

    @property
    def native_value(self) -> float:
        return self.device.override_value

    async def async_set_native_value(self, value: float) -> None:
        await self.device.async_set_override(value=value)
