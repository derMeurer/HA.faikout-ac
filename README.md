# Faikout AC für Home Assistant

Custom Integration für **Faikout**, den ESP32-basierten Daikin-Controller von [RevK](https://github.com/revk/ESP32-Faikout).

Die Faikout-Firmware meldet ihre Grundfunktionen (Klima-Entität, Sensoren) bereits selbst per MQTT-Discovery an Home Assistant. Diese Integration ergänzt die Regelfunktionen aus dem ioBroker-Adapter [RaW79/ioBroker.faikout-ac](https://github.com/RaW79/ioBroker.faikout-ac), von dem dieses Repository ein Fork ist.

> **Status: frühe Entwicklung.** Bisher umgesetzt ist die Bedarfsregelung.

## Bedarfsregelung (Demand Control)

Im Heizbetrieb begrenzt die Integration die Leistung der Außeneinheit (`demand`) abhängig von der Außentemperatur. Ziel ist ein gleichmäßiger Verdichterbetrieb statt Takten und Volllastspitzen.

- **Heizkurve:** Stützpunkte Außentemperatur → Bedarf in %, linear interpoliert
- **Boost:** erhöht den Bedarf stufenweise, wenn der Raum unter dem Sollwert (`autot`) liegt
- **Taper:** senkt den Bedarf linear ab, wenn der Raum zwischen Sollwert und Guard-Schwelle liegt
- **Guard:** ab Sollwert + Hysterese (`autor`) + 0,1 K wird `heatback` auf einen höheren Wert gesetzt, unter dem Sollwert wieder zurück
- **Verzögerung:** Erhöhungen und Absenkungen werden erst nach einer einstellbaren Zeit seit der letzten Änderung gesendet
- **Manuelle Übersteuerung:** fester Bedarfswert statt Kurve
- **5er-Schritte:** Der Bedarf wird auf 5 % gerundet (30–100 %). Die Firmware bietet nur diese Stufen an, Zwischenwerte übernimmt das Gerät nicht.
- **Multi-Split:** Geräte derselben Gruppe (A–E) gehen nie unter den höchsten Mindestbedarf der Gruppe
- **Externe Sensoren:** optional beliebige Home-Assistant-Sensoren für Außen- und Raumtemperatur; sonst `outside` und `env` des Geräts; ohne `env` (keine externe Raumtemperatur gesendet) der eigene Fühler `home`

Gesendet wird nur, wenn die Bedarfsregelung eingeschaltet ist und das Gerät eingeschaltet im Modus Heizen läuft. Berechnet und angezeigt wird immer.

### Entitäten pro Gerät

Home Assistant bildet die Entitäts-IDs in der Sprache der Instanz. `<name>` ist der Gerätename in Kleinbuchstaben.

| Deutsch | Englisch | Beschreibung |
|---|---|---|
| `switch.<name>_bedarfsregelung` | `switch.<name>_demand_control` | Bedarfsregelung ein/aus |
| `switch.<name>_bedarf_manuell` | `switch.<name>_demand_override` | Manuelle Übersteuerung ein/aus |
| `number.<name>_manueller_bedarfswert` | `number.<name>_demand_override_value` | Manueller Bedarfswert (30–100 %) |
| `sensor.<name>_berechneter_bedarf` | `sensor.<name>_calculated_demand` | Berechneter Bedarf; Attribute `base`, `boost`, `taper`, `group_floor` |
| `sensor.<name>_verwendete_aussentemperatur` | `sensor.<name>_demand_outdoor_temperature` | Verwendete Außentemperatur |
| `sensor.<name>_verwendete_raumtemperatur` | `sensor.<name>_demand_room_temperature` | Verwendete Raumtemperatur |
| `binary_sensor.<name>_guard_aktiv` | `binary_sensor.<name>_demand_guard` | Guard aktiv |

Das Gerät wird als „verbunden über“ mit dem Gerät verknüpft, das die Faikout-Firmware selbst per MQTT anlegt.

## Voraussetzungen

- Home Assistant 2025.3 oder neuer
- MQTT-Integration, verbunden mit dem Broker, an den die Faikout-Geräte senden
- Faikout-Gerät per HTTP aus Home Assistant erreichbar (nur bei der Einrichtung)

## Installation

**HACS (ein Klick):**

[![Repository in HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=derMeurer&repository=HA.faikout-ac&category=integration)

Der Button öffnet deine Home-Assistant-Instanz und fügt das Repository in HACS hinzu. Danach **Herunterladen** und Home Assistant neu starten.

**HACS (von Hand):** HACS → Integrationen → ⋮ → Benutzerdefinierte Repositories → `https://github.com/derMeurer/HA.faikout-ac`, Kategorie *Integration* → **Faikout AC** installieren → Home Assistant neu starten.

**Manuell:** Ordner `custom_components/faikout_ac` nach `<config>/custom_components/` kopieren und Home Assistant neu starten.

## Einrichtung

[![Einrichtung der Integration starten](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=faikout_ac)

1. Button oben anklicken oder: Einstellungen → Geräte & Dienste → Integration hinzufügen → **Faikout AC**
2. IP-Adresse des Geräts eingeben. Geräte-ID und MQTT-Topic-Einstellungen werden von der Weboberfläche des Geräts gelesen.
3. Über **Konfigurieren** die Bedarfsregelung einstellen (Kurve, Boost, Taper, Guard, Gruppe, Sensoren).
4. Den Schalter **Bedarfsregelung** einschalten.

Ändert sich die IP-Adresse oder die Topic-Konfiguration auf dem Gerät: Integration → ⋮ → **Neu konfigurieren**.

## Entwicklung

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
pytest
```

- `custom_components/faikout_ac/demand.py`: Regellogik ohne Home-Assistant-Abhängigkeit
- `custom_components/faikout_ac/discovery.py`: HTML-Auswertung und MQTT-Topics
- `custom_components/faikout_ac/controller.py`: Laufzeit pro Gerät (MQTT, Trigger, Senden)
- `iobroker/`: der ursprüngliche ioBroker-Adapter als Referenz

## Lizenz

MIT, siehe [LICENSE](LICENSE).
