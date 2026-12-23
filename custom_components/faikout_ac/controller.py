"""Per-device runtime: MQTT status and demand control."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)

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
    CONF_REVK_ID,
    CONF_ROOM_SENSOR,
    CONF_TAPER_ENABLED,
    CONF_TAPER_MAX,
    CONF_TOPICS,
    DEFAULT_OPTIONS,
    DOMAIN,
    FALLBACK_INTERVAL,
    HEATING_ACTIONS,
    MIN_RUN_INTERVAL,
    MODE_HEAT,
    RESEND_INTERVAL,
    REVK_ID_TIMEOUT,
    STATUS_AUTOR,
    STATUS_AUTOT,
    STATUS_DEMAND,
    STATUS_HOME,
    STATUS_MODE,
    STATUS_OUTDOOR,
    STATUS_POWER,
    STATUS_REQUEST_INTERVAL,
    STATUS_ROOM,
)
from .demand import (
    DemandConfig,
    DemandRateLimiter,
    DemandResult,
    calculate_demand,
    guard_transition,
    parse_pairs,
    to_demand_step,
)
from .discovery import TopicConfig, Topics

_LOGGER = logging.getLogger(__name__)


def build_demand_config(options: dict[str, Any]) -> DemandConfig:
    """Turn config entry options into a DemandConfig."""
    o = {**DEFAULT_OPTIONS, **options}
    return DemandConfig(
        curve=parse_pairs(str(o[CONF_CURVE])),
        min_demand=float(o[CONF_MIN_DEMAND]),
        max_demand=float(o[CONF_MAX_DEMAND]),
        boost_enabled=bool(o[CONF_BOOST_ENABLED]),
        boost_stages=parse_pairs(str(o[CONF_BOOST_STAGES])),
        taper_enabled=bool(o[CONF_TAPER_ENABLED]),
        taper_max=float(o[CONF_TAPER_MAX]),
        guard_enabled=bool(o[CONF_GUARD_ENABLED]),
        heatback_normal=float(o[CONF_HEATBACK_NORMAL]),
        heatback_guard=float(o[CONF_HEATBACK_GUARD]),
        delay_increase=float(o[CONF_DELAY_INCREASE]),
        delay_reduce=float(o[CONF_DELAY_REDUCE]),
    )


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


class FaikoutDevice:
    """One Faikout device: status from MQTT, demand control state."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        data = entry.data
        self.device_id: str = data[CONF_DEVICE_ID]
        self.name: str = data[CONF_NAME]
        self.host: str = data[CONF_HOST]
        self.topics = Topics(
            self.device_id, data[CONF_APP_NAME], TopicConfig(**data[CONF_TOPICS])
        )
        options = {**DEFAULT_OPTIONS, **entry.options}
        self.group: str = str(options.get(CONF_GROUP) or "")
        self.outdoor_sensor: str | None = options.get(CONF_OUTDOOR_SENSOR) or None
        self.room_sensor: str | None = options.get(CONF_ROOM_SENSOR) or None
        self.cfg = build_demand_config(entry.options)

        self.revk_id: str | None = data.get(CONF_REVK_ID)
        # Registry id of the firmware's own MQTT device, if there is one.
        self._firmware_device_id: str | None = None

        # Detailed status (state/<id>/status): only sent on mode changes or
        # with "livestatus", so after a restart it may stay empty for long.
        self.status: dict[str, Any] = {}
        # Home Assistant state (state/<id>): sent on every change, has power,
        # mode, outside, temp (env, else home), target and demand.
        self.ha_state: dict[str, Any] = {}
        self.available = False

        # Demand control state; switches and number restore their values.
        self.demand_enabled = False
        self.override_active = False
        self.override_value = 50.0
        self.guard_active = False
        self.result: DemandResult | None = None
        self.outdoor: float | None = None
        self.room: float | None = None

        self._skip_reload = False
        self._limiter = DemandRateLimiter()
        self._last_run = 0.0
        self._status_requested = 0.0
        self._was_heating = False
        self._running = False
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []

    @property
    def device_info(self) -> DeviceInfo:
        """Own device, shown as connected via the firmware's MQTT device.

        Home Assistant does not let two integrations share one device, so
        "connected via" is the closest link available.
        """
        info = DeviceInfo(
            identifiers={(DOMAIN, self.device_id)},
            name=self.name,
            manufacturer="RevK",
            model="Faikout",
            serial_number=self.device_id,
            configuration_url=f"http://{self.host}/",
        )
        if self._firmware_device_id:
            if "via_device_id" in DeviceInfo.__annotations__:
                info["via_device_id"] = self._firmware_device_id
            else:  # Home Assistant before via_device_id existed
                info["via_device"] = ("mqtt", self.revk_id or "")
        return info

    async def async_link_firmware_device(self) -> None:
        """Find the device the Faikout firmware created via MQTT discovery.

        The firmware registers its device with identifier ("mqtt", chip ID).
        The chip ID is read once from the retained state message and stored.
        """
        if not self.revk_id:
            self.revk_id = await self._async_read_revk_id()
            if self.revk_id:
                self.hass.config_entries.async_update_entry(
                    self.entry, data={**self.entry.data, CONF_REVK_ID: self.revk_id}
                )
        if not self.revk_id:
            _LOGGER.info("%s: chip ID unknown, not linking to the Faikout device", self.name)
            return
        firmware_device = dr.async_get(self.hass).async_get_device(
            identifiers={("mqtt", self.revk_id)}
        )
        if firmware_device is None:
            _LOGGER.info(
                "%s: no Faikout MQTT device %s found (HA discovery off?)",
                self.name,
                self.revk_id,
            )
            return
        self._firmware_device_id = firmware_device.id

    async def _async_read_revk_id(self) -> str | None:
        found: asyncio.Future[str] = self.hass.loop.create_future()

        @callback
        def on_state(msg: mqtt.ReceiveMessage) -> None:
            try:
                rid = json.loads(msg.payload).get("id")
            except (TypeError, ValueError, AttributeError):
                return
            if isinstance(rid, str) and rid and not found.done():
                found.set_result(rid)

        unsub = await mqtt.async_subscribe(self.hass, self.topics.state, on_state)
        try:
            async with asyncio.timeout(REVK_ID_TIMEOUT):
                return await found
        except TimeoutError:
            return None
        finally:
            unsub()

    # ------------------------------------------------------------------ setup

    async def async_start(self) -> None:
        """Subscribe to MQTT and sensors, start the fallback timer."""
        self._unsubs.append(
            await mqtt.async_subscribe(
                self.hass, self.topics.status, self._on_status, qos=1
            )
        )
        self._unsubs.append(
            await mqtt.async_subscribe(
                self.hass, self.topics.state, self._on_ha_state, qos=1
            )
        )
        sensors = [s for s in (self.outdoor_sensor, self.room_sensor) if s]
        if sensors:
            self._unsubs.append(
                async_track_state_change_event(self.hass, sensors, self._on_sensor)
            )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._on_timer, FALLBACK_INTERVAL)
        )

    async def async_stop(self) -> None:
        """Undo async_start."""
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Register an entity update callback; returns a remover."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    # ---------------------------------------------------------------- triggers

    @callback
    def _on_status(self, msg: mqtt.ReceiveMessage) -> None:
        try:
            payload = json.loads(msg.payload)
        except (TypeError, ValueError):
            _LOGGER.warning("%s: invalid status payload", self.name)
            return
        if not isinstance(payload, dict):
            return
        self.status = payload
        self.available = True
        self._notify()
        self._schedule_run()
        self._check_heating_change()

    @callback
    def _on_ha_state(self, msg: mqtt.ReceiveMessage) -> None:
        try:
            payload = json.loads(msg.payload)
        except (TypeError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        self.ha_state = payload
        self.available = True
        self._schedule_run()
        self._check_heating_change()

    @callback
    def _check_heating_change(self) -> None:
        """When this unit starts or stops heating, the group floor of its
        peers changes: let them recalculate now."""
        heating = self.device_heating()
        if heating == self._was_heating:
            return
        self._was_heating = heating
        for peer in self._group_peers():
            peer._schedule_run(force=True)

    @callback
    def _on_sensor(self, event: Event[EventStateChangedData]) -> None:
        self._schedule_run()

    @callback
    def _on_timer(self, _now: Any) -> None:
        self._schedule_run()

    @callback
    def _schedule_run(self, force: bool = False) -> None:
        if self._running:
            return
        if not force and time.monotonic() - self._last_run < MIN_RUN_INTERVAL:
            return
        self.hass.async_create_task(self.async_run(), eager_start=True)

    # ---------------------------------------------------- entity-driven changes

    # ------------------------------------------------------- live settings

    def option(self, key: str) -> Any:
        """Current value of a demand control setting."""
        return {**DEFAULT_OPTIONS, **self.entry.options}.get(key)

    async def async_set_option(self, key: str, value: Any) -> None:
        """Change one setting from an entity, without reloading the entry.

        Raises ValueError if the resulting settings are invalid.
        """
        options = {**DEFAULT_OPTIONS, **self.entry.options, key: value}
        cfg = build_demand_config(options)
        if len(cfg.curve) < 2:
            raise ValueError("curve_too_short")
        if cfg.min_demand > cfg.max_demand:
            raise ValueError("min_above_max")
        guard_was_enabled = self.cfg.guard_enabled
        self.cfg = cfg
        self.group = str(options.get(CONF_GROUP) or "")
        self._skip_reload = True
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        if guard_was_enabled and not cfg.guard_enabled and self.guard_active:
            self.guard_active = False
            await self._publish_setting("heatback", cfg.heatback_normal)
        self._notify()
        self._schedule_run(force=True)

    def consume_skip_reload(self) -> bool:
        """True once after a live settings change (no reload needed)."""
        skip, self._skip_reload = self._skip_reload, False
        return skip

    async def async_set_demand_enabled(self, enabled: bool) -> None:
        """Switch demand control on/off."""
        self.demand_enabled = enabled
        if not enabled and self.guard_active:
            # Do not leave the device with the guard heatback.
            self.guard_active = False
            await self._publish_setting("heatback", self.cfg.heatback_normal)
        self._notify()
        self._schedule_run(force=True)

    async def async_set_override(
        self, active: bool | None = None, value: float | None = None
    ) -> None:
        """Change manual override state and/or value."""
        if active is not None:
            if self.override_active and not active:
                # Back to the curve at once, not after the delay for changes.
                self._limiter.release()
            self.override_active = active
        if value is not None:
            self.override_value = value
        self._notify()
        self._schedule_run(force=True)

    # ------------------------------------------------------------ calculation

    def _read_sensor(self, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        return _num(state.state)

    def _first(self, *values: Any) -> float | None:
        for value in values:
            if (number := _num(value)) is not None:
                return number
        return None

    def device_outdoor(self) -> float | None:
        """Outdoor temperature reported by the device."""
        return self._first(self.ha_state.get("outside"), self.status.get(STATUS_OUTDOOR))

    def device_room(self) -> float | None:
        """Room temperature the unit regulates on: env if sent, else home."""
        return self._first(
            self.ha_state.get("temp"),
            self.status.get(STATUS_ROOM),
            self.status.get(STATUS_HOME),
        )

    def device_setpoint(self) -> float | None:
        """Faikout auto target (autot), else the target the unit reports."""
        return self._first(self.status.get(STATUS_AUTOT), self.ha_state.get("target"))

    def device_demand(self) -> int | None:
        """Demand the unit reports it is running with, if known."""
        value = self._first(self.ha_state.get("demand"), self.status.get(STATUS_DEMAND))
        return None if value is None else int(round(value))

    def device_heating(self, request_status: bool = False) -> bool:
        """Unit is on and heating.

        With request_status, ask the firmware for its detail status when it
        is needed but missing.
        """
        ha_mode = self.ha_state.get("mode")
        if ha_mode is not None:
            if ha_mode == "heat":
                return True
            if ha_mode == "heat_cool":  # Faikout auto control: ask the detail
                if (mode := self.status.get(STATUS_MODE)) is not None:
                    return mode == MODE_HEAT
                # The detail status only comes on mode changes, so after a
                # restart it may be missing: go by what the unit is doing
                # and ask the firmware for its status.
                if request_status:
                    self._request_status()
                return self.ha_state.get("action") in HEATING_ACTIONS
            return False
        return (
            self.status.get(STATUS_POWER) in (True, 1, "1", "true")
            and self.status.get(STATUS_MODE) == MODE_HEAT
        )

    def _group_peers(self) -> list[FaikoutDevice]:
        """Other devices in the same multi-split group."""
        if not self.group:
            return []
        peers: list[FaikoutDevice] = []
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            peer = getattr(entry, "runtime_data", None)
            if isinstance(peer, FaikoutDevice) and peer is not self and peer.group == self.group:
                peers.append(peer)
        return peers

    @property
    def sends_demand(self) -> bool:
        """Demand is controlled, automatically or with the manual value."""
        return self.demand_enabled or self.override_active

    def device_off(self) -> bool:
        """Unit is switched off (as far as known)."""
        ha_mode = self.ha_state.get("mode")
        if ha_mode is not None:
            return ha_mode == "off"
        power = self.status.get(STATUS_POWER)
        return power is not None and power not in (True, 1, "1", "true")

    def peer_min_demands(self) -> list[float]:
        # A unit that is off or not heating does not need the outdoor unit,
        # so its minimum must not hold the others up.
        return [
            peer.cfg.min_demand
            for peer in self._group_peers()
            if peer.demand_enabled and peer.device_heating()
        ]

    async def async_run(self) -> None:
        """One demand control cycle."""
        if self._running:
            return
        self._running = True
        self._last_run = time.monotonic()
        try:
            await self._run()
        finally:
            self._running = False

    async def _run(self) -> None:
        outdoor = (
            self._read_sensor(self.outdoor_sensor)
            if self.outdoor_sensor
            else self.device_outdoor()
        )
        room = self._read_sensor(self.room_sensor) if self.room_sensor else self.device_room()
        self.outdoor, self.room = outdoor, room
        if outdoor is not None and room is not None:
            await self._calculate(outdoor, room)
        self._notify()

        # Always asked: also requests a missing detail status for the display.
        heating = self.device_heating(request_status=True)
        if not self.sends_demand:
            return
        if not heating:
            if self.device_off():
                await self._follow_group()
            return

        if self.override_active:
            # A fixed value: needs neither temperatures nor the curve.
            await self._send_demand(to_demand_step(self.override_value))
            return
        if outdoor is None or room is None or self.result is None:
            return
        await self._send_calculated(self.result)

    async def _calculate(self, outdoor: float, room: float) -> None:
        """Calculate the demand for display and control, switch the guard."""
        autot = self.device_setpoint()
        autor = _num(self.status.get(STATUS_AUTOR))

        try:
            result = calculate_demand(
                self.cfg, outdoor, room, autot, autor, self.peer_min_demands()
            )
        except ValueError as err:
            _LOGGER.warning("%s: demand control: %s", self.name, err)
            self.result = None
            return
        self.result = result

        if self.demand_enabled and self.cfg.guard_enabled:
            new_guard = guard_transition(self.guard_active, room, autot, autor)
            if new_guard is not None:
                self.guard_active = new_guard
                heatback = (
                    self.cfg.heatback_guard if new_guard else self.cfg.heatback_normal
                )
                _LOGGER.info(
                    "%s: guard %s, room=%s°C → heatback=%s",
                    self.name,
                    "ON" if new_guard else "OFF",
                    room,
                    heatback,
                )
                await self._publish_setting("heatback", heatback)

    async def _send_calculated(self, result: DemandResult) -> None:
        """Send the calculated demand, observing the delays."""
        now = time.monotonic()
        remaining = self._limiter.remaining(self.cfg, result.demand, now)
        if remaining == 0:
            await self._send_demand(result.demand)
        elif remaining < 0:
            # Nothing new to send. But the unit may not run with what was
            # sent last: a lost publish, a command it ignored, a restart of
            # the firmware or a change from its own web page. Send again.
            actual = self.device_demand()
            if (
                actual is not None
                and actual != result.demand
                and now - self._limiter.last_change >= RESEND_INTERVAL
            ):
                _LOGGER.warning(
                    "%s: unit reports demand %s%%, expected %s%%; sending again",
                    self.name,
                    actual,
                    result.demand,
                )
                await self._send_demand(result.demand)
        else:
            _LOGGER.debug(
                "%s: demand %s%% → %s%% held, %ds remaining",
                self.name,
                self._limiter.last_sent,
                result.demand,
                remaining,
            )

    async def _follow_group(self) -> None:
        """Switched off: take the demand of the heating units of the group.

        The outdoor unit of a multi-split also goes by the demand set on
        indoor units that are off, so an off unit left at 70 % kept the
        outdoor unit there while the heating unit asked for 55 %.
        """
        targets = [
            peer._limiter.last_sent
            for peer in self._group_peers()
            if peer.sends_demand
            and peer.device_heating()
            and peer._limiter.last_sent is not None
        ]
        if not targets:
            return
        target = max(targets)
        now = time.monotonic()
        actual = self.device_demand()
        if self._limiter.last_sent != target:
            _LOGGER.info("%s: off, following group demand %s%%", self.name, target)
            await self._send_demand(target)
        elif (
            actual is not None
            and actual != target
            and now - self._limiter.last_change >= RESEND_INTERVAL
        ):
            _LOGGER.warning(
                "%s: off, unit reports demand %s%%, group runs %s%%; sending again",
                self.name,
                actual,
                target,
            )
            await self._send_demand(target)

    async def _send_demand(self, demand: int) -> None:
        changed = self._limiter.last_sent != demand
        if changed:
            _LOGGER.info("%s: demand → %s%%", self.name, demand)
        self._limiter.mark_sent(demand, time.monotonic())
        self._publish(self.topics.command("demand"), str(demand))
        if changed and self.device_heating():
            # Units of the group that are off follow this value.
            for peer in self._group_peers():
                if peer.device_off():
                    peer._schedule_run(force=True)

    @callback
    def _request_status(self) -> None:
        """Ask the firmware for a status report (command "connect")."""
        now = time.monotonic()
        if self._status_requested and now - self._status_requested < STATUS_REQUEST_INTERVAL:
            return
        self._status_requested = now
        _LOGGER.debug("%s: no detail status yet, requesting it", self.name)
        self._publish(self.topics.command("connect"), "")

    async def _publish_setting(self, field: str, value: float) -> None:
        self._publish(self.topics.setting(field), _fmt(value))

    @callback
    def _publish(self, topic: str, payload: str) -> None:
        """Publish without waiting for the broker, so a slow broker never
        blocks the control cycle."""

        async def publish() -> None:
            try:
                await mqtt.async_publish(self.hass, topic, payload)
            except HomeAssistantError as err:
                _LOGGER.warning("%s: publish to %s failed: %s", self.name, topic, err)

        self.entry.async_create_background_task(
            self.hass, publish(), f"{DOMAIN} publish {topic}"
        )
