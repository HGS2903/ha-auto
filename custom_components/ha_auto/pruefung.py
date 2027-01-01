"""HA Auto – Plausibilitätsprüfung der Fahrtenbücher.

Läuft zwei Minuten nach jeder eingetragenen Fahrt und jede Nacht um 03:17 und prüft die Fahrten der letzten Tage:

1. Steht das Auto zwischen zwei Fahrten (km-Stand gleich), muss die Abfahrt der zweiten Fahrt die Ankunft der ersten sein.
   Welche Adresse stimmt, zeigt der Verlauf: Der Standort des Autos (Renault) wird mit den Handy-Positionen verglichen.
   Es gilt die Adresse, die das Handy am längsten meldete, während es höchstens 100 m neben dem Auto war.
2. Fehlen zwischen zwei Fahrten Kilometer, sucht sie im Verlauf nach Android-Auto-Verbindungen mit Bewegung und trägt
   die fehlenden Fahrten ins Privat-Buch nach (km anteilig nach GPS-Strecke, Vermerk „bitte prüfen“).
3. Distanz ≠ Ankunft − Abfahrt wird berichtigt; überlappende Zeiten, Ende vor Beginn, sinkende km-Stände werden gemeldet.
4. Akkustand (fahrten_akku.csv): Ohne Laden dazwischen kann der Akku zu Beginn einer Fahrt nicht höher sein als am Ende
   der Fahrt davor. Meldet die Auto-Cloud im Stand einen Sprung nach oben (z. B. 89 % → 100 % ohne Stecker), wird der
   Akku-Beginn auf das Ende der Fahrt davor gesetzt, kWh und Verbrauch neu gerechnet und die Kosten neu berechnet.
   Als Laden gilt: „lädt“ oder „Stecker“ war an, oder ladevorgaenge.csv hat dazwischen eine Ladung.
   Ausnahme: Ist die Temperatur dazwischen um mindestens TEMP_SPRUNG °C gestiegen (warmer Akku zeigt mehr an),
   wird nichts geändert, nur gemeldet.
   Läuft zusätzlich 40 Min. nach jeder Fahrt (wenn die Akku-Messung der Fahrt vorliegt).

Jede Änderung: Sicherung <datei>.bak-JJJJMMTT-HHMMSS, Vermerk in der Notiz, Handy-Nachricht mit Zusammenfassung.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import statistics
import time
from datetime import datetime, timedelta

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from . import konfig

_LOGGER = logging.getLogger(__name__)
KOPF = "Datum;Start;Ende;Abfahrt;Ziel;Kat.;Kilometerstand Abfahrt;Kilometerstand Ankunft;Distanz;Notiz;Kosten"
NAH_M = 100            # Handy höchstens so weit vom geparkten Auto
MIN_PARK_S = 300       # so lange muss eine Adresse neben dem Auto gemeldet worden sein
LUECKE_KM = 2          # fehlende km ab hier gelten als Lücke
AA_PAUSE_S = 180
SCHEIN_GPS_KM = 0.3    # Scheinfahrt: höchstens so viel GPS-Strecke …
SCHEIN_M = 250         # … und das Handy höchstens so weit vom Startpunkt (Einkäufe einladen, Handy im Auto ohne Fahrt)
SCHEIN_MAX_MIN = 20    # … und höchstens so lange verbunden
AKKU_CSV = "fahrten_akku.csv"
LADE_CSV = "ladevorgaenge.csv"
AKKU_TOLERANZ = 1      # % – Rundung der Auto-Cloud
NACH_MESSUNG_S = 40 * 60
TEMP_SPRUNG = 10       # °C – erst ab so einem Temperaturanstieg kann der angezeigte Akkustand im Stand steigen


def _norm(adr: str) -> str:
    return (adr or "").lower().replace(", deutschland", "").replace(" ", "").strip()


def _gps_aus_notiz(notiz: str) -> float | None:
    m = re.search(r"GPS (\d+(?:[.,]\d+)?) km", notiz or "")
    return float(m.group(1).replace(",", ".")) if m else None


def _zahl(t) -> float | None:
    try:
        return float(str(t).replace(",", "."))
    except (TypeError, ValueError):
        return None


class Fahrt:
    """Eine Zeile eines Fahrtenbuchs."""

    def __init__(self, datei: str, nr: int, felder: list[str]) -> None:
        self.datei, self.nr = datei, nr
        self.geaendert = False
        self.loeschen = False
        if len(felder) > 11:      # Notiz mit „;“ hat die Spalten verschoben: Notizteile wieder zusammenfügen
            felder = felder[:9] + [" · ".join(x.strip() for x in felder[9:-1] if x.strip())] + [felder[-1]]
            self.geaendert = True
        self.f = (felder + [""] * 11)[:11]
        tz = dt_util.get_default_time_zone()
        s = datetime.strptime(f"{self.f[0]} {self.f[1]}", "%d.%m.%Y %H:%M").replace(tzinfo=tz)
        e = datetime.strptime(f"{self.f[0]} {self.f[2]}", "%d.%m.%Y %H:%M").replace(tzinfo=tz)
        if e < s:
            e += timedelta(days=1)
        self.start, self.ende = s, e

    @property
    def km_ab(self):
        return _zahl(self.f[6])

    @property
    def km_an(self):
        return _zahl(self.f[7])

    def setzen(self, i: int, wert: str, vermerk: str) -> None:
        self.f[i] = wert.replace(";", ",")
        notiz = self.f[9]
        self.f[9] = (notiz + " · " if notiz else "") + vermerk.replace(";", ",")
        self.geaendert = True

    def text(self) -> str:
        return f"{self.f[0]} {self.f[1]}"


class Pruefung:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, 1, "ha_auto_pruefung")
        self.gemeldet: list[str] = []
        self._abmelden: list = []
        self._timer = None
        self._timer2 = None

    async def starten(self) -> None:
        self.stoppen()
        self.gemeldet = (await self.store.async_load() or {}).get("gemeldet", [])
        self._abmelden = [
            self.hass.bus.async_listen("fahrtenbuch_fahrt_eingetragen", self._nach_fahrt),
            async_track_time_change(self.hass, self._nachts, hour=3, minute=17, second=0),
        ]

    def stoppen(self) -> None:
        for ab in self._abmelden:
            ab()
        self._abmelden = []
        for t in ("_timer", "_timer2"):
            if getattr(self, t):
                getattr(self, t)()
                setattr(self, t, None)

    @callback
    def _nach_fahrt(self, _event: Event) -> None:
        if self._timer:
            self._timer()
        self._timer = async_call_later(self.hass, 120, self._nach_fahrt_cb)
        if self._timer2:
            self._timer2()
        self._timer2 = async_call_later(self.hass, NACH_MESSUNG_S, self._nach_messung_cb)

    async def _nach_messung_cb(self, _jetzt) -> None:
        self._timer2 = None
        await self.pruefen(tage=3)

    async def _nach_fahrt_cb(self, _jetzt) -> None:
        self._timer = None
        await self.pruefen(tage=3)

    async def _nachts(self, _jetzt) -> None:
        await self.pruefen(tage=14)

    # ------------------------------------------------------------------ Dateien
    def _ordner(self) -> str:
        from . import _media  # noqa: PLC0415
        return _media(self.hass)

    def _lesen(self, seit: datetime) -> tuple[dict, list[Fahrt]]:
        dateien, fahrten = {}, []
        for b in konfig.alle_buecher():
            p = os.path.join(self._ordner(), b["datei"])
            if not os.path.isfile(p):
                continue
            with open(p, encoding="utf-8") as d:
                zeilen = d.read().split("\n")
            dateien[b["datei"]] = zeilen
            for nr, z in enumerate(zeilen):
                t = z.split(";")
                if len(t) < 9 or not t[0][:2].isdigit() or len(t[1]) != 5 or len(t[2]) != 5:
                    continue
                try:
                    f = Fahrt(b["datei"], nr, t)
                except ValueError:
                    continue
                if f.ende >= seit:
                    fahrten.append(f)
        fahrten.sort(key=lambda f: f.start)
        return dateien, fahrten

    def _schreiben(self, dateien: dict, fahrten: list[Fahrt], neue: list[tuple[str, Fahrt]]) -> list[str]:
        geaendert = sorted({f.datei for f in fahrten if f.geaendert} | {d for d, _ in neue})
        stempel = dt_util.now().strftime("%Y%m%d-%H%M%S")
        for datei in geaendert:
            p = os.path.join(self._ordner(), datei)
            # erneut lesen: in der Zwischenzeit angehängte Zeilen nicht verlieren
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as d:
                    zeilen = d.read().split("\n")
                shutil.copy2(p, p + ".bak-" + stempel)
            else:
                zeilen = [KOPF, ""]
            alt = dateien.get(datei, [])
            weg = set()
            for f in fahrten:
                if f.datei == datei and f.geaendert and f.nr < len(zeilen) and f.nr < len(alt) and zeilen[f.nr] == alt[f.nr]:
                    if f.loeschen:
                        weg.add(f.nr)
                    else:
                        zeilen[f.nr] = ";".join(f.f)
            if weg:
                zeilen = [z for i, z in enumerate(zeilen) if i not in weg]
            for d, f in neue:
                if d != datei:
                    continue
                zeile, pos = ";".join(f.f), len(zeilen)
                for i, z in enumerate(zeilen[1:], 1):          # chronologisch einsortieren
                    t = z.split(";")
                    try:
                        if datetime.strptime(f"{t[0]} {t[1]}", "%d.%m.%Y %H:%M") > f.start.replace(tzinfo=None):
                            pos = i
                            break
                    except (ValueError, IndexError):
                        continue
                if pos == len(zeilen) and zeilen and zeilen[-1] == "":
                    pos -= 1
                zeilen.insert(pos, zeile)
            with open(p, "w", encoding="utf-8") as d:
                d.write("\n".join(zeilen))
        return geaendert

    # ------------------------------------------------------------------ Verlauf
    def _verlauf(self, eid: str, s: datetime, e: datetime, attribute: bool) -> list:
        from homeassistant.components.recorder import history  # noqa: PLC0415
        return history.state_changes_during_period(self.hass, dt_util.as_utc(s), dt_util.as_utc(e), entity_id=eid,
                                                   include_start_time_state=True, no_attributes=not attribute).get(eid, [])

    def _parkadresse(self, fahrer: dict, s: datetime, e: datetime) -> str | None:
        """Adresse, die das Handy am längsten meldete, während es neben dem geparkten Auto war."""
        if (e - s).total_seconds() < MIN_PARK_S:
            return None
        auto = [z for z in self._verlauf(konfig.e("standort"), s, e, True) if z.attributes.get("latitude")]
        if not auto:
            return None
        alat = statistics.median(float(z.attributes["latitude"]) for z in auto)
        alon = statistics.median(float(z.attributes["longitude"]) for z in auto)
        handy = self._verlauf(fahrer.get("handy") or konfig.e("handy"), s, e, True)
        adressen = self._verlauf(fahrer.get("adresse") or "", s, e, False) if fahrer.get("adresse") else []
        if not handy or not adressen:
            return None

        def nah(ts: float) -> bool:
            p = None
            for z in handy:
                if z.last_updated.timestamp() <= ts:
                    p = z
                else:
                    break
            if not p or p.attributes.get("latitude") is None:
                return False
            try:
                if float(p.attributes.get("gps_accuracy", 999)) > NAH_M:
                    return False
                return (distance(alat, alon, float(p.attributes["latitude"]), float(p.attributes["longitude"])) or 1e9) <= NAH_M
            except (TypeError, ValueError):
                return False

        dauer: dict[str, float] = {}
        ende_ts = e.timestamp()
        for i, z in enumerate(adressen):
            if z.state in ("unknown", "unavailable", ""):
                continue
            a = max(z.last_changed.timestamp(), s.timestamp())
            b = min(adressen[i + 1].last_changed.timestamp() if i + 1 < len(adressen) else ende_ts, ende_ts)
            t = a
            while t < b:                               # minütlich prüfen, ob das Handy neben dem Auto war
                schritt = min(60, b - t)
                if nah(t + schritt / 2):
                    dauer[z.state] = dauer.get(z.state, 0) + schritt
                t += schritt
        if not dauer:
            return None
        adr, sek = max(dauer.items(), key=lambda kv: kv[1])
        return adr if sek >= MIN_PARK_S else None

    def _bewegung_m(self, fahrer: dict, s: datetime, e: datetime) -> float | None:
        """Größter Abstand des Handys vom ersten Punkt zwischen s und e (None = zu wenig Daten)."""
        handy = self._verlauf(fahrer.get("handy") or konfig.e("handy"), s - timedelta(seconds=60), e + timedelta(seconds=60), True)
        pk = []
        for z in handy:
            try:
                if float(z.attributes.get("gps_accuracy", 999)) <= 100 and z.attributes.get("latitude") is not None:
                    pk.append((float(z.attributes["latitude"]), float(z.attributes["longitude"])))
            except (TypeError, ValueError):
                continue
        if len(pk) < 2:
            return None
        return max((distance(pk[0][0], pk[0][1], p[0], p[1]) or 0) for p in pk[1:])

    def _fehlende_fahrten(self, fahrer: dict, s: datetime, e: datetime) -> list[dict]:
        """AA-Verbindungen mit Bewegung zwischen zwei Fahrten: [{start, ende, gps_km, von, nach}]."""
        from .routen import _ausduennen, _km, _ordnen, _punkt  # noqa: PLC0415
        aa = self._verlauf(fahrer.get("android_auto") or konfig.e("android_auto"), s, e, False)
        an = []
        for i, z in enumerate(aa):
            if z.state != "on":
                continue
            a = max(z.last_changed.timestamp(), s.timestamp())
            b = min(aa[i + 1].last_changed.timestamp() if i + 1 < len(aa) else e.timestamp(), e.timestamp())
            if an and a - an[-1][1] < AA_PAUSE_S:
                an[-1][1] = b
            elif b - a >= 120:
                an.append([a, b])
        if not an:
            return []
        handy = self._verlauf(fahrer.get("handy") or konfig.e("handy"), s, e, True)
        adressen = self._verlauf(fahrer.get("adresse") or "", s, e, False) if fahrer.get("adresse") else []

        def adresse(ts: float) -> str:
            t = ""
            for z in adressen:
                if z.last_changed.timestamp() <= ts + 30 and z.state not in ("unknown", "unavailable"):
                    t = z.state
            return t

        aus = []
        for a, b in an:
            pk = _ausduennen(_ordnen([p for p in (_punkt(z) for z in handy) if p and a - 5 <= p[2] <= b + 5]))
            km = _km(pk) if len(pk) >= 2 else 0
            if km >= 0.5:
                aus.append({"start": a, "ende": b, "gps_km": km, "von": adresse(a), "nach": adresse(b)})
        return aus

    # ------------------------------------------------------------------ Prüfen
    async def pruefen(self, tage: int = 14, nur_anzeigen: bool = False) -> dict:
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415
        seit = dt_util.now() - timedelta(days=tage)
        bericht = await get_instance(self.hass).async_add_executor_job(self._pruefen, seit, nur_anzeigen)
        if bericht["korrekturen"] or bericht["neue_hinweise"]:
            await self._melden(bericht)
        if not nur_anzeigen:
            self.gemeldet = (self.gemeldet + bericht["neue_hinweise"])[-200:]
            await self.store.async_save({"gemeldet": self.gemeldet})
        _LOGGER.info("HA Auto – Prüfung der Fahrtenbücher: %s", bericht)
        return bericht

    def _pruefen(self, seit: datetime, nur_anzeigen: bool) -> dict:
        dateien, fahrten = self._lesen(seit)
        fahrer = konfig.fahrer()
        korrekturen, hinweise, neue = [], [], []

        def fahrer_von(f: Fahrt) -> dict:
            for x in fahrer:
                if f"Fahrer: {x.get('name')}" in f.f[9]:
                    return x
            return fahrer[0] if fahrer else {}

        for f in fahrten:
            if f.geaendert:
                korrekturen.append(f"{f.text()}: Spalten der Notiz repariert")
        # 0. Scheinfahrten: Android Auto verbunden, ohne dass das Auto bewegt wurde (z. B. Einkäufe eingeladen)
        alle, schein = fahrten, []
        for f in fahrten:
            if f.km_ab is None or f.km_an is None or abs(f.km_an - f.km_ab) > 0.5:
                continue
            if f.ende - f.start > timedelta(minutes=SCHEIN_MAX_MIN):
                continue
            g = _gps_aus_notiz(f.f[9])
            if g is not None and g >= SCHEIN_GPS_KM:
                continue
            m = self._bewegung_m(fahrer_von(f), f.start, f.ende)
            if m is None and g is None:
                continue                              # nichts bekannt: lieber stehen lassen
            if m is not None and m > SCHEIN_M:
                continue
            f.loeschen = f.geaendert = True
            schein.append(f)
            korrekturen.append(f"{f.text()}: Scheinfahrt entfernt (Android Auto verbunden, Auto stand; {f.f[3]}, {f.datei})")
        fahrten = [f for f in fahrten if not f.loeschen]
        for f in fahrten:                                  # 3. innerhalb einer Fahrt
            if f.km_ab is not None and f.km_an is not None:
                d = round(f.km_an - f.km_ab)
                if f.km_an < f.km_ab:
                    hinweise.append(f"{f.text()}: Ankunft-km {f.f[7]} kleiner als Abfahrt-km {f.f[6]}")
                elif _zahl(f.f[8]) is not None and abs(_zahl(f.f[8]) - d) >= 1:
                    korrekturen.append(f"{f.text()}: Distanz {f.f[8]} → {d} km")
                    f.setzen(8, str(d), f"Distanz automatisch berichtigt (vorher {f.f[8]})")

        for a, b in zip(fahrten, fahrten[1:]):             # zwischen zwei Fahrten
            if b.start < a.ende - timedelta(minutes=1):
                hinweise.append(f"{a.text()} und {b.text()}: Zeiten überschneiden sich")
                continue
            if a.km_an is None or b.km_ab is None:
                continue
            luecke = b.km_ab - a.km_an
            if luecke < -1:
                hinweise.append(f"{b.text()}: Abfahrt-km {b.f[6]} kleiner als Ankunft-km der Fahrt davor ({a.f[7]})")
            elif abs(luecke) <= 1:                         # 1. Auto stand: Abfahrt = Ankunft
                if _norm(a.f[4]) == _norm(b.f[3]):
                    continue
                # Wo das Handy beim Verbinden mit Android Auto war, stand das Auto: mehrere gleiche Angaben zählen zuerst
                kand = [p.f[3] for p in schein if a.ende <= p.start <= b.start] + [b.f[3]]
                park = next((x for x in kand if x and sum(_norm(y) == _norm(x) for y in kand) >= 2), None)
                park = park or self._parkadresse(fahrer_von(b), a.ende, b.start)
                if not park:
                    hinweise.append(f"{b.text()}: Abfahrt „{b.f[3]}“ passt nicht zur Ankunft davor „{a.f[4]}“ (Verlauf reicht nicht zur Klärung)")
                    continue
                for f, i, was in ((a, 4, "Ziel"), (b, 3, "Abfahrt")):
                    if _norm(f.f[i]) != _norm(park):
                        alt = f.f[i]
                        korrekturen.append(f"{f.text()}: {was} „{alt}“ → „{park}“")
                        f.setzen(i, park, f"{was} automatisch korrigiert (vorher {alt})")
            elif luecke >= LUECKE_KM:                      # 2. fehlende Fahrt
                fehlend = self._fehlende_fahrten(fahrer_von(b), a.ende + timedelta(minutes=2), b.start - timedelta(minutes=1))
                if not fehlend:
                    hinweise.append(f"Zwischen {a.text()} und {b.text()} fehlen {luecke:.0f} km, im Verlauf ist keine Fahrt zu finden")
                    continue
                summe = sum(x["gps_km"] for x in fehlend)
                km = a.km_an
                for i, x in enumerate(fehlend):
                    anteil = luecke - (km - a.km_an) if i == len(fehlend) - 1 else round(luecke * x["gps_km"] / summe)
                    s = dt_util.as_local(dt_util.utc_from_timestamp(x["start"]))
                    e = dt_util.as_local(dt_util.utc_from_timestamp(x["ende"]))
                    zeile = [s.strftime("%d.%m.%Y"), s.strftime("%H:%M"), e.strftime("%H:%M"), x["von"].replace(";", ","),
                             x["nach"].replace(";", ","), "", str(round(km)), str(round(km + anteil)), str(round(anteil)),
                             f"automatisch nachgetragen aus der Aufzeichnung (GPS {x['gps_km']:.1f} km)".replace(".", ",") + ", Fahrtart bitte prüfen", ""]
                    km += anteil
                    neu = Fahrt(konfig.PRIVAT["datei"], -1, zeile)
                    neue.append((konfig.PRIVAT["datei"], neu))
                    korrekturen.append(f"Fahrt {neu.text()} nachgetragen ({zeile[3]} → {zeile[4]}, {zeile[8]} km, Privat)")

        akku_neu = self._akku_pruefen(fahrten, korrekturen, hinweise)
        geschrieben = [] if nur_anzeigen or not (korrekturen or neue) else self._schreiben(dateien, alle, neue)
        if akku_neu and not nur_anzeigen:
            self._akku_schreiben(akku_neu)
            geschrieben.append(AKKU_CSV)
            self.hass.bus.fire("fahrtenbuch_kosten_neu_berechnen", {"grund": "Akkustand korrigiert"})
        neu_h = [h for h in hinweise if h not in self.gemeldet]
        return {"geprueft": len(fahrten), "korrekturen": korrekturen, "hinweise": hinweise, "neue_hinweise": neu_h,
                "dateien": geschrieben, "nur_anzeigen": nur_anzeigen}

    # ------------------------------------------------------------------ Akkustand
    def _akku_lesen(self) -> tuple[list[str], dict[str, list[str]]]:
        p = os.path.join(self._ordner(), AKKU_CSV)
        if not os.path.isfile(p):
            return [], {}
        with open(p, encoding="utf-8") as d:
            zeilen = [z for z in d.read().split("\n") if z.strip()]
        return zeilen[:1], {z.split(";")[0]: z.split(";") for z in zeilen[1:] if ";" in z}

    def _geladen(self, s: datetime, e: datetime) -> bool | None:
        """Wurde zwischen s und e geladen? None = nicht feststellbar (Verlauf zu alt, keine Angaben)."""
        p = os.path.join(self._ordner(), LADE_CSV)
        if os.path.isfile(p):
            tz = dt_util.get_default_time_zone()
            with open(p, encoding="utf-8") as d:
                for z in d.read().split("\n")[1:]:
                    t = z.split(";")
                    try:
                        b = datetime.strptime(f"{t[0]} {t[1]}", "%d.%m.%Y %H:%M").replace(tzinfo=tz)
                    except (ValueError, IndexError):
                        continue
                    if s - timedelta(minutes=5) <= b <= e:
                        return True
        bekannt = False
        for rolle in ("laedt", "stecker"):
            eid = konfig.e(rolle)
            if not eid:
                continue
            try:
                verlauf = self._verlauf(eid, s, e, False)
            except Exception:  # noqa: BLE001
                continue
            if verlauf:
                bekannt = True
            if any(x.state == "on" for x in verlauf):
                return True
        return False if bekannt else None

    def _temp_anstieg(self, s: datetime, e: datetime) -> float | None:
        """Größter Temperaturanstieg zwischen s und e (gegenüber dem Wert bei s), aus dem Verlauf."""
        for eid in (konfig.TEMP_SENSOR, konfig.e("aussentemperatur"), konfig.e("wetter")):
            if not eid or not eid.startswith("sensor."):
                continue
            try:
                werte = [_zahl(x.state) for x in self._verlauf(eid, s, e, False)]
            except Exception:  # noqa: BLE001
                continue
            werte = [w for w in werte if w is not None]
            if len(werte) >= 2:
                return max(werte[1:]) - werte[0]
        return None

    def _akku_pruefen(self, fahrten: list[Fahrt], korrekturen: list, hinweise: list) -> dict | None:
        kopf, zeilen = self._akku_lesen()
        if not zeilen:
            return None
        geaendert = False
        for a, b in zip(fahrten, fahrten[1:]):
            za, zb = zeilen.get(a.text()), zeilen.get(b.text())
            if not za or not zb:
                continue
            ende_a, beginn_b, ende_b = _zahl(za[2]), _zahl(zb[1]), _zahl(zb[2])
            if None in (ende_a, beginn_b, ende_b) or beginn_b <= ende_a + AKKU_TOLERANZ:
                continue
            geladen = self._geladen(a.ende, b.start)
            if geladen:
                continue
            if geladen is None:
                h = f"{b.text()}: Akku-Beginn {beginn_b:.0f} % höher als das Ende der Fahrt davor ({ende_a:.0f} %) – ob geladen wurde, ist nicht mehr feststellbar"
                if h not in hinweise:
                    hinweise.append(h)
                continue
            sprung = self._temp_anstieg(a.ende, b.start)
            if sprung is not None and sprung >= TEMP_SPRUNG:
                h = (f"{b.text()}: Akku-Beginn {beginn_b:.0f} % höher als das Ende der Fahrt davor ({ende_a:.0f} %) – "
                     f"Temperatur ist um {sprung:.0f} °C gestiegen, daher nicht geändert")
                if h not in hinweise:
                    hinweise.append(h)
                continue
            kwh_alt = _zahl(zb[3]) if len(zb) > 3 else None
            kwh_je_p = (kwh_alt / (beginn_b - ende_b)) if kwh_alt and beginn_b > ende_b else (konfig.zahl("kwh_je_prozent") or 0.19)
            neu_von = ende_a
            kwh = max(0.0, (neu_von - ende_b) * kwh_je_p)
            dist = _zahl(b.f[8])
            zb[1] = f"{neu_von:.0f}"
            zb[3] = f"{kwh:.2f}".replace(".", ",")
            if len(zb) > 4:
                zb[4] = (f"{kwh / dist * 100:.1f}".replace(".", ",") if dist else "")
            zeilen[b.text()] = zb
            geaendert = True
            kwh_txt = f"{kwh:.2f}".replace(".", ",")
            korrekturen.append(f"{b.text()}: Akku-Beginn {beginn_b:.0f} % → {neu_von:.0f} % (Ende der Fahrt davor, "
                               f"dazwischen keine Ladung), Verbrauch neu {kwh_txt} kWh")
            b.f[9] = (b.f[9] + " · " if b.f[9] else "") + f"Akku-Beginn korrigiert ({beginn_b:.0f} % → {neu_von:.0f} %, ohne Laden unmöglich)"
            b.geaendert = True
        return {"kopf": kopf, "zeilen": zeilen} if geaendert else None

    def _akku_schreiben(self, akku: dict) -> None:
        p = os.path.join(self._ordner(), AKKU_CSV)
        shutil.copy2(p, p + ".bak-" + dt_util.now().strftime("%Y%m%d-%H%M%S"))

        def schluessel(k: str):
            try:
                return datetime.strptime(k, "%d.%m.%Y %H:%M")
            except ValueError:
                return datetime.min
        with open(p, "w", encoding="utf-8") as d:
            d.write("\n".join(akku["kopf"] + [";".join(v) for _, v in sorted(akku["zeilen"].items(), key=lambda kv: schluessel(kv[0]))]) + "\n")

    async def _melden(self, bericht: dict) -> None:
        dienst = konfig.e("benachrichtigung") or ""
        if not dienst.startswith("notify."):
            return
        teile = []
        if bericht["korrekturen"]:
            teile.append(("Vorschlag" if bericht["nur_anzeigen"] else "Korrigiert") + ": " + " · ".join(bericht["korrekturen"]))
        if bericht["neue_hinweise"]:
            teile.append("Bitte prüfen: " + " · ".join(bericht["neue_hinweise"]))
        try:
            await self.hass.services.async_call("notify", dienst.split(".", 1)[1], {
                "title": "HA Auto – Fahrtenbuch geprüft", "message": "\n".join(teile)[:900],
                "data": {"tag": "ha_auto_pruefung", "channel": "Fahrtenbuch"}}, blocking=False)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("HA Auto: Prüfbericht konnte nicht gesendet werden")
