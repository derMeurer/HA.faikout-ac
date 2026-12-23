"""Integration tests in a real Home Assistant with mocked MQTT.

Needs: pip install pytest-homeassistant-custom-component paho-mqtt
Run from the repo root:  pytest tests
"""

import asyncio
import json
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
)

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.faikout_ac.const import DOMAIN
from custom_components.faikout_ac.discovery import DeviceInfo, TopicConfig

DATA = {
    "host": "192.0.2.10",
    "name": "Wohnzimmer",
    "device_id": "ABC123",
    "app_name": "Faikout",
    "topics": {
        "topiccommand": "command",
        "topicsetting": "setting",
        "topicstate": "state",
        "prefixapp": False,
        "prefixhost": False,
    },
}
STATUS = {"power": True, "mode": "H", "outside": 5, "env": 21.0, "autot": 21.0, "autor": 0.3}


@pytest.fixture(autouse=True)
def no_throttle():
    with (
        patch("custom_components.faikout_ac.controller.MIN_RUN_INTERVAL", 0),
        patch("custom_components.faikout_ac.controller.REVK_ID_TIMEOUT", 0.05),
    ):
        yield


async def _setup(hass: HomeAssistant, options=None) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="ABC123", options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _published(mqtt_mock) -> list[tuple[str, str]]:
    """(topic, payload) of every MQTT publish so far."""
    return [(c.args[0], c.args[1]) for c in mqtt_mock.async_publish.call_args_list]


async def _status(hass: HomeAssistant, **changes) -> None:
    async_fire_mqtt_message(hass, "state/ABC123/status", json.dumps({**STATUS, **changes}))
    await hass.async_block_till_done()


async def test_config_flow(hass: HomeAssistant, mqtt_mock) -> None:
    info = DeviceInfo("ABC123", "Faikout", TopicConfig())
    with patch("custom_components.faikout_ac.config_flow.async_discover", return_value=info):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "192.0.2.10", "name": "Wohnzimmer"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Wohnzimmer"
    assert result["data"] == DATA


async def test_config_flow_cannot_connect(hass: HomeAssistant, mqtt_mock) -> None:
    with patch(
        "custom_components.faikout_ac.config_flow.async_discover", side_effect=TimeoutError
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "192.0.2.99"}
        )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_calculates_but_does_not_send_while_disabled(hass, mqtt_mock) -> None:
    await _setup(hass)
    await _status(hass)
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "65"
    assert hass.states.get("switch.wohnzimmer_demand_control").state == "off"
    assert not any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))


async def test_sends_demand_when_enabled_and_heating(hass, mqtt_mock) -> None:
    await _setup(hass)
    await _status(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await hass.async_block_till_done()
    assert ("command/ABC123/demand", "65") in _published(mqtt_mock)

    # Not heating → nothing new is sent.
    mqtt_mock.async_publish.reset_mock()
    await _status(hass, mode="C", outside=-5)
    assert mqtt_mock.async_publish.call_count == 0
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "80"


async def test_guard_and_override(hass, mqtt_mock) -> None:
    await _setup(hass)
    await _status(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _status(hass, env=21.4)
    assert ("setting/ABC123/heatback", "6") in _published(mqtt_mock)
    assert hass.states.get("binary_sensor.wohnzimmer_demand_guard").state == "on"

    await _status(hass, env=21.0)
    assert ("setting/ABC123/heatback", "3") in _published(mqtt_mock)
    assert hass.states.get("binary_sensor.wohnzimmer_demand_guard").state == "off"

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.wohnzimmer_demand_override_value", "value": 45},
        blocking=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_override"}, blocking=True
    )
    await hass.async_block_till_done()
    assert ("command/ABC123/demand", "45") in _published(mqtt_mock)


async def test_external_sensors_and_group(hass, mqtt_mock) -> None:
    hass.states.async_set("sensor.aussen", "-5", {"device_class": "temperature"})
    await _setup(hass, {"outdoor_sensor": "sensor.aussen", "group": "A", "min_demand": 30})
    peer_data = {**DATA, "device_id": "DEF456", "name": "Schlafzimmer"}
    peer = MockConfigEntry(
        domain=DOMAIN, data=peer_data, unique_id="DEF456", options={"group": "A", "min_demand": 50}
    )
    peer.add_to_hass(hass)
    assert await hass.config_entries.async_setup(peer.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.schlafzimmer_demand_control"}, blocking=True
    )

    # Peer heats: its minimum counts for the group.
    async_fire_mqtt_message(hass, "state/DEF456/status", json.dumps(STATUS))
    await hass.async_block_till_done()

    await _status(hass, outside=20)
    assert hass.states.get("sensor.wohnzimmer_demand_outdoor_temperature").state == "-5.0"
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "80"

    hass.states.async_set("sensor.aussen", "20", {"device_class": "temperature"})
    await hass.async_block_till_done()
    calc = hass.states.get("sensor.wohnzimmer_calculated_demand")
    assert calc.state == "50"  # curve gives 30, group peer floor is 50
    assert calc.attributes["group_floor"] == 50

    # Peer switched off: it no longer holds the group up.
    async_fire_mqtt_message(hass, "state/DEF456/status", json.dumps({**STATUS, "power": False}))
    await hass.async_block_till_done()
    calc = hass.states.get("sensor.wohnzimmer_calculated_demand")
    assert calc.state == "30"
    assert calc.attributes["group_floor"] is None


async def test_options_flow_validation(hass, mqtt_mock) -> None:
    entry = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    base = {
        "curve": "-5:80",
        "min_demand": 30,
        "max_demand": 95,
        "boost_enabled": True,
        "boost_stages": "0.3:5",
        "taper_enabled": True,
        "taper_max": 15,
        "guard_enabled": True,
        "heatback_normal": 3,
        "heatback_guard": 6,
        "delay_increase": 300,
        "delay_reduce": 0,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], base)
    assert result["errors"] == {"curve": "curve_too_short"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**base, "curve": "-5:80, 15:30"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["curve"] == "-5:80, 15:30"


PAGE0 = '<a href="/">Home</a> Faikout<small>v1</small><h1>ABC123 Daikin</h1>'
PAGE3 = '<input id="topicstate" value="stat"><input id="prefixhost" type="checkbox" checked>'


async def _user_flow(hass: HomeAssistant, host: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"host": host})


async def test_discovery_accepts_browser_url(hass, mqtt_mock, aioclient_mock) -> None:
    aioclient_mock.get("http://192.0.2.10/revk-settings?_page=0", text=PAGE0)
    aioclient_mock.get("http://192.0.2.10/revk-settings?_page=-3", text=PAGE3)
    result = await _user_flow(hass, " http://192.0.2.10/ ")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["host"] == "192.0.2.10"
    assert result["data"]["device_id"] == "ABC123"
    assert result["data"]["topics"]["topicstate"] == "stat"
    assert result["data"]["topics"]["prefixhost"] is True


async def test_discovery_topic_page_missing_uses_defaults(hass, mqtt_mock, aioclient_mock) -> None:
    aioclient_mock.get("http://192.0.2.10/revk-settings?_page=0", text=PAGE0)
    aioclient_mock.get("http://192.0.2.10/revk-settings?_page=-3", status=404)
    result = await _user_flow(hass, "192.0.2.10")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["topics"] == DATA["topics"]


async def test_discovery_errors(hass, mqtt_mock, aioclient_mock) -> None:
    aioclient_mock.get("http://192.0.2.10/revk-settings?_page=0", text="<html>no id</html>")
    result = await _user_flow(hass, "192.0.2.10")
    assert result["errors"] == {"base": "not_faikout"}
    aioclient_mock.clear_requests()
    aioclient_mock.get("http://192.0.2.11/revk-settings?_page=0", exc=TimeoutError)
    result = await _user_flow(hass, "192.0.2.11")
    assert result["errors"] == {"base": "cannot_connect"}


def _firmware_device(hass: HomeAssistant, chip_id: str = "AABBCCDDEEFF"):
    """The device the Faikout firmware creates via MQTT discovery."""
    mqtt_entry = MockConfigEntry(domain="mqtt")
    mqtt_entry.add_to_hass(hass)
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id,
        identifiers={("mqtt", chip_id)},
        name="Wohnzimmer",
        manufacturer="RevK",
    )


async def test_device_connected_via_firmware_device(hass, mqtt_mock) -> None:
    fw = _firmware_device(hass)
    entry = MockConfigEntry(
        domain=DOMAIN, data={**DATA, "revk_id": "AABBCCDDEEFF"}, unique_id="ABC123"
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ent = er.async_get(hass).async_get("switch.wohnzimmer_demand_control")
    device = dr.async_get(hass).async_get(ent.device_id)
    assert (DOMAIN, "ABC123") in device.identifiers
    assert device.via_device_id == fw.id


async def test_chip_id_read_from_state_message(hass, mqtt_mock) -> None:
    fw = _firmware_device(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="ABC123")
    entry.add_to_hass(hass)
    with patch("custom_components.faikout_ac.controller.REVK_ID_TIMEOUT", 5):
        setup = hass.async_create_task(hass.config_entries.async_setup(entry.entry_id))
        for _ in range(20):
            await asyncio.sleep(0)
        async_fire_mqtt_message(hass, "state/ABC123", '{"id":"AABBCCDDEEFF","up":true}')
        assert await setup
    await hass.async_block_till_done()
    assert entry.data["revk_id"] == "AABBCCDDEEFF"
    ent = er.async_get(hass).async_get("switch.wohnzimmer_demand_control")
    assert dr.async_get(hass).async_get(ent.device_id).via_device_id == fw.id


async def test_own_device_without_firmware_device(hass, mqtt_mock) -> None:
    await _setup(hass)
    ent = er.async_get(hass).async_get("switch.wohnzimmer_demand_control")
    device = dr.async_get(hass).async_get(ent.device_id)
    assert (DOMAIN, "ABC123") in device.identifiers


async def test_room_falls_back_to_unit_sensor(hass, mqtt_mock) -> None:
    """Without an external reference the status has no "env", only "home"."""
    await _setup(hass)
    status = {k: v for k, v in STATUS.items() if k != "env"}
    async_fire_mqtt_message(hass, "state/ABC123/status", json.dumps({**status, "home": 21.0}))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.wohnzimmer_demand_room_temperature").state == "21.0"
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "65"


async def test_outdoor_shown_without_room(hass, mqtt_mock) -> None:
    await _setup(hass)
    async_fire_mqtt_message(hass, "state/ABC123/status", json.dumps({"outside": 4.5}))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.wohnzimmer_demand_outdoor_temperature").state == "4.5"
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "unknown"


# What the firmware sends for Home Assistant on state/<id> (revk_state_extra)
HA_STATE = {"id": "AABBCCDDEEFF", "up": True, "power": True, "mode": "heat", "target": 22.0,
            "temp": 21.0, "outside": 5.5, "demand": 40}


async def _ha_state(hass: HomeAssistant, **changes) -> None:
    async_fire_mqtt_message(hass, "state/ABC123", json.dumps({**HA_STATE, **changes}))
    await hass.async_block_till_done()


async def test_works_with_ha_state_only(hass, mqtt_mock) -> None:
    """No retained detail status after a restart: the HA state is enough."""
    await _setup(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _ha_state(hass)
    assert hass.states.get("sensor.wohnzimmer_demand_outdoor_temperature").state == "5.5"
    assert hass.states.get("sensor.wohnzimmer_demand_room_temperature").state == "21.0"
    # 5.5 °C → 64 %, 1 K below target 22 → +10 % boost → 74 → 75
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "75"
    assert ("command/ABC123/demand", "75") in _published(mqtt_mock)


async def test_ha_state_off_sends_nothing(hass, mqtt_mock) -> None:
    await _setup(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _ha_state(hass, power=False, mode="off")
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "75"
    assert not any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))


async def test_heat_cool_uses_detail_mode(hass, mqtt_mock) -> None:
    """With Faikout auto control the HA mode is heat_cool even when heating."""
    await _setup(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _ha_state(hass, mode="heat_cool", action="idle")
    assert not any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))
    # No detail status yet (it only comes on mode changes): ask for it.
    assert ("command/ABC123/connect", "") in _published(mqtt_mock)
    await _status(hass, mode="H")
    assert any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))


async def test_heat_cool_without_status_uses_action(hass, mqtt_mock) -> None:
    """After a restart the detail status is missing: heating action is enough."""
    await _setup(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _ha_state(hass, mode="heat_cool", action="heating", demand=70)
    assert ("command/ABC123/demand", "75") in _published(mqtt_mock)


async def test_settings_entities_apply_live(hass, mqtt_mock) -> None:
    entry = await _setup(hass)
    device = entry.runtime_data
    await _status(hass)
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "65"

    # Heating curve as text: raise demand at 5 °C
    await hass.services.async_call(
        "text", "set_value",
        {"entity_id": "text.wohnzimmer_heating_curve", "value": "-5:90; 5:80 , 15:40"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert entry.options["curve"] == "-5:90, 5:80, 15:40"
    assert entry.runtime_data is device  # applied live, no reload
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "80"

    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.wohnzimmer_maximum_demand", "value": 70},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.wohnzimmer_calculated_demand").state == "70"

    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.wohnzimmer_multi_split_group", "option": "b"}, blocking=True,
    )
    assert entry.options["group"] == "B" and device.group == "B"
    assert entry.runtime_data is device


async def test_settings_validation(hass, mqtt_mock) -> None:
    from homeassistant.exceptions import ServiceValidationError

    entry = await _setup(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "text", "set_value", {"entity_id": "text.wohnzimmer_heating_curve", "value": "5-80"},
            blocking=True,
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "text", "set_value", {"entity_id": "text.wohnzimmer_heating_curve", "value": "5:80"},
            blocking=True,
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": "number.wohnzimmer_minimum_demand", "value": 100},
            blocking=True,
        )
    assert "curve" not in entry.options and "min_demand" not in entry.options


async def test_guard_switch_off_resets_heatback(hass, mqtt_mock) -> None:
    await _setup(hass)
    await _status(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _status(hass, env=21.4)
    assert hass.states.get("binary_sensor.wohnzimmer_demand_guard").state == "on"
    mqtt_mock.async_publish.reset_mock()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wohnzimmer_guard"}, blocking=True
    )
    await hass.async_block_till_done()
    assert ("setting/ABC123/heatback", "3") in _published(mqtt_mock)
    assert hass.states.get("binary_sensor.wohnzimmer_demand_guard").state == "off"


async def test_options_flow_still_reloads(hass, mqtt_mock) -> None:
    """Changing sensors in the options flow still reloads the entry."""
    entry = await _setup(hass)
    device = entry.runtime_data
    hass.config_entries.async_update_entry(entry, options={**entry.options, "room_sensor": "sensor.x"})
    await hass.async_block_till_done()
    assert entry.runtime_data is not device


async def test_group_select_shows_stored_group(hass, mqtt_mock) -> None:
    await _setup(hass, {"group": "A"})
    assert hass.states.get("select.wohnzimmer_multi_split_group").state == "a"


def test_chart_svg_is_valid_and_uses_control_function() -> None:
    import xml.etree.ElementTree as ET

    from custom_components.faikout_ac.chart import ChartInput, render_svg
    from custom_components.faikout_ac.demand import DemandConfig

    svg = render_svg(ChartInput(DemandConfig(), outdoor=5.5, room=21.0, setpoint=22.0,
                                hysteresis=0.3, demand=75))
    root = ET.fromstring(svg)
    texts = [t.text for t in root.iter("{http://www.w3.org/2000/svg}text")]
    assert "Heizkurve" in texts
    assert "Boost +10 % (≥0,6 K)" in texts
    assert "jetzt 75 %" in texts
    assert "Guard an" in texts and "ab +0,4 K" in texts
    assert "= Guard aus" in texts and "Hysterese" in texts
    assert "Taper: linear, max −15 %" in texts
    # Without boost/guard and without operating point
    svg = render_svg(ChartInput(DemandConfig(boost_enabled=False, guard_enabled=False)))
    texts = [t.text for t in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]
    assert not any(t and t.startswith("Boost +") for t in texts)
    assert "Sollwert unbekannt" in texts


async def test_chart_image_entity(hass, mqtt_mock, hass_client) -> None:
    entry = await _setup(hass)
    await _ha_state(hass)
    state = hass.states.get("image.wohnzimmer_demand_curves")
    assert state is not None
    client = await hass_client()
    resp = await client.get(state.attributes["entity_picture"])
    assert resp.status == 200
    assert resp.headers["Content-Type"].startswith("image/svg+xml")
    body = await resp.text()
    assert "jetzt 75 %" in body

    # A settings change redraws the picture
    before = state.state
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wohnzimmer_boost"}, blocking=True
    )
    await hass.async_block_till_done()
    after = hass.states.get("image.wohnzimmer_demand_curves")
    assert after.state != before
    resp = await client.get(after.attributes["entity_picture"])
    assert "Boost +10" not in await resp.text()


async def test_resends_when_unit_reports_other_demand(hass, mqtt_mock) -> None:
    """The unit does not run with the demand sent last: send it again."""
    await _setup(hass)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _ha_state(hass, demand=75)
    assert ("command/ABC123/demand", "75") in _published(mqtt_mock)
    mqtt_mock.async_publish.reset_mock()

    # Same target, unit agrees: nothing to send.
    await _ha_state(hass, demand=75)
    assert not any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))

    # Unit still at 70: too soon after sending, give it time.
    await _ha_state(hass, demand=70)
    assert not any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))

    with patch("custom_components.faikout_ac.controller.RESEND_INTERVAL", 0):
        await _ha_state(hass, demand=70)
    assert ("command/ABC123/demand", "75") in _published(mqtt_mock)


async def test_off_unit_follows_group_demand(hass, mqtt_mock) -> None:
    """An off unit of the group takes the demand of the heating unit."""
    await _setup(hass, {"group": "A"})
    peer_data = {**DATA, "device_id": "DEF456", "name": "Schlafzimmer"}
    peer = MockConfigEntry(
        domain=DOMAIN, data=peer_data, unique_id="DEF456", options={"group": "A"}
    )
    peer.add_to_hass(hass)
    assert await hass.config_entries.async_setup(peer.entry_id)
    await hass.async_block_till_done()
    for name in ("wohnzimmer", "schlafzimmer"):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": f"switch.{name}_demand_control"}, blocking=True
        )

    # Schlafzimmer is off and still set to 70 %.
    async_fire_mqtt_message(
        hass, "state/DEF456", json.dumps({**HA_STATE, "power": False, "mode": "off", "demand": 70})
    )
    await hass.async_block_till_done()
    assert not any(t == "command/DEF456/demand" for t, _ in _published(mqtt_mock))

    # Wohnzimmer heats and sends 75 %: Schlafzimmer follows at once.
    await _ha_state(hass, demand=70)
    assert ("command/ABC123/demand", "75") in _published(mqtt_mock)
    assert ("command/DEF456/demand", "75") in _published(mqtt_mock)

    # Not in the same group: an off unit is left alone.
    mqtt_mock.async_publish.reset_mock()
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.schlafzimmer_multi_split_group", "option": "none"}, blocking=True,
    )
    await hass.async_block_till_done()
    assert not any(t == "command/DEF456/demand" for t, _ in _published(mqtt_mock))


async def _override(hass: HomeAssistant, name: str = "wohnzimmer", value: int = 45) -> None:
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": f"number.{name}_demand_override_value", "value": value},
        blocking=True,
    )
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": f"switch.{name}_demand_override"}, blocking=True
    )
    await hass.async_block_till_done()


async def test_override_works_without_demand_control(hass, mqtt_mock) -> None:
    """The manual value is sent although the automatic control is off."""
    await _setup(hass)
    await _ha_state(hass, demand=70)
    await _override(hass)
    assert hass.states.get("switch.wohnzimmer_demand_control").state == "off"
    assert ("command/ABC123/demand", "45") in _published(mqtt_mock)

    # Switched off again: nothing controls the unit any more.
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wohnzimmer_demand_override"}, blocking=True
    )
    mqtt_mock.async_publish.reset_mock()
    await _ha_state(hass, demand=70)
    assert not any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))


async def test_override_works_without_temperatures(hass, mqtt_mock) -> None:
    """A fixed value needs neither outdoor nor room temperature."""
    await _setup(hass, {"outdoor_sensor": "sensor.missing"})
    await _ha_state(hass, demand=70)
    await _override(hass)
    assert ("command/ABC123/demand", "45") in _published(mqtt_mock)


async def test_override_not_sent_while_not_heating(hass, mqtt_mock) -> None:
    await _setup(hass)
    await _ha_state(hass, mode="cool")
    await _override(hass)
    assert not any(t == "command/ABC123/demand" for t, _ in _published(mqtt_mock))


async def test_override_off_returns_to_curve_at_once(hass, mqtt_mock) -> None:
    """The delay for increases does not hold the manual value."""
    await _setup(hass)
    await _ha_state(hass, demand=70)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.wohnzimmer_demand_control"}, blocking=True
    )
    await _override(hass)
    mqtt_mock.async_publish.reset_mock()
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.wohnzimmer_demand_override"}, blocking=True
    )
    await hass.async_block_till_done()
    assert ("command/ABC123/demand", "75") in _published(mqtt_mock)


async def test_off_unit_follows_manual_demand(hass, mqtt_mock) -> None:
    """Off units follow a heating unit that only has the manual value on."""
    await _setup(hass, {"group": "A"})
    peer = MockConfigEntry(
        domain=DOMAIN,
        data={**DATA, "device_id": "DEF456", "name": "Schlafzimmer"},
        unique_id="DEF456",
        options={"group": "A"},
    )
    peer.add_to_hass(hass)
    assert await hass.config_entries.async_setup(peer.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.schlafzimmer_demand_control"}, blocking=True
    )
    async_fire_mqtt_message(
        hass, "state/DEF456", json.dumps({**HA_STATE, "power": False, "mode": "off", "demand": 70})
    )
    await _ha_state(hass, demand=70)
    await _override(hass)
    assert ("command/DEF456/demand", "45") in _published(mqtt_mock)
