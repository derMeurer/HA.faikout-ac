"""Switches: demand control on/off and manual override."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import FaikoutConfigEntry
from .const import CONF_BOOST_ENABLED, CONF_GUARD_ENABLED, CONF_TAPER_ENABLED
from .entity import FaikoutEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add switches."""
    device = entry.runtime_data
    async_add_entities(
        [
            DemandControlSwitch(device),
            DemandOverrideSwitch(device),
            *(
                SettingSwitch(device, key)
                for key in (CONF_BOOST_ENABLED, CONF_TAPER_ENABLED, CONF_GUARD_ENABLED)
            ),
        ]
    )


class DemandControlSwitch(FaikoutEntity, SwitchEntity, RestoreEntity):
    """Turns the weather-compensated demand control on or off."""

    def __init__(self, device) -> None:
        super().__init__(device, "demand_control")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            await self.device.async_set_demand_enabled(last.state == STATE_ON)

    @property
    def is_on(self) -> bool:
        return self.device.demand_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.device.async_set_demand_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.device.async_set_demand_enabled(False)


class DemandOverrideSwitch(FaikoutEntity, SwitchEntity, RestoreEntity):
    """Send the manual override value instead of the calculated demand."""

    def __init__(self, device) -> None:
        super().__init__(device, "demand_override")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            await self.device.async_set_override(active=last.state == STATE_ON)

    @property
    def is_on(self) -> bool:
        return self.device.override_active

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.device.async_set_override(active=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.device.async_set_override(active=False)


class SettingSwitch(FaikoutEntity, SwitchEntity):
    """On/off setting of the demand control (boost, taper, guard)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, device, key: str) -> None:
        super().__init__(device, key)
        self._key = key

    @property
    def is_on(self) -> bool:
        return bool(self.device.option(self._key))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.device.async_set_option(self._key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.device.async_set_option(self._key, False)
