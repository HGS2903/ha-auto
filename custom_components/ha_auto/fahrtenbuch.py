"""Fahrtenbuch in der Integration (Ersatz für die HA-Automationen „Fahrtenbuch: …“ und ihre Skripte).

Ablauf wie bisher:
1. Fahrtbeginn: Android Auto verbunden (vorher ≥ 3 Min. getrennt) → offene Fahrt erzwungen abschließen,
   Start merken (Zeit, Adresse, Zone, bester bekannter km-Stand), GPS-Strecke auf 0.
2. Unterwegs: GPS-Punkte des Handys aufsummieren (Genauigkeit < 50 m, Sprünge > 200 km/h verwerfen).
   Gedrückte Fahrtart-Schalter werden während der Fahrt gemerkt.
3. Fahrtende: Android Auto 3 Min. getrennt → km-Schätzung nachführen, Fahrtart bestimmen, Fahrt „offen“.
4. Abgleich (alle 10 Min., bei Cloud-km-Änderung, bei manuellem Eintrag): manuell > Cloud (stimmig/höher) >
   nach 24 Std. bzw. bei neuer Fahrt bester Schätzwert („bitte prüfen“). Unplausibel hohe Cloud-Differenz →
   Abfahrt = Cloud − GPS.
5. Abschluss: Zeile in die CSV des Fahrtenbuchs.

SCHATTENBETRIEB (Standard): schreibt nur nach /media/auto_schatten/, ändert keine Helfer, verschickt keine
Mails/Nachrichten. So läuft es parallel zu den alten Automationen und lässt sich mit `fahrtenbuch_vergleichen`
gegen die echten Dateien prüfen. Umschalten erst, wenn beide übereinstimmen.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import time
from datetime import datetime, timedelta

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from . import konfig

_LOGGER = logging.getLogger(__name__)

KOPF = "Datum;Start;Ende;Abfahrt;Ziel;Kat.;Kilometerstand Abfahrt;Kilometerstand Ankunft;Distanz;Notiz;Kosten"

# Fahrtarten (Schlüssel → Datei, Schalter, Name). Reihenfolge = Vorrang der Schalter.
# Automatische Regeln: Zonenpaar + optional Zeitfenster. Später in den Optionen einstellbar.
PRIVAT = konfig.PRIVAT


def _zonenname(hass, eid: str | None) -> str:
    """Zonen-Entität → Zustand, den der Handy-Tracker in dieser Zone hat (home bzw. Name der Zone)."""
    if not eid:
        return ""
    if eid == "zone.home":
        return "home"
    st = hass.states.get(eid)
    return (st.name if st else eid.split(".", 1)[-1]) or ""


def _arten(hass) -> list[dict]:
    """Fahrtarten aus den Optionen im internen Format (Schalter, Automatik mit Zonennamen)."""
    aus = []
    for f in konfig.fahrtarten():
        from .switch import schalter_id  # noqa: PLC0415
        eigen = schalter_id(hass, f["key"])
        g = {"key": f["key"], "name": f.get("name") or f["key"], "datei": f.get("datei") or f"fahrtenbuch_{f['key']}.csv",
             "schalter": f.get("schalter") or "", "eigen": eigen or "",
             "alle": [x for x in (f.get("schalter"), eigen) if x]}
        if f.get("zone_a") and f.get("zone_b"):
            g["auto"] = {"zonen": [_zonenname(hass, f["zone_a"]), _zonenname(hass, f["zone_b"])], "zeit": f.get("zeit")}
        aus.append(g)
    return aus

MANUELL = "input_number.kilometerstand_manuell"
AA_PAUSE_S = 180
SCHEIN_GPS_KM = 0.3   # Scheinverbindung: weniger GPS-Strecke …
SCHEIN_M = 250        # … und Handy höchstens so weit vom Startpunkt → keine Fahrt


def _pos(st) -> tuple[float, float] | None:
    try:
        if st and st.attributes.get("latitude") is not None and float(st.attributes.get("gps_accuracy", 999)) <= 100:
            return (float(st.attributes["latitude"]), float(st.attributes["longitude"]))
    except (TypeError, ValueError):
        pass
    return None
SCHWELLE_KM, SCHWELLE_PROZENT = 2, 10


def _zahl(hass, eid, standard=0.0):
    s = hass.states.get(eid)
    try:
        return float(s.state) if s else standard
    except (TypeError, ValueError):
        return standard


def _ort(hass, sensor: str | None = None) -> str:
    s = hass.states.get(sensor or (konfig.fahrer() or [{}])[0].get("adresse") or "")
    t = (s.state if s else "") or ""
    if t in ("unknown", "unavailable"):
        t = ""
    return t.replace("|", "/").replace(";", ",")[:90]


def _zeit_passt(regel, ts: float) -> bool:
    """Zeitfenster {tag_von, uhr_von, tag_bis, uhr_bis} (Wochentag 0 = Mo); ohne Regel immer."""
    if not regel:
        return True
    if regel == "do18-fr03":
        regel = {"tag_von": 3, "uhr_von": 18, "tag_bis": 4, "uhr_bis": 3}
    try:
        s = dt_util.as_local(dt_util.utc_from_timestamp(ts))
        jetzt = s.weekday() * 24 + s.hour
        von = int(regel["tag_von"]) * 24 + int(regel["uhr_von"])
        bis = int(regel["tag_bis"]) * 24 + int(regel["uhr_bis"])
    except (KeyError, TypeError, ValueError):
        return True
    return von <= jetzt < bis if von < bis else (jetzt >= von or jetzt < bis)


class Fahrtenbuch:
    def __init__(self, hass: HomeAssistant, schatten: bool = True) -> None:
        self.hass = hass
        self.schatten = schatten
        self.store = Store(hass, 1, "ha_auto_fahrtenbuch" + ("_schatten" if schatten else ""))
        self.z: dict = {}
        self._abmelden: list = []
        self._ende_timer = None

    # ---------------------------------------------------------------- Zustand
    async def laden(self) -> None:
        self.z = await self.store.async_load() or {}
        if "geschaetzt" not in self.z:
            # Start mit dem bisherigen besten km-Stand der alten Automationen
            self.z["geschaetzt"] = _zahl(self.hass, "input_number.kilometerstand_geschatzt") or _zahl(self.hass, konfig.e("kilometerstand"))
        self.z.setdefault("gps_km", 0.0)
        self.z.setdefault("offen", None)
        self.z.setdefault("schalter", [])
        self.z.setdefault("manuell_ts", 0)
        self.z.setdefault("seit", time.time())          # Beginn des Schattenbetriebs (für den Vergleich)
        self._speichern()

    @callback
    def _speichern(self) -> None:
        self.store.async_delay_save(lambda: self.z, 5)

    @property
    def ordner(self) -> str:
        from . import _media  # noqa: PLC0415
        m = _media(self.hass)
        return os.path.join(m, "auto_schatten") if self.schatten else m

    # ---------------------------------------------------------------- Start/Stopp
    def starten(self) -> None:
        self.stoppen()
        fahrer = konfig.fahrer()
        aa = self._aa_id()
        self._abmelden = [
            async_track_state_change_event(self.hass, [f["android_auto"] for f in fahrer if f.get("android_auto")], self._aa),
            async_track_state_change_event(self.hass, [f["handy"] for f in fahrer if f.get("handy")], self._gps),
            async_track_state_change_event(self.hass, [konfig.e("kilometerstand")], self._cloud),
            async_track_state_change_event(self.hass, [MANUELL], self._manuell),
            async_track_state_change_event(self.hass, [x for f in _arten(self.hass) for x in f["alle"]], self._schalter),
            async_track_time_interval(self.hass, self._takt, timedelta(minutes=10)),
        ]
        # Falls HA bei getrenntem AA neu startet, während eine Fahrt läuft: Fahrtende nachholen
        if self.z.get("start") and self.hass.states.is_state(aa, "off"):  # aa = Fahrer der laufenden Fahrt
            self._ende_timer = async_call_later(self.hass, AA_PAUSE_S, self._fahrtende_cb)
        _LOGGER.info("Auto-Fahrtenbuch gestartet (%s)", "Schattenbetrieb" if self.schatten else "aktiv")

    def stoppen(self) -> None:
        for ab in self._abmelden:
            ab()
        self._abmelden = []
        if self._ende_timer:
            self._ende_timer()
            self._ende_timer = None

    # ---------------------------------------------------------------- Fahrer (Handy)
    def _fahrer(self) -> dict:
        """Fahrer der laufenden bzw. letzten Fahrt (über das Handy, das mit Android Auto verbunden ist)."""
        liste = konfig.fahrer()
        name = self.z.get("fahrer")
        return next((f for f in liste if f.get("name") == name), liste[0] if liste else {})

    def _aa_id(self) -> str:
        return self._fahrer().get("android_auto") or konfig.e("android_auto")

    def _handy_id(self) -> str:
        return self._fahrer().get("handy") or konfig.e("handy")

    def _alle_aa_aus(self) -> bool:
        return not any(self.hass.states.is_state(f["android_auto"], "on") for f in konfig.fahrer() if f.get("android_auto"))

    # ---------------------------------------------------------------- Ereignisse
    async def _aa(self, event: Event) -> None:
        alt, neu = event.data.get("old_state"), event.data.get("new_state")
        if not alt or not neu or alt.state == neu.state:
            return
        wer = next((f for f in konfig.fahrer() if f.get("android_auto") == neu.entity_id), None)
        laeuft = bool(self.z.get("start"))
        if laeuft and wer and wer.get("name") != self.z.get("fahrer"):
            return                        # anderes Handy während einer laufenden Fahrt: gehört nicht dazu
        if neu.state == "on" and not laeuft and wer:
            self.z["fahrer"] = wer.get("name")
        if neu.state == "on":
            if self._ende_timer:          # kurze Unterbrechung: dieselbe Fahrt
                self._ende_timer()
                self._ende_timer = None
            pause = (neu.last_changed - alt.last_changed).total_seconds()
            if alt.state == "off" and pause > AA_PAUSE_S:
                await self._fahrtbeginn()
        elif neu.state == "off" and alt.state == "on":
            if self.z.get("start"):       # Ziel jetzt merken: 3 Min. später ist das Handy oft schon zu Fuß unterwegs
                self.z["aus_ort"] = _ort(self.hass, self._fahrer().get("adresse"))
                self._speichern()
            if self._ende_timer:
                self._ende_timer()
            self._ende_timer = async_call_later(self.hass, AA_PAUSE_S, self._fahrtende_cb)

    async def _fahrtende_cb(self, _jetzt) -> None:
        self._ende_timer = None
        if self.hass.states.is_state(self._aa_id(), "off"):
            await self._fahrtende()

    async def _fahrtbeginn(self) -> None:
        await self.abgleich(erzwingen=True)
        st = self.hass.states.get(self._handy_id())
        geschaetzt = self.z.get("geschaetzt") or 0
        self.z.update({
            "gps_km": 0.0, "schalter": [],
            "aus_ort": "",
            "start": {"ts": time.time(), "ort": _ort(self.hass, self._fahrer().get("adresse")), "zone": st.state if st else "",
                      "pos": _pos(st),
                      "km": round(geschaetzt if geschaetzt > 0 else _zahl(self.hass, konfig.e("kilometerstand")))},
        })
        # Schalter, die schon vor der Abfahrt an sind, zählen mit
        for f in _arten(self.hass):
            if any(self.hass.states.is_state(x, "on") for x in f["alle"]):
                self.z["schalter"].append(f["key"])
        self._speichern()
        _LOGGER.info("Auto-Fahrtenbuch: Fahrtbeginn %s, %s km", self.z["start"]["ort"], self.z["start"]["km"])

    async def _gps(self, event: Event) -> None:
        alt, neu = event.data.get("old_state"), event.data.get("new_state")
        if not alt or not neu or neu.entity_id != self._handy_id() or not self.hass.states.is_state(self._aa_id(), "on"):
            return
        a, n = alt.attributes, neu.attributes
        if a.get("latitude") == n.get("latitude"):
            return
        try:
            if float(n.get("gps_accuracy", 999)) >= 50 or float(a.get("gps_accuracy", 999)) > 50 or not a.get("latitude"):
                return
            m = distance(float(a["latitude"]), float(a["longitude"]), float(n["latitude"]), float(n["longitude"])) or 0
        except (TypeError, ValueError, KeyError):
            return
        km = m / 1000
        sek = max((neu.last_updated - alt.last_updated).total_seconds(), 1)
        if km > 0 and km / sek * 3600 <= 200:
            self.z["gps_km"] = round(self.z.get("gps_km", 0) + km, 3)
            self._speichern()

    async def _schalter(self, event: Event) -> None:
        neu = event.data.get("new_state")
        if not neu or not self.z.get("start"):
            return
        key = next((f["key"] for f in _arten(self.hass) if neu.entity_id in f["alle"]), None)
        if not key:
            return
        if neu.state == "on" and key not in self.z["schalter"]:
            self.z["schalter"].append(key)
        elif neu.state == "off" and key in self.z["schalter"] and self.hass.states.is_state(self._aa_id(), "on"):
            # Ausschalten zählt nur während der Fahrt (AA verbunden). Das Zurücksetzen durch die alte
            # Automation nach dem Fahrtende (AA getrennt) darf die gemerkte Fahrtart nicht löschen.
            self.z["schalter"].remove(key)
        self._speichern()

    async def _cloud(self, event: Event) -> None:
        neu = event.data.get("new_state")
        if not neu or neu.state in ("unknown", "unavailable"):
            return
        if self._alle_aa_aus():
            try:
                c = float(neu.state)
            except ValueError:
                return
            if c >= _zahl(self.hass, MANUELL) and c >= (self.z.get("geschaetzt") or 0) - 2:
                self.z["geschaetzt"] = c
                self._speichern()
            await self.abgleich()

    async def _manuell(self, event: Event) -> None:
        neu = event.data.get("new_state")
        if not neu or neu.state in ("unknown", "unavailable"):
            return
        try:
            self.z["geschaetzt"] = float(neu.state)
        except ValueError:
            return
        self.z["manuell_ts"] = time.time()
        self._speichern()
        await self.abgleich()

    async def _takt(self, _jetzt=None) -> None:
        if self._alle_aa_aus():
            await self.abgleich()

    # ---------------------------------------------------------------- Fahrtende / Abgleich / Abschluss
    def _fahrtart(self, start: dict, ziel_zone: str) -> str:
        arten = _arten(self.hass)
        for f in arten:                                   # gedrückter Schalter vor allem anderen
            if f["key"] in self.z.get("schalter", []):
                return f["key"]
        fa = self._fahrer().get("fahrtart")               # dann die feste Fahrtart des Fahrers (Handy)
        if fa and (fa == "privat" or any(f["key"] == fa for f in arten)):
            return fa
        zonen = sorted([start.get("zone") or "", ziel_zone or ""])
        for f in arten:                                   # Automatik in der Reihenfolge der Liste
            regel = f.get("auto")
            if regel and zonen == sorted(regel["zonen"]) and _zeit_passt(regel.get("zeit"), start["ts"]):
                return f["key"]
        return "privat"

    async def _fahrtende(self) -> None:
        start = self.z.get("start")
        if not start:
            return
        st = self.hass.states.get(self._handy_id())
        gps = self.z.get("gps_km", 0)
        end_ts = time.time() - AA_PAUSE_S
        a, b = start.get("pos"), _pos(st)
        weg = distance(a[0], a[1], b[0], b[1]) if a and b else None
        if gps < SCHEIN_GPS_KM and weg is not None and weg <= SCHEIN_M:
            # Scheinverbindung: Android Auto verbunden, das Auto wurde aber nicht bewegt (z. B. Einkäufe eingeladen)
            _LOGGER.info("Auto-Fahrtenbuch: Scheinverbindung verworfen (GPS %.2f km, %.0f m), %s", gps, weg, start.get("ort"))
            self.z.update({"start": None, "schalter": [], "aus_ort": ""})
            self._speichern()
            return
        kat = self._fahrtart(start, st.state if st else "")
        self.z["geschaetzt"] = round(max(_zahl(self.hass, konfig.e("kilometerstand")), start["km"] + gps, self.z.get("geschaetzt") or 0), 1)
        self.z["offen"] = {"start_ts": round(start["ts"]), "start_km": round(start["km"]), "end_ts": round(end_ts),
                           "gps_km": round(gps, 2), "start_ort": start["ort"], "ziel_ort": self.z.get("aus_ort") or _ort(self.hass, self._fahrer().get("adresse")), "kat": kat,
                           "fahrer": self._fahrer().get("name") if len(konfig.fahrer()) > 1 else ""}
        self.z["start"] = None
        self.z["schalter"] = []
        self._speichern()
        for f in _arten(self.hass):   # eigene Fahrtart-Schalter ohne input_boolean nach der Fahrt ausschalten
            if f["eigen"] and not f["schalter"] and self.hass.states.is_state(f["eigen"], "on"):
                await self.hass.services.async_call("switch", "turn_off", {"entity_id": f["eigen"]}, blocking=False)
        _LOGGER.info("Auto-Fahrtenbuch: Fahrtende, %s, GPS %.1f km → offen", kat, gps)
        await self.abgleich()

    async def abgleich(self, erzwingen: bool = False) -> None:
        o = self.z.get("offen")
        if not o:
            return
        cloud = _zahl(self.hass, konfig.e("kilometerstand"))
        manuell = _zahl(self.hass, MANUELL)
        manuell_ts = self.z.get("manuell_ts") or 0
        start_km, gps, end_ts, start_ts = o["start_km"], o["gps_km"], o["end_ts"], o["start_ts"]
        delta = cloud - start_km
        toleranz = max(SCHWELLE_KM, gps * SCHWELLE_PROZENT / 100)
        max_plausibel = (end_ts - start_ts) / 60 * 2.5 + 2
        stunden = (time.time() - end_ts) / 3600
        if manuell_ts > end_ts and manuell >= start_km:
            await self._abschliessen(manuell, "manuell eingetragen am " + dt_util.as_local(dt_util.utc_from_timestamp(manuell_ts)).strftime("%d.%m.%Y %H:%M"))
        elif delta > max_plausibel:
            await self._abschliessen(cloud, "Renault-Cloud; Abfahrt = Cloud minus GPS-Strecke, da Cloud auch Fahrten vor Fahrtbeginn enthielt - bitte prüfen",
                                     start_korr=round(cloud - min(gps, max_plausibel)))
        elif delta > 0 and delta >= gps - toleranz:
            zusatz = "(durch GPS bestätigt)" if abs(delta - gps) <= toleranz else "(höher als GPS-Messung, Cloud maßgeblich)"
            await self._abschliessen(cloud, f"Renault-Cloud {zusatz}")
        elif erzwingen or stunden >= 24:
            await self._abschliessen(max(cloud, round(start_km + gps)), "GPS-Schätzung (Cloud nicht aktualisiert oder niedriger als GPS) - bitte prüfen")
        elif o["kat"] == "dienst" and stunden >= 2 and not o.get("abfrage"):
            o["abfrage"] = True
            self._speichern()
            _LOGGER.warning("Auto-Fahrtenbuch: Dienstfahrt vom %s – Cloud %d km, GPS %.1f km: Kilometerstand vom Tacho eintragen%s",
                            datetime.fromtimestamp(start_ts).strftime("%d.%m.%Y %H:%M"), round(delta), gps,
                            " (Schattenbetrieb: keine Nachricht)" if self.schatten else "")

    def _kosten(self, distanz: float) -> float:
        h = self.hass
        t = _zahl(h, konfig.e("aussentemperatur"), None)
        if t is None:
            w = h.states.get(konfig.e("wetter"))
            try:
                t = float(w.state if w and w.domain == "sensor" else (w.attributes.get("temperature") if w else None) or 10)
            except (TypeError, ValueError):
                t = 10
        band = ("unter 0 °C" if t < 0 else "0–5 °C" if t < 5 else "5–10 °C" if t < 10 else "10–15 °C" if t < 15
                else "15–20 °C" if t < 20 else "20–25 °C" if t < 25 else "über 25 °C")
        v = h.states.get("sensor.ha_auto_verbrauch")
        tb = (v.attributes.get("nach_temperatur") if v else None) or {}
        verbrauch = tb.get(band) if band in tb else _zahl(h, "sensor.ha_auto_verbrauch", 15) or 15
        eta = _zahl(h, "input_number.ladewirkungsgrad", 88) / 100 or 0.88
        preis = _zahl(h, "sensor.ha_auto_strompreis_mix", 0) or konfig.strompreis()
        return round(distanz * float(verbrauch) / 100 / eta * preis, 2)

    async def _abschliessen(self, end_km: float, quelle: str, start_korr: float | None = None) -> None:
        o = self.z.get("offen")
        if not o:
            return
        km_ende = round(end_km)
        start_km = round(start_korr) if start_korr and start_korr > 0 else o["start_km"]
        distanz = km_ende - start_km
        gps_txt = f"{round(o['gps_km'], 1)}".replace(".", ",")
        notiz = (f"Fahrer: {o['fahrer']}; " if o.get("fahrer") else "") + f"km: {quelle} (GPS {gps_txt} km)" + (f"; Abfahrt-km korrigiert, gespeichert war {o['start_km']}" if start_km != o["start_km"] else "")
        kosten = f"{self._kosten(distanz):.2f}".replace(".", ",")
        s = dt_util.as_local(dt_util.utc_from_timestamp(o["start_ts"]))
        e = dt_util.as_local(dt_util.utc_from_timestamp(o["end_ts"]))
        zeile = ";".join([s.strftime("%d.%m.%Y"), s.strftime("%H:%M"), e.strftime("%H:%M"), o["start_ort"], o["ziel_ort"], "",
                          str(start_km), str(km_ende), str(distanz), notiz, kosten])
        datei = next((f["datei"] for f in _arten(self.hass) if f["key"] == o["kat"]), PRIVAT["datei"])
        await self.hass.async_add_executor_job(self._anhaengen, os.path.join(self.ordner, datei), zeile)
        self.z["geschaetzt"] = max(self.z.get("geschaetzt") or 0, km_ende)
        self.z["offen"] = None
        self._speichern()
        _LOGGER.info("Auto-Fahrtenbuch: Fahrt eingetragen (%s): %s", datei, zeile)
        if not self.schatten:
            self.hass.bus.async_fire("fahrtenbuch_fahrt_eingetragen", {"kategorie": o["kat"]})

    @staticmethod
    def _anhaengen(pfad: str, zeile: str) -> None:
        os.makedirs(os.path.dirname(pfad), exist_ok=True)
        neu = not os.path.exists(pfad)
        with open(pfad, "a", encoding="utf-8") as f:
            if neu:
                f.write(KOPF + "\n")
            f.write(zeile + "\n")

    # ---------------------------------------------------------------- Vergleich Schatten ↔ echt
    def vergleichen(self, seit: datetime | None = None) -> dict:
        from . import _media  # noqa: PLC0415
        media = _media(self.hass)

        def lesen(ordner):
            fahrten = []
            for f in _arten(self.hass) + [PRIVAT]:
                p = os.path.join(ordner, f["datei"])
                if not os.path.exists(p):
                    continue
                with open(p, encoding="utf-8") as d:
                    for z in csv.reader(io.StringIO(d.read()), delimiter=";"):
                        if len(z) < 9 or not z[0][:2].isdigit():
                            continue
                        try:
                            ts = datetime.strptime(f"{z[0]} {z[1]}", "%d.%m.%Y %H:%M")
                        except ValueError:
                            continue
                        fahrten.append({"ts": ts, "buch": f["key"], "ende": z[2], "von": z[3], "nach": z[4],
                                        "km_ab": z[6], "km_an": z[7], "distanz": z[8], "notiz": z[9] if len(z) > 9 else ""})
            return fahrten

        schatten = lesen(os.path.join(media, "auto_schatten"))
        echt = lesen(media)
        if seit is None:
            seit = datetime.fromtimestamp(self.z.get("seit") or time.time())
        echt = [x for x in echt if seit is None or x["ts"] >= seit]
        ergebnis, gleich = [], 0
        benutzt = set()
        for s in sorted(schatten, key=lambda x: x["ts"]):
            kandidat = min((e for i, e in enumerate(echt) if i not in benutzt and abs((e["ts"] - s["ts"]).total_seconds()) <= 180),
                           key=lambda e: abs((e["ts"] - s["ts"]).total_seconds()), default=None)
            if not kandidat:
                ergebnis.append({"fahrt": s["ts"].strftime("%d.%m.%Y %H:%M"), "problem": "nur im neuen Fahrtenbuch"})
                continue
            benutzt.add(echt.index(kandidat))
            abw = {k: (kandidat[k], s[k]) for k in ("buch", "ende", "von", "nach", "km_ab", "km_an", "distanz") if kandidat[k] != s[k]}
            if abw:
                ergebnis.append({"fahrt": s["ts"].strftime("%d.%m.%Y %H:%M"), "problem": "Abweichung", "alt → neu": abw})
            else:
                gleich += 1
        for i, e in enumerate(echt):
            if i not in benutzt:
                ergebnis.append({"fahrt": e["ts"].strftime("%d.%m.%Y %H:%M"), "problem": "nur im bisherigen Fahrtenbuch"})
        return {"gleich": gleich, "unterschiede": ergebnis, "schatten_fahrten": len(schatten),
                "seit": seit.strftime("%d.%m.%Y %H:%M") if seit else None,
                "offen": self.z.get("offen"), "laufend": self.z.get("start"), "gps_km": round(self.z.get("gps_km", 0), 2),
                "geschaetzt": self.z.get("geschaetzt")}
