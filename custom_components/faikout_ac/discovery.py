"""Faikout device discovery and MQTT topic building.

Ported from iobroker/lib/deviceDiscovery.ts and iobroker/lib/topicBuilder.ts.
The parse_* functions are pure and testable without Home Assistant.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_TOPICS = {
    "topiccommand": "command",
    "topicsetting": "setting",
    "topicstate": "state",
    "prefixapp": False,
    "prefixhost": False,
}


@dataclass(slots=True, frozen=True)
class TopicConfig:
    """MQTT topic settings of a Faikout device (RevK revk_topic logic)."""

    topiccommand: str = "command"
    topicsetting: str = "setting"
    topicstate: str = "state"
    prefixapp: bool = False
    prefixhost: bool = False


@dataclass(slots=True, frozen=True)
class DeviceInfo:
    """What discovery finds out about a device."""

    device_id: str
    app_name: str
    topics: TopicConfig


class Topics:
    """Builds the MQTT topics of one device."""

    def __init__(self, device_id: str, app_name: str, cfg: TopicConfig) -> None:
        self._id = device_id
        self._app = app_name
        self._cfg = cfg

    def _make(self, name: str | None, suffix: str | None) -> str:
        cfg = self._cfg
        parts: list[str] = []
        app = [self._app] if cfg.prefixapp and self._app else []
        if cfg.prefixhost:
            parts += app + [self._id] + ([name] if name else [])
        else:
            parts += ([name] if name else []) + app + [self._id]
        if suffix:
            parts.append(suffix)
        return "/".join(parts)

    @property
    def status(self) -> str:
        """Topic the device publishes its JSON status on."""
        return self._make(self._cfg.topicstate, "status")

    @property
    def state(self) -> str:
        """Retained state topic; its JSON carries the chip ID as "id"."""
        return self._make(self._cfg.topicstate, None)

    def command(self, field: str) -> str:
        """Command topic for a field, e.g. demand, mode, fan."""
        return self._make(self._cfg.topiccommand, field)

    def setting(self, field: str) -> str:
        """Setting topic for a field, e.g. heatback, autot."""
        return self._make(self._cfg.topicsetting, field)


def _input_value(html: str, element_id: str) -> str | None:
    match = re.search(rf'id="{element_id}"[^>]*value="([^"]*)"', html) or re.search(
        rf'value="([^"]*)"[^>]*id="{element_id}"', html
    )
    return match.group(1).strip() if match else None


def _checked(html: str, element_id: str) -> bool:
    return re.search(rf'id="{element_id}"[^>]*checked', html) is not None


def parse_device_id(html: str) -> tuple[str, str]:
    """Parse device ID and app name from /revk-settings?_page=0."""
    match = re.search(r"<h1>([^\s<]+)", html)
    if not match:
        raise ValueError("Device ID not found on settings page")
    app = re.search(r"Home</a>\s+([^\s<]+)<small>", html)
    return match.group(1), app.group(1) if app else ""


def parse_topic_config(html: str) -> TopicConfig:
    """Parse MQTT topic settings from /revk-settings?_page=-3."""

    def val(element_id: str) -> str:
        # An empty field is kept: RevK then leaves that topic part out.
        value = _input_value(html, element_id)
        return DEFAULT_TOPICS[element_id] if value is None else value

    return TopicConfig(
        topiccommand=val("topiccommand"),
        topicsetting=val("topicsetting"),
        topicstate=val("topicstate"),
        prefixapp=_checked(html, "prefixapp"),
        prefixhost=_checked(html, "prefixhost"),
    )
