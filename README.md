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
- **Manuelle Übersteuerung:** fester Bedarfswert statt Kurve, auch bei ausgeschalteter Bedarfsregelung
- **5er-Schritte:** Der Bedarf wird auf 5 % gerundet (30–100 %). Die Firmware bietet nur diese Stufen an, Zwischenwerte übernimmt das Gerät nicht.
- **Multi-Split:** Geräte derselben Gruppe (A–E) gehen nie unter den höchsten Mindestbedarf der Gruppe
- **Externe Sensoren:** optional beliebige Home-Assistant-Sensoren für Außen- und Raumtemperatur; sonst `outside` und `env` des Geräts; ohne `env` (keine externe Raumtemperatur gesendet) der eigene Fühler `home`

Gesendet wird nur, wenn die Bedarfsregelung oder *Bedarf manuell* eingeschaltet ist und das Gerät eingeschaltet im Modus Heizen läuft. Berechnet und angezeigt wird immer.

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
| `image.<name>_kennlinien` | `image.<name>_demand_curves` | Kennlinien als Bild (siehe unten) |

**Einstellungen als Entitäten** (Kategorie *Konfiguration*, im Dashboard änderbar, wirken sofort):

| Deutsch | Englisch | Einstellung |
|---|---|---|
| `select.<name>_multi_split_gruppe` | `select.<name>_multi_split_group` | Multi-Split-Gruppe (Keine, A–E) |
| `text.<name>_heizkurve` | `text.<name>_heating_curve` | Heizkurve `Außen-°C:Bedarf %` |
| `number.<name>_mindestbedarf` / `_hochstbedarf` | `number.<name>_minimum_demand` / `_maximum_demand` | Mindest-/Höchstbedarf |
| `switch.<name>_boost`, `text.<name>_boost_stufen` | `switch.<name>_boost`, `text.<name>_boost_stages` | Boost ein/aus, Stufen `K:+%` |
| `switch.<name>_taper`, `number.<name>_maximale_absenkung` | `switch.<name>_taper`, `number.<name>_maximum_taper` | Taper ein/aus, maximale Absenkung |
| `switch.<name>_guard`, `number.<name>_heatback_normal` / `_heatback_guard` | `switch.<name>_guard`, `number.<name>_heatback_normal` / `_heatback_guard` | Guard ein/aus, Heatback-Werte |
| `number.<name>_verzogerung_erhohen` / `_absenken` | `number.<name>_delay_increase` / `_delay_reduce` | Verzögerungen |

Dieselben Einstellungen stehen auch unter **Konfigurieren**; beide Wege zeigen immer denselben Stand. Nur die Temperatursensoren werden ausschließlich dort gewählt.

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

## Einrichtung Schritt für Schritt

[![Einrichtung der Integration starten](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=faikout_ac)

### 1. Vorbereitung

- Die **MQTT-Integration** ist eingerichtet und mit dem Broker verbunden, an den die Faikout-Geräte senden.
- Optional, aber empfohlen: In der Weboberfläche jedes Faikout die **Home-Assistant-Anmeldung** eingeschaltet lassen. Dann wird das Gerät dieser Integration als „verbunden über“ mit dem Faikout-Gerät verknüpft, und die Klima-Entitäten der Firmware stehen fürs Dashboard bereit.
- **Andere Bedarfssteuerungen ausschalten:** Automationen oder Skripte, die den Bedarf (`demand`) der Geräte setzen, müssen aus sein. Sonst stellen sie und diese Integration abwechselnd den Bedarf um.

### 2. Geräte hinzufügen (für jedes Innengerät)

1. Button oben anklicken oder: **Einstellungen** → **Geräte & Dienste** → **Integration hinzufügen** → **Faikout AC**
2. **IP-Adresse** des Faikout eingeben (auch `http://…` aus der Browserzeile funktioniert) und einen **Namen**, z. B. `DaikinWohnzimmer`.
   Aus dem Namen entstehen die Entitäts-IDs, z. B. `switch.daikinwohnzimmer_bedarfsregelung`.
3. Bei einer Multi-Split-Anlage diesen Schritt für **jedes Innengerät** wiederholen.

### 3. Bedarfsregelung einstellen (für jedes Innengerät)

**Einstellungen** → **Geräte & Dienste** → **Faikout AC** → beim Gerät **Konfigurieren**:

| Feld | Empfehlung |
|---|---|
| **Multi-Split-Gruppe** | Alle Innengeräte, die an **derselben Außeneinheit** hängen, bekommen **denselben Buchstaben**, z. B. `A`. Eine zweite Außeneinheit bekommt `B` usw. Einzelgeräte (Single-Split): leer lassen. |
| **Außentemperatur-Sensor** | Leer lassen: Dann wird der Außenfühler der Anlage verwendet. Bei Multi-Split gilt er für alle Geräte der Gruppe. |
| **Raumtemperatur-Sensor** | In der Regel **leer lassen**. Dann wird die Raumtemperatur verwendet, nach der auch das Gerät selbst regelt (`env`, sonst der eigene Fühler `home`). Einen Sensor nur dann auswählen, wenn derselbe Wert auch an das Gerät geschickt wird. Sonst rechnen Gerät und Bedarfsregelung mit unterschiedlichen Temperaturen. |
| **Heizkurve** | Stützpunkte `Außentemperatur:Bedarf`, z. B. `-5:80, 0:75, 5:65, 10:55, 15:30` |
| **Mindest-/Höchstbedarf** | Standard 30 % / 95 %, in 5er-Schritten |
| **Boost, Taper, Guard, Verzögerungen** | Zunächst die Standardwerte lassen |

### 4. Einschalten

Bei jedem Gerät den Schalter **Bedarfsregelung** einschalten. Gesendet wird nur, solange das Gerät eingeschaltet im Modus **Heizen** läuft. Berechnet und angezeigt wird immer.

### Wie die Multi-Split-Gruppe wirkt

- Jedes Innengerät berechnet seinen Bedarf **selbst**, aus eigener Raumtemperatur und eigenem Sollwert.
- Die Außeneinheit richtet sich nach dem **höchsten Bedarf** der Innengeräte, die gerade heizen.
- Innerhalb einer Gruppe geht kein Gerät unter den **höchsten Mindestbedarf** der gerade heizenden Geräte der Gruppe (ausgeschaltete zählen nicht) (Attribut `group_floor` des Sensors *Berechneter Bedarf*). So drosselt ein Gerät mit wenig Bedarf die Außeneinheit nicht, während ein anderes noch Leistung braucht.
- **Ausgeschaltete Geräte** einer Gruppe (mit aktiver Bedarfssteuerung) übernehmen den Bedarf der heizenden Geräte, denn die Außeneinheit berücksichtigt auch den am ausgeschalteten Innengerät eingestellten Bedarf.

### Später ändern

Ändert sich die IP-Adresse oder die Topic-Konfiguration auf dem Gerät: Integration → ⋮ → **Neu konfigurieren**.

## Dashboard

Blueprints gibt es in Home Assistant nur für Automationen, Skripte und Template-Entitäten, nicht für Dashboards. Stattdessen liegt eine **Vorlage** bei: [`dashboards/klima.yaml`](dashboards/klima.yaml).

Inhalt:
- **Außengerät (Multi-Split):** Tabelle aller Innengeräte mit Betrieb, berechnetem Bedarf und Bedarf am Gerät; markiert das Gerät, dessen Wert am Außengerät wirksam ist
- **Eine Spalte pro Innengerät:** Klima-Steuerung, Bedarf am Gerät, Leistung, berechneter Bedarf, Guard, Temperaturen, Schalter und Berechnung (Basis, Boost, Taper, Gruppen-Minimum)
- **Verläufe über 24 Stunden:** Bedarf, Leistungsaufnahme, Temperaturen
- **Zweite Ansicht „Einstellungen“:** pro Innengerät die Kennlinien und alle Einstellungen der Bedarfsregelung, mit kurzer Erklärung

### Kennlinien

Die Integration zeichnet pro Gerät ein Bild mit zwei Diagrammen:

1. **Bedarf über Außentemperatur:** Heizkurve und je eine Linie pro Boost-Stufe, Mindest- und Höchstbedarf, aktueller Arbeitspunkt
2. **Boost, Taper und Guard** (Ist- gegen Sollwert): links vom Sollwert die Boost-Stufen, rechts die lineare Absenkung (Taper) bis zur Guard-Schwelle. Ab dort ist der Bereich grau: der Guard ist an, `heatback` steht auf dem Guard-Wert und das Gerät pausiert, deshalb gibt es dort keine Linie. Die Klammer „Hysterese“ zeigt, dass der Guard erst wieder ausgeht, wenn der Raum auf den Sollwert abgekühlt ist. Das verhindert kurze Kompressorstarts bei 0,1 °C Abweichung.

Jede Linie wird mit derselben Funktion berechnet, mit der geregelt wird, inklusive Grenzen und Multi-Split-Untergrenze. Durchgezogen ist der berechnete Bedarf, gestrichelt der tatsächlich gesendete Wert in 5er-Schritten. Das Bild wird neu gezeichnet, wenn sich Einstellungen oder Arbeitspunkt ändern. Es ist ein Bild (SVG) mit dunklem Hintergrund; Werte per Mauszeiger ablesen geht nicht.

### Vorlage einsetzen

1. Die Namen deiner Entitäten heraussuchen: **Einstellungen** → **Geräte & Dienste** → **Entitäten**
   - **geraet**: Name der Entitäten dieser Integration. Aus `switch.daikinwohnzimmer_bedarfsregelung` wird `daikinwohnzimmer`.
   - **firmware**: Name der Entitäten der Faikout-Firmware. Aus `climate.daikin_wohnzimmer_mqtt_hvac` wird `daikin_wohnzimmer`.
2. Den Inhalt von [`dashboards/klima.yaml`](dashboards/klima.yaml) in einen Texteditor kopieren und per **Suchen & Ersetzen** ändern:
   - `RAUM1`, `RAUM2`, `RAUM3` → Überschriften, z. B. `Wohnzimmer`
   - `geraet1`, `geraet2`, `geraet3` → Namen aus Schritt 1 (diese Integration)
   - `firmware1`, `firmware2`, `firmware3` → Namen aus Schritt 1 (Firmware)

   Bei weniger als drei Geräten den Abschnitt `RAUM3` und seine Zeilen in der Tabelle und den Verläufen löschen.
3. **Einstellungen** → **Dashboards** → **Dashboard hinzufügen** → **Neues Dashboard von Grund auf**, z. B. „Klima“.
4. Das Dashboard öffnen → **Stift** → **⋮** → **Raw-Konfigurationseditor** → alles ersetzen → **Speichern**.

Die Vorlage gilt für eine **deutschsprachige** Home-Assistant-Instanz. Home Assistant bildet die Entitäts-IDs in der Sprache der Instanz.

### Alternativ: Dashboard erzeugen

Mit Python lässt sich das Dashboard direkt für die eigenen Geräte erzeugen, auch für mehr als drei Geräte oder eine englischsprachige Instanz:

```bash
pip install pyyaml
python3 tools/make_dashboard.py --lang de \
  --room "Wohnzimmer:daikinwohnzimmer:daikin_wohnzimmer" \
  --room "Schlafzimmer:daikinschlafzimmer:daikin_schlafzimmer" > klima.yaml
```

Format: `--room "Überschrift:geraet:firmware"`.

## Entwicklung

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
pytest
```

- `custom_components/faikout_ac/demand.py`: Regellogik ohne Home-Assistant-Abhängigkeit
- `custom_components/faikout_ac/discovery.py`: HTML-Auswertung und MQTT-Topics
- `custom_components/faikout_ac/controller.py`: Laufzeit pro Gerät (MQTT, Trigger, Senden)
- `custom_components/faikout_ac/chart.py`: Kennlinien als SVG, ohne Home-Assistant-Abhängigkeit
- `tools/make_dashboard.py`: erzeugt das Dashboard bzw. die Vorlage `dashboards/klima.yaml`
- `iobroker/`: der ursprüngliche ioBroker-Adapter als Referenz

## Lizenz

MIT, siehe [LICENSE](LICENSE).
