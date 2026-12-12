"""Constants for the Faikout AC integration."""

from __future__ import annotations

from datetime import timedelta

from .demand import DemandConfig, format_pairs

DOMAIN = "faikout_ac"

CONF_DEVICE_ID = "device_id"
CONF_APP_NAME = "app_name"
CONF_TOPICS = "topics"
CONF_REVK_ID = "revk_id"  # chip ID, used by the firmware for its HA device

# Options
CONF_GROUP = "group"
CONF_OUTDOOR_SENSOR = "outdoor_sensor"
CONF_ROOM_SENSOR = "room_sensor"
CONF_CURVE = "curve"
CONF_MIN_DEMAND = "min_demand"
CONF_MAX_DEMAND = "max_demand"
CONF_BOOST_ENABLED = "boost_enabled"
CONF_BOOST_STAGES = "boost_stages"
CONF_TAPER_ENABLED = "taper_enabled"
CONF_TAPER_MAX = "taper_max"
CONF_GUARD_ENABLED = "guard_enabled"
CONF_HEATBACK_NORMAL = "heatback_normal"
CONF_HEATBACK_GUARD = "heatback_guard"
CONF_DELAY_INCREASE = "delay_increase"
CONF_DELAY_REDUCE = "delay_reduce"

GROUPS = ["A", "B", "C", "D", "E"]

_D = DemandConfig()
DEFAULT_OPTIONS: dict[str, object] = {
    CONF_GROUP: "",
    CONF_CURVE: format_pairs(_D.curve),
    CONF_MIN_DEMAND: _D.min_demand,
    CONF_MAX_DEMAND: _D.max_demand,
    CONF_BOOST_ENABLED: _D.boost_enabled,
    CONF_BOOST_STAGES: format_pairs(_D.boost_stages),
    CONF_TAPER_ENABLED: _D.taper_enabled,
    CONF_TAPER_MAX: _D.taper_max,
    CONF_GUARD_ENABLED: _D.guard_enabled,
    CONF_HEATBACK_NORMAL: _D.heatback_normal,
    CONF_HEATBACK_GUARD: _D.heatback_guard,
    CONF_DELAY_INCREASE: _D.delay_increase,
    CONF_DELAY_REDUCE: _D.delay_reduce,
}

# Status JSON keys of the Faikout device
STATUS_OUTDOOR = "outside"
STATUS_ROOM = "env"  # external room temperature, if one is sent
STATUS_HOME = "home"  # the unit's own room sensor
STATUS_POWER = "power"
STATUS_MODE = "mode"
STATUS_AUTOT = "autot"
STATUS_AUTOR = "autor"
STATUS_DEMAND = "demand"
MODE_HEAT = "H"
# hvac_action values of the firmware's HA state that mean "heating"
HEATING_ACTIONS = ("heating", "preheating", "defrosting")

MIN_RUN_INTERVAL = 60  # seconds between two calculations
FALLBACK_INTERVAL = timedelta(seconds=180)
# Time the unit gets to take over a sent demand before it is sent again
RESEND_INTERVAL = 120  # seconds
STATUS_REQUEST_INTERVAL = 300  # seconds between two status requests
REVK_ID_TIMEOUT = 10  # seconds to wait for the retained state message
