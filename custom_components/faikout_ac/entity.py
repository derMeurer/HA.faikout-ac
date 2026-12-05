"""Base entity for Faikout AC."""

from __future__ import annotations

from homeassistant.helpers.entity import Entity

from .controller import FaikoutDevice


class FaikoutEntity(Entity):
    """Entity bound to one FaikoutDevice; updates when the device notifies."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, device: FaikoutDevice, key: str) -> None:
        self.device = device
        self._attr_translation_key = key
        self._attr_unique_id = f"{device.device_id}_{key}"
        self._attr_device_info = device.device_info

    async def async_added_to_hass(self) -> None:
        """Follow device updates."""
        await super().async_added_to_hass()
        self.async_on_remove(self.device.add_listener(self.async_write_ha_state))
