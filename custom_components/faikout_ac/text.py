"""Text: heating curve and boost stages."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FaikoutConfigEntry
from .const import CONF_BOOST_STAGES, CONF_CURVE
from .demand import format_pairs, parse_pairs
from .entity import FaikoutEntity, raise_invalid


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add text entities."""
    device = entry.runtime_data
    async_add_entities(PairsText(device, key) for key in (CONF_CURVE, CONF_BOOST_STAGES))


class PairsText(FaikoutEntity, TextEntity):
    """Value pairs such as '-5:80, 0:75, 5:65'."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_max = 255

    def __init__(self, device, key: str) -> None:
        super().__init__(device, key)
        self._key = key

    @property
    def native_value(self) -> str:
        return str(self.device.option(self._key))

    async def async_set_value(self, value: str) -> None:
        try:
            normalized = format_pairs(parse_pairs(value))
            await self.device.async_set_option(self._key, normalized)
        except ValueError as err:
            raise_invalid(err)
