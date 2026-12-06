"""Image: demand curves drawn with the real control function."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import FaikoutConfigEntry
from .chart import ChartInput, render_svg
from .const import STATUS_AUTOR
from .controller import FaikoutDevice, _num
from .entity import FaikoutEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaikoutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the chart image."""
    async_add_entities([DemandChart(hass, entry.runtime_data)])


def chart_input(device: FaikoutDevice) -> ChartInput:
    """Current settings and operating point of a device."""
    return ChartInput(
        cfg=device.cfg,
        outdoor=device.outdoor,
        room=device.room,
        setpoint=device.device_setpoint(),
        hysteresis=_num(device.status.get(STATUS_AUTOR)),
        demand=device.result.demand if device.result else None,
        guard_active=device.guard_active,
        peer_min_demands=device.peer_min_demands(),
    )


class DemandChart(FaikoutEntity, ImageEntity):
    """Curves over outdoor temperature and room deviation, as SVG."""

    _attr_content_type = "image/svg+xml"

    def __init__(self, hass: HomeAssistant, device: FaikoutDevice) -> None:
        FaikoutEntity.__init__(self, device, "demand_chart")
        ImageEntity.__init__(self, hass)
        self._svg = b""
        self._render()

    def _render(self) -> bool:
        """Redraw; True if the picture changed."""
        svg = render_svg(chart_input(self.device)).encode()
        if svg == self._svg:
            return False
        self._svg = svg
        self._attr_image_last_updated = dt_util.utcnow()
        return True

    def _handle_device_update(self) -> None:
        if self._render():
            self.async_write_ha_state()

    async def async_image(self) -> bytes | None:
        """Return the SVG."""
        return self._svg
