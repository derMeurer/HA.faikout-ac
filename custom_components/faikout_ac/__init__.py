"""The Faikout AC integration."""

from __future__ import annotations

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .controller import FaikoutDevice

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]

type FaikoutConfigEntry = ConfigEntry[FaikoutDevice]


async def async_setup_entry(hass: HomeAssistant, entry: FaikoutConfigEntry) -> bool:
    """Set up a Faikout device from a config entry."""
    if not await mqtt.async_wait_for_mqtt_client(hass):
        raise ConfigEntryNotReady("MQTT integration is not available")

    device = FaikoutDevice(hass, entry)
    entry.runtime_data = device
    await device.async_link_firmware_device()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await device.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FaikoutConfigEntry) -> bool:
    """Unload a config entry."""
    await entry.runtime_data.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: FaikoutConfigEntry) -> None:
    # Settings changed from the dashboard are already applied live.
    if entry.runtime_data.consume_skip_reload():
        return
    await hass.config_entries.async_reload(entry.entry_id)
