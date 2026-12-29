# HA Auto

Fahrtenbuch, Laden und Reichweite für dein E-Auto – als Integration für Home Assistant mit eigener Web-App.

> ⚠️ **Hinweis:** Diese Integration ist ein privates Hobbyprojekt und wurde zum großen Teil **mit KI (Claude) geschrieben**.
> Sie wird **ohne Support** und ohne Gewähr veröffentlicht. Nutzung auf eigenes Risiko – insbesondere ersetzt das
> Fahrtenbuch keine steuerliche Beratung. Fehlermeldungen und Verbesserungen sind willkommen, eine Antwort ist aber nicht garantiert.

## Was HA Auto macht

- **Fahrtenbuch automatisch:** Eine Fahrt beginnt, wenn sich das Handy mit Android Auto verbindet, und endet 3 Minuten nach dem Trennen.
  Start- und Zieladresse, Kilometerstand, Strecke (GPS) und geschätzte Stromkosten landen als CSV im Medienordner (`/media/fahrtenbuch_*.csv`).
- **Fahrtarten:** z. B. Dienst, Pendel, Privat – frei anlegbar. Zuordnung per Schalter (auch in Android Auto), automatisch nach Zonen
  und Uhrzeit oder fest nach Handy/Fahrer. Für jede Fahrtart legt HA Auto einen Schalter `switch.ha_auto_fahrtart_<name>` an.
- **Plausibilitätsprüfung:** Nach jeder Fahrt und nachts prüft HA Auto die Einträge (Lücken, Adressen, Überschneidungen) und korrigiert,
  was sich aus dem Verlauf eindeutig ableiten lässt. Vorher wird immer eine Sicherung (`.bak`) angelegt.
- **Mail-Versand:** Fahrtenbücher als CSV oder Excel (.xlsx) per Mail – nach jeder Fahrt, täglich, wöchentlich, monatlich oder jährlich.
- **Web-App** unter `https://<dein-ha>/twingo_app/`: Fahrten (mit Filter und Export), Laden, Verbrauch, Reichweite mit Ladesäulen-Karte,
  Routenplanung mit Ladestopps, Fahrzeugdaten und eine Einstellungsseite.
- **Ladetarife:** Liste gängiger Ladekarten (Stand siehe `tarife.json`), eigene Tarife ergänzbar, Strompreis zu Hause einstellbar.

## Voraussetzungen

- Home Assistant **2026.3 oder neuer** (ältere Versionen funktionieren, zeigen aber kein Symbol in der Integrationsliste).
- Eine Integration für dein Auto, die mindestens **Akkustand (%)**, **Reichweite**, **Kilometerstand** und möglichst den **Standort** liefert.
- Die **Home Assistant Companion App** (Android) auf dem Handy mit
  - Standort-Sensor in hoher Genauigkeit,
  - Sensor **Android Auto** (`binary_sensor.<handy>_android_auto`),
  - Sensor **Geokodierter Standort** (`sensor.<handy>_geocoded_location`).
- Optional für den Mail-Versand: die Integration **SMTP** mit einem eingerichteten Mail-Konto.

## Installation

### Über HACS (benutzerdefiniertes Repository)

1. HACS öffnen → Menü (⋮) → **Benutzerdefinierte Repositories**.
2. Repository `https://github.com/HGS2903/ha-auto`, Typ **Integration**, hinzufügen.
3. **HA Auto** suchen, herunterladen und Home Assistant neu starten.
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → HA Auto**.

### Von Hand

Den Ordner `custom_components/twingo_app` nach `/config/custom_components/` kopieren, neu starten und die Integration hinzufügen.

## Einrichtung

Nach dem Hinzufügen die Web-App öffnen (`/twingo_app/`), mit dem HA-Konto anmelden und im Profilmenü **⚙️ Einstellungen** wählen.
HA Auto schlägt dort erkannte Autos und Handys vor. Einzustellen sind:

1. **Fahrzeug & Handy** – die Entitäten des Autos und des Handys.
2. **Ladetarife & Strompreise** – deine Ladekarten und der Strompreis zu Hause.
3. **Fahrtarten** – Name, optional ein eigener Schalter, Zonenpaar und Zeitfenster für die automatische Zuordnung.
4. **Fahrer & Handys** – mehrere Fahrer möglich; jedes Handy kann einer Fahrtart fest zugeordnet werden.
5. **Mail-Versand** – welche Fahrtenbücher in welchem Intervall und Format an welches Mail-Konto gehen.

Dieselben Punkte gibt es auch unter **Geräte & Dienste → HA Auto → Konfigurieren**.

**Probelauf:** Wer das Fahrtenbuch bisher mit eigenen Automationen führt, kann die Option `fahrtenbuch_schatten` einschalten.
HA Auto schreibt dann nur nach `/media/auto_schatten/` und lässt sich mit dem Dienst `twingo_app.fahrtenbuch_vergleichen`
gegen die bisherigen Dateien prüfen.

## Dienste (Auswahl)

| Dienst | Zweck |
|---|---|
| `twingo_app.fahrtenbuch_pruefen` | Plausibilitätsprüfung für die letzten Tage (optional nur anzeigen) |
| `twingo_app.mail_testen` | Mails probeweise erzeugen, ohne zu senden |
| `twingo_app.fahrtenbuch_sicherung_zurueck` | Fahrtenbuch aus der letzten Sicherung wiederherstellen |

## Datenquellen

Ladesäulen und Belegung: [MobiData BW](https://www.mobidata-bw.de/) (Open Data), für die Niederlande [NDW](https://opendata.ndw.nu/).
Karten, Adresssuche und Routen: [OpenStreetMap](https://www.openstreetmap.org/copyright) (Nominatim, Photon, Overpass, Valhalla).
Bitte die Nutzungsbedingungen dieser Dienste beachten; HA Auto fragt sie nur bei Bedarf und zwischengespeichert ab.

## Bekannte Einschränkungen

- Oberfläche nur auf Deutsch.
- Die Ladeplanung rechnet mit AC-Laden bis 22 kW.
- Lernwerte für Verbrauch je Temperatur nutzt HA Auto, wenn Sensoren `sensor.twingo_verbrauch` / `sensor.twingo_ladevorgaenge`
  vorhanden sind; sonst gelten feste Ersatzwerte.
- Der technische Name der Integration ist `twingo_app` (historisch); das ändert sich ggf. in einer späteren Version.

## Lizenz

MIT – siehe [LICENSE](LICENSE). „Home Assistant“ ist eine Marke der Open Home Foundation; dieses Projekt ist kein offizielles Projekt.
