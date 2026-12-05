"""Sensors: calculated demand and the temperatures it was based on."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import FaikoutConfigEntry
from .controller import FaikoutDevice
from .entity import FaikoutEntity


@dataclass(frozen=True, kw_only=True)
class FaikoutSensorDescription(SensorEntityDescription):
    """Sensor description with a value getter."""

    value: Callable[[FaikoutDevice], float | None]


SENSORS = (
    FaikoutSensorDescription(
        key="demand_calc",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: d.result.demand if d.result else None,
    ),
    FaikoutSensorDescription(
        key="demand_outdoor_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: d.outdoor,
    ),
    FaikoutSensorDescription(
        key="demand_room_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: d.room,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors."""
    device = entry.runtime_data
    async_add_entities(FaikoutSensor(device, desc) for desc in SENSORS)


class FaikoutSensor(FaikoutEntity, SensorEntity):
    """Sensor fed from the device's demand control state."""

    entity_description: FaikoutSensorDescription

    def __init__(self, device: FaikoutDevice, desc: FaikoutSensorDescription) -> None:
        super().__init__(device, desc.key)
        self.entity_description = desc

    @property
    def native_value(self) -> float | None:
        return self.entity_description.value(self.device)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        result = self.device.result
        if self.entity_description.key != "demand_calc" or result is None:
            return None
        return {
            "base": round(result.base, 1),
            "boost": result.boost,
            "boost_stage": result.boost_stage,
            "taper": round(result.taper, 1),
            "group_floor": result.group_floor,
        }
