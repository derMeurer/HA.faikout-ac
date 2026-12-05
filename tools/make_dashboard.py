"""Generate the "Klima" dashboard for Faikout AC.

Home Assistant has no blueprints for dashboards, so this script writes the
dashboard YAML for your devices. Without --room it writes the template with
placeholders that dashboards/klima.yaml in this repository contains.

    python3 tools/make_dashboard.py --lang de \\
        --room "Arbeitszimmer:daikinarbeitszimmer:daikin_arbeitszimmer" \\
        --room "Schlafzimmer:daikinschlafzimmer:daikin_schlafzimmer" > klima.yaml

--room is TITLE:SLUG:FIRMWARE_SLUG
  TITLE          heading in the dashboard
  SLUG           this integration's entities, e.g. switch.SLUG_bedarfsregelung
  FIRMWARE_SLUG  the firmware's MQTT entities, e.g. climate.FIRMWARE_SLUG_mqtt_hvac
--lang is the language of the Home Assistant instance (entity IDs follow it).

Needs PyYAML (pip install pyyaml).
"""

from __future__ import annotations

import argparse
import sys

import yaml

# Entity ID suffixes of this integration per instance language
SUFFIXES = {
    "de": {
        "calc": "berechneter_bedarf",
        "guard": "guard_aktiv",
        "outdoor": "verwendete_aussentemperatur",
        "room": "verwendete_raumtemperatur",
        "control": "bedarfsregelung",
        "override": "bedarf_manuell",
        "override_value": "manueller_bedarfswert",
    },
    "en": {
        "calc": "calculated_demand",
        "guard": "demand_guard",
        "outdoor": "demand_outdoor_temperature",
        "room": "demand_room_temperature",
        "control": "demand_control",
        "override": "demand_override",
        "override_value": "demand_override_value",
    },
}

# (title, slug, firmware slug) used for the template
PLACEHOLDERS = [
    ("RAUM1", "geraet1", "firmware1"),
    ("RAUM2", "geraet2", "firmware2"),
    ("RAUM3", "geraet3", "firmware3"),
]

TEMPLATE_HEADER = """\
# Dashboard "Klima" für Faikout AC – Vorlage
# Platzhalter per Suchen & Ersetzen ändern, Anleitung in README.md:
#   RAUM1..3      Überschrift, z. B. Arbeitszimmer
#   geraet1..3    Name der Entitäten dieser Integration, z. B. daikinarbeitszimmer
#                 (aus switch.daikinarbeitszimmer_bedarfsregelung)
#   firmware1..3  Name der Entitäten der Faikout-Firmware, z. B. daikin_arbeitszimmer
#                 (aus climate.daikin_arbeitszimmer_mqtt_hvac)
# Weniger als drei Geräte: Abschnitt RAUM3 und seine Zeilen in Tabelle und Verläufen löschen.
# Die Entitätsnamen gelten für eine deutschsprachige Instanz; für Englisch:
#   python3 tools/make_dashboard.py --lang en
"""

GENERATED_HEADER = '# Dashboard "Klima" für Faikout AC, erzeugt mit tools/make_dashboard.py\n'

MODES = (
    "{'heat': 'Heizen', 'cool': 'Kühlen', 'dry': 'Entfeuchten', 'fan_only': 'Lüften', "
    "'heat_cool': 'Auto', 'auto': 'Auto', 'off': 'Aus'}"
)


def _str(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


yaml.SafeDumper.add_representer(str, _str)


def outdoor_card(rooms: list[tuple[str, str, str]], s: dict[str, str]) -> dict:
    """Markdown table: which unit sets the demand the outdoor unit gets."""
    room_list = ", ".join(f"('{t}', '{slug}', '{fw}')" for t, slug, fw in rooms)
    content = "\n".join(
        [
            "{%- set rooms = [" + room_list + "] %}",
            "{%- set modes = " + MODES + " %}",
            "{%- set ns = namespace(calc=[], dev=[], heating=0) %}",
            "{%- for t, s, fw in rooms %}",
            "{%- set d = states('select.' ~ fw ~ '_demand_control') %}",
            "{%- if is_state('climate.' ~ fw ~ '_mqtt_hvac', 'heat') %}{% set ns.heating = ns.heating + 1 %}"
            "{% if d | is_number %}{% set ns.dev = ns.dev + [d | int] %}{% endif %}{% endif %}",
            "{%- endfor %}",
            "{%- set top = ns.dev | max if ns.dev else none %}",
            "| Raum | Betrieb | Bedarf berechnet | Bedarf am Gerät |",
            "|:--|:--|--:|--:|",
            "{%- for t, s, fw in rooms %}",
            "{%- set mode = states('climate.' ~ fw ~ '_mqtt_hvac') %}",
            "{%- set c = states('sensor.' ~ s ~ '_" + s["calc"] + "') %}",
            "{%- set d = states('select.' ~ fw ~ '_demand_control') %}",
            "{%- set heat = mode == 'heat' %}",
            "{%- if heat and c | is_number %}{% set ns.calc = ns.calc + [c | int] %}{% endif %}",
            "{%- set lead = heat and top is not none and d | is_number and d | int == top %}",
            "| {{ '**' ~ t ~ '**' if lead else t }} | {{ modes.get(mode, mode) }} "
            "| {{ (c | int ~ ' %') if c | is_number else '–' }} "
            "| {{ ('**' ~ d ~ ' %** ◀' if lead else d ~ ' %') if d | is_number else '–' }} |",
            "{%- endfor %}",
            "",
            "{% if top is not none -%}",
            "### Am Außengerät wirksam: {{ top }} %",
            "Berechnet wären {{ ns.calc | max if ns.calc else '–' }} %. "
            "Es zählt nur der höchste Bedarf der Geräte, die gerade heizen.",
            "{%- elif ns.heating -%}",
            "### Am Außengerät wirksam: unbekannt",
            "Die heizenden Geräte melden keinen Bedarf in 5er-Stufen. "
            "Nach dem nächsten Senden der Bedarfsregelung erscheint er hier.",
            "{%- else -%}",
            "### Außengerät: kein Gerät heizt",
            "{%- endif %}",
        ]
    )
    return {
        "type": "grid",
        "column_span": 3,
        "cards": [
            {"type": "heading", "heading": "Außengerät (Multi-Split)", "icon": "mdi:heat-pump-outline"},
            {"type": "markdown", "content": content, "grid_options": {"columns": "full"}},
        ],
    }


def room_section(title: str, slug: str, fw: str, s: dict[str, str]) -> dict:
    """One column per indoor unit."""
    calc = f"sensor.{slug}_{s['calc']}"

    def attr(attribute: str, name: str) -> dict:
        return {"type": "attribute", "entity": calc, "attribute": attribute, "name": name, "suffix": "%"}

    return {
        "type": "grid",
        "cards": [
            {"type": "heading", "heading": title, "icon": "mdi:air-conditioner"},
            {
                "type": "tile",
                "entity": f"climate.{fw}_mqtt_hvac",
                "name": "Klima",
                "grid_options": {"columns": "full"},
                "features": [{"type": "target-temperature"}],
            },
            {"type": "tile", "entity": f"select.{fw}_demand_control", "name": "Bedarf am Gerät", "icon": "mdi:speedometer"},
            {"type": "tile", "entity": f"sensor.{fw}_power_consumption", "name": "Leistung"},
            {"type": "tile", "entity": calc, "name": "Bedarf berechnet", "icon": "mdi:gauge"},
            {"type": "tile", "entity": f"binary_sensor.{slug}_{s['guard']}", "name": "Guard"},
            {"type": "tile", "entity": f"sensor.{slug}_{s['outdoor']}", "name": "Außen"},
            {"type": "tile", "entity": f"sensor.{slug}_{s['room']}", "name": "Raum"},
            {
                "type": "entities",
                "title": "Steuerung",
                "show_header_toggle": False,
                "entities": [
                    {"entity": f"switch.{slug}_{s['control']}", "name": "Bedarfsregelung"},
                    {"entity": f"switch.{slug}_{s['override']}", "name": "Bedarf manuell"},
                    {"entity": f"number.{slug}_{s['override_value']}", "name": "Manueller Wert"},
                ],
            },
            {
                "type": "entities",
                "title": "Berechnung",
                "entities": [
                    attr("base", "Basis (Heizkurve)"),
                    attr("boost", "Boost"),
                    attr("taper", "Taper"),
                    attr("group_floor", "Gruppen-Minimum"),
                ],
            },
        ],
    }


def history_section(rooms: list[tuple[str, str, str]], s: dict[str, str]) -> dict:
    """24 h graphs over the full width."""

    def graph(title: str, entities: list[dict]) -> dict:
        return {
            "type": "history-graph",
            "title": title,
            "hours_to_show": 24,
            "grid_options": {"columns": "full"},
            "entities": entities,
        }

    first_slug = rooms[0][1]
    return {
        "type": "grid",
        "column_span": 3,
        "cards": [
            {"type": "heading", "heading": "Verlauf (24 Stunden)", "icon": "mdi:chart-line"},
            graph("Berechneter Bedarf", [{"entity": f"sensor.{slug}_{s['calc']}", "name": t} for t, slug, _ in rooms]),
            graph("Leistungsaufnahme", [{"entity": f"sensor.{fw}_power_consumption", "name": t} for t, _, fw in rooms]),
            graph(
                "Temperaturen",
                [{"entity": f"sensor.{first_slug}_{s['outdoor']}", "name": "Außen"}]
                + [{"entity": f"sensor.{slug}_{s['room']}", "name": t} for t, slug, _ in rooms],
            ),
        ],
    }


def build(rooms: list[tuple[str, str, str]], s: dict[str, str]) -> dict:
    """Whole dashboard."""
    sections = [outdoor_card(rooms, s)]
    sections += [room_section(t, slug, fw, s) for t, slug, fw in rooms]
    sections.append(history_section(rooms, s))
    return {
        "title": "Klima",
        "views": [
            {
                "title": "Bedarfsregelung",
                "path": "bedarfsregelung",
                "icon": "mdi:heat-pump",
                "type": "sections",
                "max_columns": 3,
                "sections": sections,
            }
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--room", action="append", default=[], help="TITLE:SLUG:FIRMWARE_SLUG")
    parser.add_argument("--lang", choices=sorted(SUFFIXES), default="de")
    args = parser.parse_args()

    rooms: list[tuple[str, str, str]] = []
    for spec in args.room:
        parts = [p.strip() for p in spec.split(":")]
        if len(parts) != 3 or not all(parts):
            parser.error(f"--room needs TITLE:SLUG:FIRMWARE_SLUG, got {spec!r}")
        rooms.append((parts[0], parts[1], parts[2]))
    header = GENERATED_HEADER if rooms else TEMPLATE_HEADER
    dashboard = build(rooms or PLACEHOLDERS, SUFFIXES[args.lang])
    sys.stdout.write(header + yaml.safe_dump(dashboard, allow_unicode=True, sort_keys=False, width=120))


if __name__ == "__main__":
    main()
