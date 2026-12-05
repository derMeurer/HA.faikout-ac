"""Select: multi-split group."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FaikoutConfigEntry
from .const import CONF_GROUP, GROUPS
from .entity import FaikoutEntity

NO_GROUP = "none"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add selects."""
    async_add_entities([GroupSelect(entry.runtime_data)])


class GroupSelect(FaikoutEntity, SelectEntity):
    """Indoor units on the same outdoor unit share a group."""

    _attr_entity_category = EntityCategory.CONFIG
    # Option keys must be lowercase for translations; stored value stays "A".."E"
    _attr_options = [NO_GROUP, *(g.lower() for g in GROUPS)]

    def __init__(self, device) -> None:
        super().__init__(device, CONF_GROUP)

    @property
    def current_option(self) -> str:
        return str(self.device.option(CONF_GROUP) or "").lower() or NO_GROUP

    async def async_select_option(self, option: str) -> None:
        await self.device.async_set_option(
            CONF_GROUP, "" if option == NO_GROUP else option.upper()
        )
