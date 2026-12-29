"""Gefahrene Strecken je Fahrt speichern (Karte und GPX in der App).

- Aufzeichnung: Während Android Auto verbunden ist, werden die Handy-Positionen gesammelt (Genauigkeit ≤ 50 m,
  ein Punkt alle ≥ 25 m). Fahrtgrenzen wie im Fahrtenbuch: Beginn bei AA-Verbindung nach ≥ 3 Min. Pause, Ende
  nach 3 Min. Trennung. Gespeichert in /config/twingo_routen/JJJJ-MM-TT_HH-MM.json (nicht im Medienordner).
- Nachtragen: Für Fahrten aus den Fahrtenbüchern ohne Datei wird die Strecke aus dem HA-Verlauf (Recorder)
  rekonstruiert, solange er noch reicht (meist ~10 Tage).
- Abschaltbar in den Optionen („Fahrstrecken speichern“).
"""
from __future__ import annotations

import csv
import glob
import io
import json
import logging
import os
import time
from datetime import datetime, timedelta

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from . import konfig

_LOGGER = logging.getLogger(__name__)
MIN_ABSTAND_M = 25
MAX_GENAUIGKEIT = 50
AA_PAUSE_S = 180


def _ordner(hass) -> str:
    return hass.config.path("twingo_routen")


def _name(ts: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).strftime("%Y-%m-%d_%H-%M") + ".json"


def _punkt(state) -> list | None:
    a = state.attributes if state else {}
    try:
        lat, lon = float(a["latitude"]), float(a["longitude"])
        gen = float(a.get("gps_accuracy", 999))
    except (KeyError, TypeError, ValueError):
        return None
    if gen > MAX_GENAUIGKEIT or not lat:
        return None
    return [round(lat, 6), round(lon, 6), int(state.last_updated.timestamp())]


def _ordnen(punkte: list) -> list:
    """Die Companion-App schickt nach Funklöchern gesammelte Positionen im Paket (gleiche Empfangszeit, oft
    nicht in Fahrtreihenfolge) → Zickzack. Pakete (≥ 3 Punkte, ≤ 1 s auseinander) werden deshalb entlang
    der Strecke sortiert: vom letzten Punkt davor jeweils zum nächstgelegenen."""
    aus, i = [], 0
    while i < len(punkte):
        j = i
        while j + 1 < len(punkte) and punkte[j + 1][2] - punkte[j][2] <= 1:
            j += 1
        paket = punkte[i:j + 1]
        if len(paket) >= 3 and aus:
            rest, cur = list(paket), aus[-1]
            while rest:
                n = min(rest, key=lambda q: (distance(cur[0], cur[1], q[0], q[1]) or 0))
                rest.remove(n)
                aus.append(n)
                cur = n
        else:
            aus.extend(paket)
        i = j + 1
    return aus


def _ausduennen(punkte: list) -> list:
    aus = []
    for p in punkte:
        if not aus or (distance(aus[-1][0], aus[-1][1], p[0], p[1]) or 0) >= MIN_ABSTAND_M:
            aus.append(p)
    if punkte and aus and aus[-1] is not punkte[-1]:
        aus.append(punkte[-1])
    return aus


def _schreiben(pfad: str, daten: dict) -> None:
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    tmp = pfad + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(daten, f, separators=(",", ":"))
    os.replace(tmp, pfad)


def _km(punkte: list) -> float:
    return round(sum((distance(a[0], a[1], b[0], b[1]) or 0) for a, b in zip(punkte, punkte[1:])) / 1000, 1)


class Routen:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.laufend: dict | None = None   # {"start": ts, "punkte": [...]}
        self._abmelden: list = []
        self._ende = None

    @property
    def aktiv(self) -> bool:
        return konfig.schalter("strecken_speichern")

    async def starten(self) -> None:
        self.stoppen()
        if not self.aktiv:
            return
        pfad = os.path.join(_ordner(self.hass), "laufend.json")

        def lesen():
            try:
                with open(pfad, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                return None
        self.laufend = await self.hass.async_add_executor_job(lesen)
        self._abmelden = [
            async_track_state_change_event(self.hass, [konfig.e("android_auto")], self._aa),
            async_track_state_change_event(self.hass, [konfig.e("handy")], self._gps),
            async_track_time_interval(self.hass, self._zwischenspeichern, timedelta(minutes=2)),
        ]
        if self.laufend and self.hass.states.is_state(konfig.e("android_auto"), "off"):
            self._ende = async_call_later(self.hass, AA_PAUSE_S, self._ende_cb)

    def stoppen(self) -> None:
        for ab in self._abmelden:
            ab()
        self._abmelden = []
        if self._ende:
            self._ende()
            self._ende = None

    async def _aa(self, event: Event) -> None:
        alt, neu = event.data.get("old_state"), event.data.get("new_state")
        if not alt or not neu or alt.state == neu.state:
            return
        if neu.state == "on":
            if self._ende:
                self._ende()
                self._ende = None
            if alt.state == "off" and (neu.last_changed - alt.last_changed).total_seconds() > AA_PAUSE_S:
                if self.laufend:
                    await self._abschliessen()
                self.laufend = {"start": time.time(), "punkte": []}
                p = _punkt(self.hass.states.get(konfig.e("handy")))
                if p:
                    self.laufend["punkte"].append(p)
            elif not self.laufend:
                self.laufend = {"start": time.time(), "punkte": []}
        elif neu.state == "off":
            if self._ende:
                self._ende()
            self._ende = async_call_later(self.hass, AA_PAUSE_S, self._ende_cb)

    async def _ende_cb(self, _jetzt) -> None:
        self._ende = None
        if self.hass.states.is_state(konfig.e("android_auto"), "off"):
            await self._abschliessen()

    async def _gps(self, event: Event) -> None:
        if not self.laufend or not self.hass.states.is_state(konfig.e("android_auto"), "on"):
            return
        p = _punkt(event.data.get("new_state"))
        if not p:
            return
        pk = self.laufend["punkte"]
        if not pk or pk[-1][:2] != p[:2]:
            pk.append(p)                     # alle Punkte; geordnet und ausgedünnt wird beim Abschluss

    async def _zwischenspeichern(self, _jetzt=None) -> None:
        if self.laufend:
            await self.hass.async_add_executor_job(_schreiben, os.path.join(_ordner(self.hass), "laufend.json"), self.laufend)

    async def _abschliessen(self) -> None:
        r, self.laufend = self.laufend, None
        ordner = _ordner(self.hass)
        if r:
            pk = _ausduennen(_ordnen(r["punkte"]))
            if len(pk) >= 2:
                daten = {"start": int(r["start"]), "ende": pk[-1][2], "quelle": "aufgezeichnet", "km": _km(pk), "punkte": pk}
                await self.hass.async_add_executor_job(_schreiben, os.path.join(ordner, _name(r["start"])), daten)
                _LOGGER.info("Auto: Strecke gespeichert (%s Punkte, %s km)", len(pk), daten["km"])
        await self.hass.async_add_executor_job(lambda: os.path.exists(os.path.join(ordner, "laufend.json")) and os.remove(os.path.join(ordner, "laufend.json")))

    # ---------------------------------------------------------------- Abruf / Nachtragen
    def _datei_zu(self, start: datetime) -> str | None:
        """Datei, deren Start höchstens 6 Min. von der Fahrt abweicht."""
        beste = None
        for p in glob.glob(os.path.join(_ordner(self.hass), "20*.json")):
            try:
                t = datetime.strptime(os.path.basename(p)[:16], "%Y-%m-%d_%H-%M")
            except ValueError:
                continue
            d = abs((t - start).total_seconds())
            if d <= 360 and (beste is None or d < beste[0]):
                beste = (d, p)
        return beste[1] if beste else None

    async def aus_verlauf(self, start: datetime, ende: datetime) -> dict | None:
        """Strecke aus dem HA-Verlauf (Recorder) rekonstruieren."""
        from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415
        eid = konfig.e("handy")
        s = dt_util.as_utc(start.replace(tzinfo=dt_util.get_default_time_zone())) - timedelta(minutes=1)
        e = dt_util.as_utc(ende.replace(tzinfo=dt_util.get_default_time_zone())) + timedelta(minutes=1)

        aa = konfig.e("android_auto")

        def holen():
            pos = history.state_changes_during_period(self.hass, s, e, entity_id=eid, include_start_time_state=True,
                                                      no_attributes=False).get(eid, [])
            verb = history.state_changes_during_period(self.hass, s, e, entity_id=aa, include_start_time_state=True,
                                                       no_attributes=True).get(aa, [])
            return pos, verb
        zustaende, verbindung = await get_instance(self.hass).async_add_executor_job(holen)
        fenster = self._fahrtfenster(verbindung, s.timestamp() + 60, e.timestamp())
        punkte = [p for p in (_punkt(z) for z in zustaende) if p]
        if fenster:
            # Nur Punkte, während AA verbunden war – und nur bis zum ersten Halt ≥ 3 Min.
            # (sonst landet z. B. die spätere Rückfahrt mit in der Strecke, wenn die Endzeit im Fahrtenbuch zu spät ist)
            punkte = [p for p in punkte if any(a - 5 <= p[2] <= b + 5 for a, b in fenster)]
        pk = _ausduennen(_ordnen(punkte))
        if len(pk) < 2:
            return None
        return {"start": int(s.timestamp()) + 60, "ende": pk[-1][2], "quelle": "aus dem HA-Verlauf", "km": _km(pk), "punkte": pk}

    @staticmethod
    def _fahrtfenster(verbindung: list, start: float, ende: float) -> list[tuple[float, float]]:
        """AA-Verbindungszeiten der Fahrt: ab dem Fahrtbeginn, zusammenhängend bis zur ersten Pause ≥ 3 Min."""
        an = []
        for i, z in enumerate(verbindung):
            if z.state != "on":
                continue
            a = z.last_changed.timestamp()
            b = verbindung[i + 1].last_changed.timestamp() if i + 1 < len(verbindung) else ende
            an.append((a, b))
        fenster = []
        for a, b in an:
            if b < start - 30:
                continue
            if fenster and a - fenster[-1][1] >= AA_PAUSE_S:
                break
            if not fenster and a > start + 600:
                break
            fenster.append((a, b))
        return fenster

    async def holen(self, schluessel: str, ende: str | None) -> dict | None:
        """schluessel = „TT.MM.JJJJ HH:MM“ (Fahrtbeginn), ende = „HH:MM“."""
        try:
            start = datetime.strptime(schluessel.strip(), "%d.%m.%Y %H:%M")
        except ValueError:
            return None
        pfad = await self.hass.async_add_executor_job(self._datei_zu, start)
        if pfad:
            def lesen():
                with open(pfad, encoding="utf-8") as f:
                    return json.load(f)
            return await self.hass.async_add_executor_job(lesen)
        try:
            e = datetime.strptime(f"{start:%d.%m.%Y} {ende}", "%d.%m.%Y %H:%M") if ende else start + timedelta(hours=2)
        except ValueError:
            e = start + timedelta(hours=2)
        if e < start:
            e += timedelta(days=1)
        daten = await self.aus_verlauf(start, e)
        if daten and self.aktiv:
            await self.hass.async_add_executor_job(_schreiben, os.path.join(_ordner(self.hass), _name(start.timestamp())), daten)
        return daten

    async def nachtragen(self, neu_aus_verlauf: bool = False) -> dict:
        """Alle Fahrten der Fahrtenbücher ohne gespeicherte Strecke aus dem Verlauf nachtragen.
        neu_aus_verlauf: bereits aus dem Verlauf rekonstruierte Dateien vorher verwerfen und neu bilden."""
        if neu_aus_verlauf:
            def weg():
                n = 0
                for p in glob.glob(os.path.join(_ordner(self.hass), "20*.json")):
                    try:
                        with open(p, encoding="utf-8") as f:
                            alt = json.load(f)
                        # Rekonstruierte immer; aufgezeichnete nur, wenn der Verlauf noch reicht (≤ 9 Tage)
                        if alt.get("quelle") == "aus dem HA-Verlauf" or time.time() - alt.get("start", 0) < 9 * 86400:
                            os.remove(p)
                            n += 1
                    except (OSError, ValueError):
                        pass
                return n
            _LOGGER.warning("Auto: %s rekonstruierte Strecken werden neu gebildet", await self.hass.async_add_executor_job(weg))
        from . import _media  # noqa: PLC0415

        def fahrten():
            aus = []
            for p in glob.glob(os.path.join(_media(self.hass), "fahrtenbuch_*.csv")):
                with open(p, encoding="utf-8") as f:
                    for z in csv.reader(io.StringIO(f.read()), delimiter=";"):
                        # nur das aktuelle Format: Beginn und Ende als HH:MM (ältere Dateien haben in Spalte 3 die Adresse)
                        if len(z) >= 3 and z[0][:2].isdigit() and len(z[1]) == 5 and len(z[2]) == 5 and z[2][2] == ":":
                            aus.append((f"{z[0]} {z[1]}", z[2]))
            return aus
        neu = vorhanden = ohne = 0
        for key, ende in await self.hass.async_add_executor_job(fahrten):
            try:
                start = datetime.strptime(key, "%d.%m.%Y %H:%M")
            except ValueError:
                continue
            if await self.hass.async_add_executor_job(self._datei_zu, start):
                vorhanden += 1
                continue
            if await self.holen(key, ende):
                neu += 1
            else:
                ohne += 1
        erg = {"nachgetragen": neu, "schon_vorhanden": vorhanden, "nicht_mehr_im_verlauf": ohne}
        _LOGGER.warning("Auto: Strecken nachgetragen: %s", erg)
        return erg


class TwingoStreckeView(HomeAssistantView):
    """GET /api/twingo_app/strecke?key=TT.MM.JJJJ HH:MM&ende=HH:MM → gefahrene Strecke der Fahrt."""

    url = "/api/twingo_app/strecke"
    name = "api:twingo_app:strecke"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        from . import DOMAIN, _hass  # noqa: PLC0415
        hass = _hass(request)
        r = (hass.data.get(DOMAIN) or {}).get("routen") if isinstance(hass.data.get(DOMAIN), dict) else None
        if not r:
            return self.json({"punkte": [], "hinweis": "Streckenspeicherung ist ausgeschaltet"})
        daten = await r.holen(request.query.get("key", ""), request.query.get("ende"))
        return self.json(daten or {"punkte": [], "hinweis": "Für diese Fahrt ist keine Strecke gespeichert – der Verlauf in Home Assistant reicht nicht mehr so weit zurück."})
