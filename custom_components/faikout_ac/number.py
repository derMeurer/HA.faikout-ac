"""Number: manual override demand value."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
    RestoreNumber,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FaikoutConfigEntry
from .const import (
    CONF_DELAY_INCREASE,
    CONF_DELAY_REDUCE,
    CONF_HEATBACK_GUARD,
    CONF_HEATBACK_NORMAL,
    CONF_MAX_DEMAND,
    CONF_MIN_DEMAND,
    CONF_TAPER_MAX,
)
from .entity import FaikoutEntity, raise_invalid


@dataclass(frozen=True, kw_only=True)
class SettingNumberDescription(NumberEntityDescription):
    """A demand control setting shown as number."""

    mode: NumberMode = NumberMode.BOX


def _pct(key: str, low: float, high: float, step: float) -> SettingNumberDescription:
    return SettingNumberDescription(
        key=key,
        native_min_value=low,
        native_max_value=high,
        native_step=step,
        native_unit_of_measurement=PERCENTAGE,
    )


def _kelvin(key: str) -> SettingNumberDescription:
    return SettingNumberDescription(
        key=key,
        native_min_value=0,
        native_max_value=10,
        native_step=0.1,
        native_unit_of_measurement=UnitOfTemperature.KELVIN,
    )


def _seconds(key: str) -> SettingNumberDescription:
    return SettingNumberDescription(
        key=key,
        native_min_value=0,
        native_max_value=3600,
        native_step=10,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=NumberDeviceClass.DURATION,
    )


SETTINGS = (
    _pct(CONF_MIN_DEMAND, 30, 100, 5),
    _pct(CONF_MAX_DEMAND, 30, 100, 5),
    _pct(CONF_TAPER_MAX, 0, 70, 1),
    _kelvin(CONF_HEATBACK_NORMAL),
    _kelvin(CONF_HEATBACK_GUARD),
    _seconds(CONF_DELAY_INCREASE),
    _seconds(CONF_DELAY_REDUCE),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add numbers."""
    device = entry.runtime_data
    async_add_entities(
        [DemandOverrideValue(device), *(SettingNumber(device, d) for d in SETTINGS)]
    )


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


class SettingNumber(FaikoutEntity, NumberEntity):
    """Numeric setting of the demand control."""

    _attr_entity_category = EntityCategory.CONFIG
    entity_description: SettingNumberDescription

    def __init__(self, device, description: SettingNumberDescription) -> None:
        super().__init__(device, description.key)
        self.entity_description = description
        self._attr_mode = description.mode

    @property
    def native_value(self) -> float | None:
        value = self.device.option(self.entity_description.key)
        return None if value is None else float(value)

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.device.async_set_option(self.entity_description.key, value)
        except ValueError as err:
            raise_invalid(err)
