"""Config and options flow for Faikout AC."""

from __future__ import annotations

import logging
import re
from dataclasses import asdict
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_APP_NAME,
    CONF_BOOST_ENABLED,
    CONF_BOOST_STAGES,
    CONF_CURVE,
    CONF_DELAY_INCREASE,
    CONF_DELAY_REDUCE,
    CONF_DEVICE_ID,
    CONF_GROUP,
    CONF_GUARD_ENABLED,
    CONF_HEATBACK_GUARD,
    CONF_HEATBACK_NORMAL,
    CONF_MAX_DEMAND,
    CONF_MIN_DEMAND,
    CONF_OUTDOOR_SENSOR,
    CONF_ROOM_SENSOR,
    CONF_TAPER_ENABLED,
    CONF_TAPER_MAX,
    CONF_TOPICS,
    DEFAULT_OPTIONS,
    DOMAIN,
    GROUPS,
)
from .demand import parse_pairs
from .discovery import DeviceInfo, TopicConfig, parse_device_id, parse_topic_config

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=15)


def normalize_host(value: str) -> str:
    """Accept what the browser shows: strip scheme, path and slashes."""
    host = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", value.strip())
    return host.split("/", 1)[0].strip()


async def async_discover(hass: HomeAssistant, host: str) -> DeviceInfo:
    """Read device ID and MQTT topic settings from the device web pages.

    Pages are fetched one after the other: the ESP32 web server copes
    badly with parallel requests.
    """
    session = async_get_clientsession(hass)

    async def fetch(page: int) -> str:
        url = f"http://{host}/revk-settings?_page={page}"
        async with session.get(url, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            return await resp.text()

    settings = await fetch(0)
    device_id, app_name = parse_device_id(settings)
    try:
        topics = parse_topic_config(await fetch(-3))
    except (aiohttp.ClientError, TimeoutError) as err:
        # Same fallback as the ioBroker adapter: default topic layout.
        _LOGGER.warning(
            "Faikout %s: MQTT topic settings not readable (%r), using defaults",
            host,
            err,
        )
        topics = TopicConfig()
    return DeviceInfo(device_id, app_name, topics)


async def _async_try_discover(
    hass: HomeAssistant, host: str, errors: dict[str, str]
) -> DeviceInfo | None:
    """Run discovery; on failure fill errors and log the real cause."""
    try:
        return await async_discover(hass, host)
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.warning("Faikout %s not reachable: %r", host, err)
        errors["base"] = "cannot_connect"
    except ValueError as err:
        _LOGGER.warning("Faikout %s: unexpected settings page: %s", host, err)
        errors["base"] = "not_faikout"
    return None


def _entry_data(host: str, name: str, info: DeviceInfo) -> dict[str, Any]:
    return {
        CONF_HOST: host,
        CONF_NAME: name,
        CONF_DEVICE_ID: info.device_id,
        CONF_APP_NAME: info.app_name,
        CONF_TOPICS: asdict(info.topics),
    }


class FaikoutConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a Faikout device by IP address."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for host and name, then run discovery."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = normalize_host(user_input[CONF_HOST])
            info = await _async_try_discover(self.hass, host, errors)
            if info is not None:
                await self.async_set_unique_id(info.device_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                name = user_input.get(CONF_NAME, "").strip() or info.device_id
                return self.async_create_entry(
                    title=name, data=_entry_data(host, name, info)
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Optional(CONF_NAME, default=""): str,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the IP address and re-read the topic settings."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = normalize_host(user_input[CONF_HOST])
            info = await _async_try_discover(self.hass, host, errors)
            if info is not None:
                await self.async_set_unique_id(info.device_id)
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(
                    entry, data=_entry_data(host, entry.data[CONF_NAME], info)
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return FaikoutOptionsFlow()


def _number(minimum: float, maximum: float, step: float, unit: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement=unit,
            mode=selector.NumberSelectorMode.BOX,
        )
    )


TEMP_SENSOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_GROUP): selector.SelectSelector(
            selector.SelectSelectorConfig(options=GROUPS, mode=selector.SelectSelectorMode.DROPDOWN)
        ),
        vol.Optional(CONF_OUTDOOR_SENSOR): TEMP_SENSOR,
        vol.Optional(CONF_ROOM_SENSOR): TEMP_SENSOR,
        vol.Required(CONF_CURVE): str,
        vol.Required(CONF_MIN_DEMAND): _number(30, 100, 1, "%"),
        vol.Required(CONF_MAX_DEMAND): _number(30, 100, 1, "%"),
        vol.Required(CONF_BOOST_ENABLED): bool,
        vol.Required(CONF_BOOST_STAGES): str,
        vol.Required(CONF_TAPER_ENABLED): bool,
        vol.Required(CONF_TAPER_MAX): _number(0, 70, 1, "%"),
        vol.Required(CONF_GUARD_ENABLED): bool,
        vol.Required(CONF_HEATBACK_NORMAL): _number(0, 10, 0.1, "K"),
        vol.Required(CONF_HEATBACK_GUARD): _number(0, 10, 0.1, "K"),
        vol.Required(CONF_DELAY_INCREASE): _number(0, 3600, 1, "s"),
        vol.Required(CONF_DELAY_REDUCE): _number(0, 3600, 1, "s"),
    }
)


class FaikoutOptionsFlow(OptionsFlow):
    """Demand control settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and validate the demand control settings."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                if len(parse_pairs(user_input[CONF_CURVE])) < 2:
                    errors[CONF_CURVE] = "curve_too_short"
            except ValueError:
                errors[CONF_CURVE] = "invalid_pairs"
            try:
                parse_pairs(user_input[CONF_BOOST_STAGES])
            except ValueError:
                errors[CONF_BOOST_STAGES] = "invalid_pairs"
            if user_input[CONF_MIN_DEMAND] > user_input[CONF_MAX_DEMAND]:
                errors[CONF_MIN_DEMAND] = "min_above_max"
            if not errors:
                return self.async_create_entry(data=user_input)

        current = {**DEFAULT_OPTIONS, **self.config_entry.options, **(user_input or {})}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, current),
            errors=errors,
        )
