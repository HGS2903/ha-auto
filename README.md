<img src="docs/logo.png" alt="HA Auto" width="96" align="right">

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
- **Scheinverbindungen:** Verbindet sich das Handy mit Android Auto, ohne dass das Auto bewegt wird (z. B. beim Einladen von
  Einkäufen), entsteht keine Fahrt. Bereits eingetragene Scheinfahrten (0 km, kaum GPS-Strecke, Handy blieb am Auto)
  entfernt die Prüfung; die Adresse, an der das Auto dabei stand, korrigiert das Ziel der Fahrt davor. Das Ziel einer Fahrt
  wird beim Trennen von Android Auto gemerkt, nicht erst 3 Minuten später, wenn man schon zu Fuß unterwegs ist.
  Außerdem prüft sie den Akkustand je Fahrt: Ohne Laden dazwischen kann der Akku zu Beginn einer Fahrt nicht höher sein als am
  Ende der Fahrt davor (Ausnahme: Temperaturanstieg um mindestens 10 °C). Springt die Auto-Cloud im Stand nach oben
  (z. B. 89 % → 100 % ohne Stecker), wird der Akku-Beginn berichtigt und der Verbrauch neu gerechnet.
- **Mail-Versand:** Fahrtenbücher als CSV oder Excel (.xlsx) per Mail – nach jeder Fahrt, täglich, wöchentlich, monatlich oder jährlich.
- **Web-App** unter `https://<dein-ha>/ha_auto/`: Fahrten (mit Filter und Export), Laden, Verbrauch, Reichweite mit Ladesäulen-Karte,
  Routenplanung mit Ladestopps, Fahrzeugdaten und eine Einstellungsseite. Bei den Ladesäulen wird der jeweils günstigste Tarif oben angezeigt und nach unten hin teurer. Beim Adhoc-Laden berechnet die Integration automatisch den umgerechneten Preis pro KwH auf die voraussichtliche Ladekapazität am Ankunftsort/Ladesäule (Anschlussgebühren werden umgelegt).
- **Ladetarife:** Liste gängiger Ladekarten (Stand siehe `tarife.json`) zum Ankreuzen, eigene Tarife ergänzbar, Strompreis zu Hause einstellbar.
- **Temperatur am Auto:** Der Sensor `sensor.ha_auto_temperatur_am_auto` liefert die Außentemperatur am Standort des Autos.
  Meldet das Auto selbst eine plausible Außentemperatur, gilt diese; fehlt sie oder weicht sie um mehr als 8 °C ab, gilt der
  Wetterdienst [Open-Meteo](https://open-meteo.com/) am Standort des Autos (alle 30 Min. und sofort, wenn das Auto mehr als 3 km
  weiter steht). Eine starke Abweichung wird in Home Assistant gemeldet. Reichweite, Ladewächter und Fahrtenbuch rechnen damit.
- **Eigene Kartenpreise je Betreiber:** Was die App deines Ladekarten-Anbieters an einer Säule anzeigt (z. B. Vattenfall an
  Mark-E-Säulen), lässt sich im Säulen-Fenster der Karte (✏️ *Kartenpreise eintragen*) oder in den Einstellungen eintragen. Der Preis gilt
  für alle Säulen dieses Betreibers und geht allen anderen Angaben vor; Einträge älter als 3 Monate werden als „bitte prüfen“ markiert.
  Kartenpreise je Säule sind nicht als offene Daten verfügbar – ohne Eintrag zeigt HA Auto den Listenpreis aus `tarife.json`.
- **Ladepunkt-Nummern (EVSE-IDs):** Mit Mobilithek-Daten zeigt das Säulen-Fenster jeden Ladepunkt mit Nummer und Status
  (z. B. `DE*AEG*E00041*001 · frei`). Über 🔎 *Ladepunkt-Nr.* lässt sich eine Säule per Nummer von der Säule oder einer Rechnung finden.
  Der Betreiber-Code am Anfang der Nummer (z. B. `DE*AEG`) kann in `tarife.json` zur eindeutigen Preis-Zuordnung genutzt werden.
- **Community-Kartenpreise:** Eingetragene Preise lassen sich mit anderen HA-Auto-Nutzern teilen (🌍 *teilen*). Die Meldung geht
  **ohne GitHub-Konto** über eine kleine Meldestelle (Cloudflare Worker, Code in [`cloudflare/`](cloudflare/)) als Eintrag in dieses
  Repository. Alternativ geht es auch direkt über das [Formular auf GitHub](https://github.com/HGS2903/ha-auto/issues/new?template=kartenpreis.yml)
  (GitHub-Konto nötig). Eine automatische Prüfung übernimmt einen Preis in [`community/preise.json`](community/preise.json), sobald
  **zwei verschiedene Nutzer** denselben Wert gemeldet haben (0,20–1,50 €/kWh, höchstens ±50 % neben dem Listenpreis). HA Auto lädt
  die Datei zweimal täglich; die Preise erscheinen als „Community-Preis, gemeldet am …“. Eigene Einträge gehen vor. Abschaltbar in den
  Einstellungen.
- **Preise aus Rechnung oder Screenshot:** Über 🧾 *Rechnung oder Screenshot einlesen* (Einstellungen → Ladetarife oder Säulen-Fenster)
  liest HA Auto eine PDF-Rechnung oder ein Bildschirmfoto aus der App des Anbieters und schlägt Betreiber, Ladepunkt-Nummer, Preis,
  Startgebühr und Datum vor. Du prüfst und korrigierst die Werte, bevor du sie speicherst oder teilst.

### Mach mit: Preise aktuell halten 🙌

Preise an Ladesäulen ändern sich ständig, und offene Daten zu Ladekarten-Preisen gibt es kaum. HA Auto ist deshalb nur so aktuell,
wie seine Nutzer es machen. **Jede Meldung hilft allen anderen:**

- Du stehst an einer Säule und die App deines Anbieters (z. B. EnBW, Shell, Vattenfall, Maingau, ADAC) zeigt den Preis?
  **Kurz einen Screenshot machen** und in HA Auto über 🧾 *Rechnung oder Screenshot einlesen* teilen.
- Du hast spontan ohne Ladekarte bezahlt? **Die Ad-hoc-Rechnung (PDF) einlesen und teilen.** Das ist die zuverlässigste Quelle.
- Du siehst in HA Auto einen veralteten Preis (Hinweis „bitte prüfen“)? **Einfach den aktuellen melden.**

Das dauert keine Minute und braucht kein GitHub-Konto. Je mehr mitmachen, desto schneller wird ein Preis bestätigt
(zwei gleiche Meldungen genügen) und desto genauer rechnen Karte, Routenplanung und Ladewächter für alle.

### Datenschutz beim Melden

- **Die Rechnung bzw. der Screenshot verlässt dein Gerät nicht.** Der Text wird direkt im Browser erkannt (pdf.js bzw. Tesseract,
  geladen von cdn.jsdelivr.net) und nirgends hochgeladen.
- **Übermittelt werden nur diese Angaben**, und erst wenn du auf 🌍 *teilen* tippst: Ladekarte bzw. „Ad-hoc“, Betreiber der Säule,
  Ladepunkt-Nummer (EVSE-ID), Preis je kWh, Startgebühr, Datum und Land.
- **Nicht übermittelt** werden alle übrigen Inhalte der Rechnung, insbesondere Name, Anschrift, Kunden- und Rechnungsnummer,
  Bank- oder Kartendaten, geladene kWh, Gesamtbetrag, Uhrzeiten, Parkdauer, Fahrzeugdaten und dein Standort.
- Die Meldung ist **öffentlich** als Eintrag (Issue) in diesem Repository sichtbar. Statt eines Namens enthält sie nur einen gekürzten,
  nicht umkehrbaren Hash einer zufälligen Kennung deines Geräts, damit doppelte Meldungen erkannt werden. Die Meldestelle speichert
  selbst nichts; deine IP-Adresse wird nur gekürzt und gehasht für die Begrenzung auf 10 Meldungen pro Stunde verwendet.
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

1. **🚗 Fahrzeug & Entitäten** – die Entitäten deines Autos und deines Handys, aufgeteilt in aufklappbare Gruppen:
   - **Fahrzeugdaten** – Kilometerstand, Außentemperatur am Auto, Wetter/Temperatur als Ersatz
   - **Standort** – Standort des Autos, Fahrstrecken speichern
   - **Batterie & Laden** – Akkustand, Reichweite, Batterietemperatur, lädt gerade, Stecker, verbleibende Ladezeit,
     nutzbare kWh je Akku-Prozent und die Steckertypen deines Autos
   - **Handy-Schnittstelle** – Haupt-Handy (Standort) und Android Auto verbunden; Benachrichtigungen gehen an dieses Handy

   Zugeklappt zeigt jede Gruppe die wichtigsten aktuellen Werte (z. B. „100 % · 109 km · nicht eingesteckt“), unter jeder
   Auswahl steht der aktuelle Wert der Entität („aktuell: 59871 km · seit 15:46“). So siehst du sofort, ob die Zuordnung stimmt.
2. **⚡ Ladetarife & Strompreise** – **Meine Ladekarten** (aufklappbare Liste zum Ankreuzen), Strompreis zu Hause,
   eigene Tarife und **Eigene Kartenpreise je Betreiber** (aufklappbar, jeder Preis einzeln bearbeitbar), dazu
   🧾 *Rechnung oder Screenshot einlesen* und der Schalter für Community-Preise.
3. **🧾 Fahrtarten** – Name, optional ein eigener Schalter, Zonenpaar und Zeitfenster für die automatische Zuordnung.
4. **👤 Fahrer & Fahrtenbuch** – mehrere Fahrer möglich; jedes Handy kann einer Fahrtart fest zugeordnet werden.
5. **✉️ Mail-Versand** – welche Fahrtenbücher in welchem Intervall und Format an welches Mail-Konto gehen.

Alle aufklappbaren Zeilen tragen den Hinweis *„antippen zum Auswählen ▾“*; jede Änderung wird sofort gespeichert.
Die Grundeinstellungen gibt es zusätzlich Schritt für Schritt unter **Geräte & Dienste → HA Auto → Konfigurieren**.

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

## iPhone und Apple CarPlay

> ⚠️ **Nicht praxisgetestet:** Der iPhone-Weg ist nach den Unterlagen von Apple und Home Assistant beschrieben,
> aber bisher **nicht auf einem iPhone bzw. in CarPlay ausprobiert** worden. Rückmeldungen sind willkommen.

Eine eigene HA-Auto-App für iPhone/CarPlay gibt es nicht (CarPlay-Apps brauchen eine Freigabe von Apple, ein
kostenpflichtiges Entwicklerkonto und den App Store). Die Web-App und das automatische Fahrtenbuch funktionieren aber
auch mit dem iPhone:

### 1. Web-App auf den Home-Bildschirm

1. In **Safari** `https://<dein-ha>/ha_auto/` öffnen und mit dem HA-Konto anmelden.
2. **Teilen** (Quadrat mit Pfeil) → **Zum Home-Bildschirm** → **Hinzufügen**.

### 2. Fahrtbeginn und -ende über CarPlay (für das Fahrtenbuch)

Die iPhone-App von Home Assistant hat keinen Sensor „Android Auto verbunden“. Stattdessen schaltet ein Kurzbefehl einen
Helfer ein und aus, sobald sich das iPhone mit CarPlay verbindet bzw. trennt.

1. **Helfer anlegen:** In Home Assistant *Einstellungen → Geräte & Dienste → Helfer → Helfer erstellen → Schalter*,
   Name z. B. **CarPlay verbunden** (ergibt `input_boolean.carplay_verbunden`).
2. **Kurzbefehl „verbunden“:** In der App **Kurzbefehle** → *Automation* → **+** → **CarPlay** → *Verbindet* →
   **Sofort ausführen** → Aktion von **Home Assistant** „Aktion ausführen“ (*Perform action*) hinzufügen →
   `input_boolean.turn_on` mit Ziel `input_boolean.carplay_verbunden`.
3. **Kurzbefehl „getrennt“:** genauso mit *Trennt* und `input_boolean.turn_off`.
4. **HA Auto einstellen:** In der Web-App unter *⚙️ Einstellungen → Fahrer & Fahrtenbuch* das iPhone wählen bzw. ergänzen
   (und unter *Fahrzeug & Entitäten → Handy-Schnittstelle* als Haupt-Handy, wenn es das einzige ist):
   - Handy-Standort: `device_tracker.<iphone>`
   - Android Auto / CarPlay verbunden: `input_boolean.carplay_verbunden`
   - Adress-Sensor: `sensor.<iphone>_geocoded_location`
   
   Heißt der Helfer `…carplay…`, schlägt HA Auto ihn für erkannte iPhones automatisch vor.
5. In der Home-Assistant-App die **Standortfreigabe auf „Immer“** und **„Genauer Standort“** stellen.

Eine Fahrt beginnt, wenn sich das iPhone mit CarPlay verbindet, und endet 3 Minuten nach dem Trennen – wie bei Android Auto.
Das iPhone meldet seinen Standort im Hintergrund seltener als Android; die gefahrene Strecke (GPS) kann daher ungenauer sein.
Der Kilometerstand kommt weiterhin vom Auto.

### 3. Fahrtart in CarPlay wählen

Die offizielle Home-Assistant-App läuft selbst in CarPlay (iOS 16.4 oder neuer). Dort lassen sich die Fahrtart-Schalter
von HA Auto ablegen: In der Home-Assistant-App *Einstellungen → Companion App → CarPlay* bzw. im Dialog einer Entität
*Hinzufügen zu → CarPlay* die Schalter `switch.ha_auto_fahrtart_…` (z. B. „Dienst“) hinzufügen.

**Nicht möglich in CarPlay:** Ladesäulenliste mit Preisen, Belegung, Routenplanung und Navigation zur Säule wie in der
Android-Auto-Ansicht. Das gibt es auf dem iPhone nur in der Web-App (auf dem Handy, nicht im Auto-Display).

## Dienste (Auswahl)

| Dienst | Zweck |
|---|---|
| `ha_auto.fahrtenbuch_pruefen` | Plausibilitätsprüfung für die letzten Tage (optional nur anzeigen) |
| `ha_auto.mail_testen` | Mails probeweise erzeugen, ohne zu senden |
| `ha_auto.fahrtenbuch_sicherung_zurueck` | Fahrtenbuch aus der letzten Sicherung wiederherstellen |

## Datenquellen

Ladesäulen, Belegung und Ad-hoc-Preise kommen **nur aus amtlichen bzw. Betreiber-Quellen**:
[MobiData BW](https://www.mobidata-bw.de/) (Open Data, bundesweit, inkl. Ladesäulenregister der Bundesnetzagentur),
optional die [Mobilithek](https://mobilithek.info/) (AFIR-Daten der Betreiber, eigener Zugang und separate Integration nötig)
und für die Niederlande [NDW/DOT-NL](https://opendata.ndw.nu/). Ladesäulen aus OpenStreetMap werden nur noch im Ausland
ohne solche Daten (z. B. Belgien) angezeigt und sind dann als „Quelle: OpenStreetMap“ gekennzeichnet.
Temperatur am Standort des Autos: [Open-Meteo](https://open-meteo.com/) (frei für nicht-kommerzielle Nutzung, ohne Schlüssel).
Karten, Adresssuche und Routen: [OpenStreetMap](https://www.openstreetmap.org/copyright) (Nominatim, Photon, Valhalla).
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
