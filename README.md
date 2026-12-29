# HA Auto

Fahrtenbuch, Laden und Reichweite für dein E-Auto, speziell bei geringer Reichweite – als Integration für Home Assistant mit eigener Web-App.

> ⚠️ **Hinweis:** Diese Integration ist ein privates Hobbyprojekt und wurde zum großen Teil **mit KI geschrieben**.
> Sie wird **ohne Support** und ohne Gewähr veröffentlicht. Nutzung auf eigenes Risiko – insbesondere ersetzt das
> Fahrtenbuch keine steuerliche Beratung. Fehlermeldungen und Verbesserungen sind willkommen, eine Antwort ist aber nicht garantiert.

## So sieht es aus

| Fahrten | Laden | Verbrauch | Fahrzeug | Einstellungen |
|:---:|:---:|:---:|:---:|:---:|
| <img src="docs/screenshots/fahrten.jpg" width="170" alt="Fahrtenbuch"> | <img src="docs/screenshots/laden.jpg" width="170" alt="Ladevorgänge"> | <img src="docs/screenshots/verbrauch.jpg" width="170" alt="Verbrauch und Kosten"> | <img src="docs/screenshots/fahrzeug.jpg" width="170" alt="Fahrzeugdaten"> | <img src="docs/screenshots/einstellungen.jpg" width="170" alt="Einstellungsseite"> |

<sub>Mit Beispieldaten erstellt.</sub>

## Was HA Auto macht

- **Fahrtenbuch automatisch:** Eine Fahrt beginnt, wenn sich das Handy mit Android Auto verbindet, und endet 3 Minuten nach dem Trennen.
  Start- und Zieladresse, Kilometerstand, Strecke (GPS) und geschätzte Stromkosten landen als CSV im Medienordner (`/media/fahrtenbuch_*.csv`).
- **Fahrtarten:** z. B. Dienst, Pendel, Privat – frei anlegbar. Zuordnung per Schalter (auch in Android Auto), automatisch nach Zonen
  und Uhrzeit oder fest nach Handy/Fahrer. Für jede Fahrtart legt HA Auto einen Schalter `switch.ha_auto_fahrtart_<name>` an.
- **Plausibilitätsprüfung:** Nach jeder Fahrt und nachts prüft HA Auto die Einträge (Lücken, Adressen, Überschneidungen) und korrigiert,
  was sich aus dem Verlauf eindeutig ableiten lässt. Vorher wird immer eine Sicherung (`.bak`) angelegt.
- **Mail-Versand:** Fahrtenbücher als CSV oder Excel (.xlsx) per Mail – nach jeder Fahrt, täglich, wöchentlich, monatlich oder jährlich.
- **Web-App** unter `https://<dein-ha>/ha_auto/`: Fahrten (mit Filter und Export), Laden, Verbrauch, Reichweite mit Ladesäulen-Karte,
  Routenplanung mit Ladestopps, Fahrzeugdaten und eine Einstellungsseite. Bei den Ladesäulen wird der jeweils güstigste Tarif oben angezeigt und nach unten hin teurer. Beim Adhoc-Laden berechnet die Integration automatisch den umgerechneten Preis pro KwH auf die voraussichtliche Ladekapazität am Ankunftsort/Ladesäule (Anschlussgebühren werden umgelegt).
- **Ladetarife:** Liste gängiger Ladekarten (Stand siehe `tarife.json`), eigene Tarife ergänzbar, Strompreis zu Hause einstellbar.
- **Android-App mit Android Auto:** Akku, Reichweite, Ladesäulen in der Nähe, Route mit Ladestopps und Auswahl der Fahrtart direkt im Auto.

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

Den Ordner `custom_components/ha_auto` nach `/config/custom_components/` kopieren, neu starten und die Integration hinzufügen.

## Einrichtung

Nach dem Hinzufügen die Web-App öffnen (`/ha_auto/`), mit dem HA-Konto anmelden und im Profilmenü **⚙️ Einstellungen** wählen.
HA Auto schlägt dort erkannte Autos und Handys vor. Einzustellen sind:

1. **Fahrzeug & Handy** – die Entitäten des Autos und des Handys.
2. **Ladetarife & Strompreise** – deine Ladekarten und der Strompreis zu Hause.
3. **Fahrtarten** – Name, optional ein eigener Schalter, Zonenpaar und Zeitfenster für die automatische Zuordnung.
4. **Fahrer & Handys** – mehrere Fahrer möglich; jedes Handy kann einer Fahrtart fest zugeordnet werden.
5. **Mail-Versand** – welche Fahrtenbücher in welchem Intervall und Format an welches Mail-Konto gehen.

Dieselben Punkte gibt es auch unter **Geräte & Dienste → HA Auto → Konfigurieren**.

**Probelauf:** Wer das Fahrtenbuch bisher mit eigenen Automationen führt, kann die Option `fahrtenbuch_schatten` einschalten.
HA Auto schreibt dann nur nach `/media/auto_schatten/` und lässt sich mit dem Dienst `ha_auto.fahrtenbuch_vergleichen`
gegen die bisherigen Dateien prüfen.

## Android-App (mit Android Auto)

Die App ist eine Hülle um die Web-App und bringt eine eigene Ansicht für Android Auto mit.
Sie ist **nicht im Play Store**; die Datei liegt im Ordner [`apk/`](apk/) (aktuell `HA-Auto-1.1.0.apk`).

### Auf dem Handy installieren

1. `HA-Auto-1.1.0.apk` auf dem Handy herunterladen (auf GitHub die Datei öffnen → **Download raw file**).
2. Die Datei öffnen und die Installation erlauben („Unbekannte Apps installieren“ für den Browser bzw. Dateimanager).
3. HA Auto starten und die **Adresse deines Home Assistant** eingeben, z. B. `https://abc123.ui.nabu.casa`
   oder `http://192.168.1.20:8123`. Danach mit dem HA-Konto anmelden (auch mit Zwei-Faktor-Code).
   `http://` nur im eigenen Netz verwenden – unterwegs bitte eine `https://`-Adresse (z. B. Nabu Casa, Tailscale).
4. Die Adresse lässt sich später im Profilmenü der App unter **🌐 Server-Adresse ändern** wechseln.

So installiert läuft die App auf dem Handy – **in Android Auto erscheint sie aber noch nicht**.

### Für Android Auto freischalten (mit UnknownAuto)

Android Auto zeigt Apps dieser Art nur an, wenn sie „aus Google Play“ installiert wurden. Weder „Unbekannte Quellen“
in den Android-Auto-Entwickleroptionen noch eine normale Installation reichen dafür. Das freie Werkzeug
[UnknownAuto](https://github.com/GitMag/UnknownAuto) (MIT-Lizenz) installiert die APK so, dass Android Auto sie annimmt.
Es braucht dafür [Shizuku](https://shizuku.rikka.app/). Voraussetzung: Android 11 oder neuer und WLAN.

**Einmalig einrichten**

1. `UnknownAuto-….apk` aus den [Releases von UnknownAuto](https://github.com/GitMag/UnknownAuto/releases/latest) laden und installieren.
2. **Shizuku** installieren (aus UnknownAuto heraus oder über Google Play).
3. Entwickleroptionen des Handys einschalten: *Einstellungen → Telefoninfo → Softwareinformationen → 7× auf „Buildnummer“ tippen*
   (Menünamen je nach Hersteller etwas anders).
4. In **Shizuku** unter „Kabelloses Debugging“ auf **Kopplung** tippen.
5. In den **Entwickleroptionen** „Kabelloses Debugging“ öffnen, einschalten und **„Gerät mit Kopplungscode koppeln“** wählen.
   Den Dialog offen lassen.
6. Den sechsstelligen Code in die **Benachrichtigung von Shizuku** eintippen → „Kopplung erfolgreich“.
7. In Shizuku auf **Starten** tippen. Shizuku zeigt danach „läuft“.

**HA Auto installieren**

1. **UnknownAuto** öffnen → **Load APK…** → `HA-Auto-1.1.0.apk` wählen. Name, Paket und Version werden angezeigt.
2. **Install** antippen und die Rückfrage des Systems bestätigen. Bei der ersten Installation fragt Shizuku nach der
   Berechtigung → **„Immer erlauben“**. Fragt Play Protect nach einem Scan: *Weitere Details → Ohne Scan installieren*.
3. UnknownAuto zeigt danach ✔ **„Android Auto will accept it“**.
4. HA Auto einmal auf dem Handy öffnen und anmelden (die Android-Auto-Ansicht nutzt diese Anmeldung).
5. Im Auto bzw. in den Android-Auto-Einstellungen am Handy unter **„Launcher anpassen“** HA Auto einschalten.

**Wichtig:** Auch jedes **Update** der APK muss wieder über UnknownAuto installiert werden, sonst verschwindet HA Auto aus
Android Auto. Nach einem Neustart des Handys „Kabelloses Debugging“ wieder einschalten und in Shizuku **Starten** tippen
(kein neuer Code nötig).

### Selbst bauen

Quellcode im Ordner [`android/`](android/) (Gradle 8.14, Android Gradle Plugin 8.7.3, Java 17). Für eine signierte
Release-APK eine Datei `android/keystore.properties` mit `storeFile`, `storePassword`, `keyAlias` und `keyPassword` anlegen
(wird nicht eingecheckt), dann `gradle assembleRelease`.

## Dienste (Auswahl)

| Dienst | Zweck |
|---|---|
| `ha_auto.fahrtenbuch_pruefen` | Plausibilitätsprüfung für die letzten Tage (optional nur anzeigen) |
| `ha_auto.mail_testen` | Mails probeweise erzeugen, ohne zu senden |
| `ha_auto.fahrtenbuch_sicherung_zurueck` | Fahrtenbuch aus der letzten Sicherung wiederherstellen |

## Datenquellen

Ladesäulen und Belegung: [MobiData BW](https://www.mobidata-bw.de/) (Open Data), für die Niederlande [NDW](https://opendata.ndw.nu/).
Karten, Adresssuche und Routen: [OpenStreetMap](https://www.openstreetmap.org/copyright) (Nominatim, Photon, Overpass, Valhalla).
Bitte die Nutzungsbedingungen dieser Dienste beachten; HA Auto fragt sie nur bei Bedarf und zwischengespeichert ab.

## Bekannte Einschränkungen

- Oberfläche nur auf Deutsch.
- Die Ladeplanung rechnet mit AC-Laden bis 22 kW.
- Lernwerte für Verbrauch je Temperatur nutzt HA Auto, wenn Sensoren `sensor.ha_auto_verbrauch` / `sensor.ha_auto_ladevorgaenge`
  vorhanden sind; sonst gelten feste Ersatzwerte.
- Die Android-App gibt es nur für Android (kein iPhone/CarPlay).

## Lizenz

[PolyForm Noncommercial 1.0.0](LICENSE.md) – Nutzung, Änderung und Weitergabe sind für **nicht-kommerzielle Zwecke** erlaubt
(privat, Vereine, gemeinnützige Organisationen, Bildung). **Jede kommerzielle Nutzung ist untersagt**, z. B. Verkauf, Einbau in
kostenpflichtige Produkte oder Dienste. Wer HA Auto weitergibt, muss die Lizenz und den Hinweis `Required Notice` mitgeben.

Bis zum 29.12.2026, 23:25 Uhr stand ein früher Stand kurzzeitig unter der MIT-Lizenz; ab diesem Zeitpunkt gilt nur noch PolyForm Noncommercial.

„Home Assistant“ ist eine Marke der Open Home Foundation; dieses Projekt ist kein offizielles Projekt.
