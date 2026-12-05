"""Binary sensor: overheating guard active."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FaikoutConfigEntry
from .entity import FaikoutEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add binary sensors."""
    async_add_entities([GuardActive(entry.runtime_data)])


class GuardActive(FaikoutEntity, BinarySensorEntity):
    """On while the guard heatback is applied."""

    def __init__(self, device) -> None:
        super().__init__(device, "demand_guard")

    @property
    def is_on(self) -> bool:
        return self.device.guard_active
