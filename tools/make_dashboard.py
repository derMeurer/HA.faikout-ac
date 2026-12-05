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
        "group": "multi_split_gruppe",
        "curve": "heizkurve",
        "min": "mindestbedarf",
        "max": "hochstbedarf",
        "boost_on": "boost",
        "boost_stages": "boost_stufen",
        "taper_on": "taper",
        "taper_max": "maximale_absenkung",
        "guard_on": "guard",
        "heatback_normal": "heatback_normal",
        "heatback_guard": "heatback_guard",
        "delay_up": "verzogerung_erhohen",
        "delay_down": "verzogerung_absenken",
        "chart": "kennlinien",
    },
    "en": {
        "calc": "calculated_demand",
        "guard": "demand_guard",
        "outdoor": "demand_outdoor_temperature",
        "room": "demand_room_temperature",
        "control": "demand_control",
        "override": "demand_override",
        "override_value": "demand_override_value",
        "group": "multi_split_group",
        "curve": "heating_curve",
        "min": "minimum_demand",
        "max": "maximum_demand",
        "boost_on": "boost",
        "boost_stages": "boost_stages",
        "taper_on": "taper",
        "taper_max": "maximum_taper",
        "guard_on": "guard",
        "heatback_normal": "heatback_normal",
        "heatback_guard": "heatback_guard",
        "delay_up": "delay_increase",
        "delay_down": "delay_reduce",
        "chart": "demand_curves",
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


SETTINGS_HELP = """\
**Gruppe:** alle Innengeräte an derselben Außeneinheit gleich (z. B. A), Einzelgeräte „Keine“.
**Heizkurve:** Außentemperatur:Bedarf, z. B. `-5:80, 0:75, 5:65, 10:55, 15:30`.
**Boost:** erhöht den Bedarf, wenn der Raum unter dem Sollwert liegt. Stufen: K unter Soll:+%, z. B. `0.3:5, 0.6:10`.
**Taper:** senkt den Bedarf, wenn der Raum knapp über dem Sollwert liegt, höchstens um *Maximale Absenkung*.
**Guard:** ab Sollwert + Hysterese + 0,1 K wird *Heatback Guard* statt *Heatback normal* gesetzt.
**Verzögerung:** so lange wird eine Erhöhung bzw. Absenkung seit der letzten Änderung zurückgehalten.
Die **Kennlinien** über jedem Gerät zeichnet die Integration mit derselben Rechnung, mit der sie regelt (inkl. 5er-Rundung); der weiße Punkt ist der aktuelle Arbeitspunkt.
Änderungen wirken sofort. Die Temperatursensoren stellst du unter Einstellungen → Geräte & Dienste → Faikout AC → Konfigurieren ein."""


def settings_section(title: str, slug: str, s: dict[str, str]) -> dict:
    """All demand control settings of one indoor unit."""

    def row(domain: str, key: str, name: str) -> dict:
        return {"entity": f"{domain}.{slug}_{s[key]}", "name": name}

    def divider(label: str) -> dict:
        return {"type": "section", "label": label}

    return {
        "type": "grid",
        "cards": [
            {"type": "heading", "heading": title, "icon": "mdi:tune-variant"},
            {
                "type": "picture-entity",
                "entity": f"image.{slug}_{s['chart']}",
                "show_name": False,
                "show_state": False,
                "grid_options": {"columns": "full"},
            },
            {
                "type": "entities",
                "show_header_toggle": False,
                "grid_options": {"columns": "full"},
                "entities": [
                    row("switch", "control", "Bedarfsregelung"),
                    row("select", "group", "Multi-Split-Gruppe"),
                    divider("Heizkurve"),
                    row("text", "curve", "Außen-°C:Bedarf %"),
                    row("number", "min", "Mindestbedarf"),
                    row("number", "max", "Höchstbedarf"),
                    divider("Boost"),
                    row("switch", "boost_on", "Boost"),
                    row("text", "boost_stages", "Stufen (K:+%)"),
                    divider("Taper"),
                    row("switch", "taper_on", "Taper"),
                    row("number", "taper_max", "Maximale Absenkung"),
                    divider("Guard"),
                    row("switch", "guard_on", "Guard"),
                    row("number", "heatback_normal", "Heatback normal"),
                    row("number", "heatback_guard", "Heatback Guard"),
                    divider("Verzögerung"),
                    row("number", "delay_up", "Beim Erhöhen"),
                    row("number", "delay_down", "Beim Absenken"),
                ],
            },
        ],
    }


def settings_view(rooms: list[tuple[str, str, str]], s: dict[str, str]) -> dict:
    """Second view: settings, one column per indoor unit."""
    help_section = {
        "type": "grid",
        "column_span": 3,
        "cards": [{"type": "markdown", "content": SETTINGS_HELP, "grid_options": {"columns": "full"}}],
    }
    return {
        "title": "Einstellungen",
        "path": "einstellungen",
        "icon": "mdi:tune-variant",
        "type": "sections",
        "max_columns": 3,
        "sections": [help_section] + [settings_section(t, slug, s) for t, slug, _ in rooms],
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
            },
            settings_view(rooms, s),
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
