"""Ladewächter (seit 26.12.2026): Nachricht in Android Auto und am Handy, sobald man an einer öffentlichen
Ladesäule steht – mit allen Tarifen dieser Säule, günstigster zuerst (Rechnung wie in der Karte).

Auslöser (nur wenn Android Auto verbunden ist; Positionen kommen dann etwa alle 3 s vom Handy):
1. Ziel-Säule erreicht: ≤ 50 m an einem Ladestopp der zuletzt geplanten Route → sofort
2. Stillstand ≥ 15 s (Tempo < 1 m/s) ≤ 35 m neben einer öffentlichen Säule
3. Android Auto trennt sich (Auto abgeschlossen) ≤ 60 m neben einer Säule → nur Handy, falls noch nicht gemeldet
Die Nachricht verschwindet wieder, sobald man > 60 m entfernt ist oder schneller als 15 km/h fährt.

Zusätzlich: solange eine geplante Route aktiv ist, wird alle 2 Min. die Belegung der kommenden Ladestopps
geprüft. Ist ein Stopp komplett belegt, wird die Route ohne diese Säule neu gerechnet und gemeldet.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import time
from urllib.parse import quote
from datetime import timedelta

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from . import konfig
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval

_LOGGER = logging.getLogger(__name__)

# Entitäten kommen aus den Optionen der Integration (konfig.py)
TAG = "ha_auto_ladesaeule"
TAG_ROUTE = "ha_auto_route_belegt"
STILL_MS = 1.0             # darunter gilt man als stehend
STILL_SEKUNDEN = 15
NAH_STILL_M = 35
NAH_ZIEL_M = 50
NAH_AA_AUS_M = 60
WEG_M = 60                 # Nachricht löschen, wenn weiter weg …
WEG_MS = 15 / 3.6          # … oder schneller als 15 km/h
WIEDERHOLEN_S = 30 * 60    # dieselbe Säule frühestens nach 30 Min. erneut melden
ROUTE_GUELTIG_S = 12 * 3600


ZIEL_GUELTIG_S = 3 * 3600
ALT_MAX_M = 3000           # Ersatzsäule höchstens so weit vom gewählten Ziel


def nav_klick(app: str, lat: float, lon: float, name: str = "Ladesäule") -> str:
    """Antippen der Nachricht → Navigation in Google Maps oder OsmAnd (Intent-URI für die Companion-App)."""
    if app == "osmand":
        return (f"intent://navigate?dest_lat={lat}&dest_lon={lon}&dest_name={quote(name)}&profile=car&force=true"
                "#Intent;scheme=osmand.api;end")
    return f"intent:q={lat},{lon}&mode=d#Intent;scheme=google.navigation;package=com.google.android.apps.maps;end"


def _name(b: dict) -> str:
    return " ".join(x for x in (b.get("op") or b.get("n") or "Ladesäule", b.get("adr") or "") if x).strip()


def _m(a, b) -> float:
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


def _eur(x: float) -> str:
    return f"{x:.2f} €".replace(".", ",")


def preisliste(s: dict, tarife: dict, kwh: float, live: dict | None) -> list[dict]:
    """Wie preise() in tab-reichweite.js: alle Tarife ohne Grundgebühr, Startgebühr auf kWh umgelegt, sortiert."""
    kwh = max(1.0, kwh)
    text = " ".join([str(s.get(k) or "") for k in ("op", "br", "n", "ec")] + [str((live or {}).get("op") or "")]).lower()   # Betreiber aus Live-Daten zählt mit
    passt = lambda netz: any(n in text for n in netz or [])  # noqa: E731

    def zeile(name, preis, detail, start=0.0):
        eff = preis + (start or 0) / kwh
        if start:
            detail = f"{_eur(preis)} + {_eur(start)} Start" + (f" · {detail}" if detail else "")
        return {"name": name, "preis": eff, "detail": detail}

    nur_ad = next((a for a in tarife.get("adhoc", []) if a.get("nur_adhoc") and passt(a.get("netz"))), None)
    liste = []
    for t in ([] if nur_ad else tarife.get("tarife", [])):
        if t.get("grund") and not t.get("meine"):
            continue
        sonder = next((x for x in t.get("sonder") or [] if passt(x.get("netz"))), None)
        np_ = next((n for n in t.get("netzpreise") or [] if passt(n.get("netz"))), None)
        if sonder:
            liste.append(zeile(t["name"], sonder["preis"], "", sonder.get("start")))
        elif passt(t.get("netz")):
            liste.append(zeile(t["name"], t["eigen"], "eigenes Netz", t.get("start")))
        elif np_:
            liste.append(zeile(t["name"], np_["preis"], "Roaming", np_.get("start")))
        elif (t.get("fremd") or [None])[0] is not None:
            liste.append(zeile(t["name"], t["fremd"][0], "Roaming, ab", t.get("start")))
    ad = next((a for a in tarife.get("adhoc", []) if passt(a.get("netz"))), None)
    mk = None if ad and ad.get("beleg") else ((live or {}).get("adhoc") or {}).get("ac")   # Rechnung vor Live-Daten
    if mk and mk.get("kwh") is not None:
        dauer = kwh / min(22, (live or {}).get("kw") or 22) / 0.9 * 60
        zu = (mk.get("min") or 0) * max(0, dauer - (mk.get("min_ab") or 0)) / kwh
        name = "Ad hoc " + ((ad or {}).get("name") or (live or {}).get("op") or "")
        liste.append(zeile(name.strip(), mk["kwh"] + zu, "Betreiberpreis", mk.get("start")))
    elif ad:
        liste.append(zeile(("Ad hoc " + (ad.get("name") or "")).strip(), ad["preis"], "", ad.get("start")))
    elif tarife.get("adhoc_mittel_ac"):
        liste.append({"name": "Ad hoc", "preis": tarife["adhoc_mittel_ac"]["preis"], "detail": "≈ Ø Deutschland"})
    liste.sort(key=lambda x: x["preis"])
    return liste


class Ladewaechter:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.still_seit: float | None = None
        self.still_pos = None
        self.pos = None
        self.speed = 0.0
        self.aktiv: dict | None = None          # gerade angezeigte Säulen-Nachricht
        self.gemeldet: dict[tuple, float] = {}  # Säule → Zeitpunkt
        self.cache: dict[tuple, tuple[float, list]] = {}
        self.suche_laeuft = False
        self.ziel: dict | None = None           # Einzelziel aus „Reichweite“ {lat, lon, name, app, stand, gemeldet}
        self.route: dict | None = None          # {stand, ziel, stopps:[{lat,lon,name,erledigt}], akku, rw}
        self.belegt_gemeldet: set[tuple] = set()
        self._tarife = None
        self._sperre = asyncio.Lock()
        # Akku bei Ankunft: Renault meldet während der Fahrt oft nichts Neues.
        # Darum zählen wir die GPS-km seit der letzten Renault-Meldung mit.
        self.km_seit_renault = 0.0
        self._km_pos = None

    # ---------- Start ----------
    def starten(self, entry=None) -> None:
        """Beobachter anmelden (nach einer Änderung der Optionen erneut – die alten werden vorher abgemeldet)."""
        self.stoppen()
        self._abmelden = [
            async_track_state_change_event(self.hass, [konfig.e("handy")], self._position),
            async_track_state_change_event(self.hass, [konfig.e("android_auto")], self._aa),
            async_track_state_change_event(self.hass, [konfig.e("akku")], self._renault_neu),
            async_track_time_interval(self.hass, self._route_pruefen, timedelta(minutes=1)),
        ]

    def stoppen(self) -> None:
        for ab in getattr(self, "_abmelden", []):
            ab()
        self._abmelden = []

    # ---------- Hilfen ----------
    async def _tarifliste(self) -> dict:
        from .auto import _tarife  # noqa: PLC0415
        if self._tarife is None or time.time() - self._tarife[0] > 600:
            t = await self.hass.async_add_executor_job(_tarife, os.path.join(os.path.dirname(__file__), "www", "tarife.json"))
            self._tarife = (time.time(), t)
        return self._tarife[1]

    @callback
    def _renault_neu(self, event: Event) -> None:
        self.km_seit_renault = 0.0

    def akku_jetzt(self) -> float:
        """Akkustand jetzt = letzte Renault-Meldung minus Verbrauch der seither gefahrenen GPS-km."""
        st = self.hass.states
        try:
            akku = float(st.get(konfig.e("akku")).state)
        except (AttributeError, ValueError):
            return 50.0
        try:
            rw = float(st.get(konfig.e("reichweite")).state)
            pro_km = akku / rw if rw > 5 else 0.9
        except (AttributeError, ValueError):
            pro_km = 0.9
        pro_km = min(max(pro_km, 0.5), 1.6)   # Plausibilität (%/km)
        return max(0.0, min(100.0, akku - self.km_seit_renault * pro_km))

    def _kwh(self) -> float:
        st = self.hass.states
        akku = self.akku_jetzt()
        a = (st.get("sensor.ha_auto_ladevorgaenge").attributes if st.get("sensor.ha_auto_ladevorgaenge") else {}) or {}
        temp = None
        for e in (konfig.e("aussentemperatur"), konfig.e("wetter")):
            z = st.get(e)
            try:
                temp = float(z.state if e.startswith("sensor") else z.attributes.get("temperature"))
                break
            except (AttributeError, TypeError, ValueError):
                continue
        faktor = None
        if temp is not None:
            for k, v in (a.get("kwh_pro_prozent_nach_temperatur") or {}).items():
                m = re.search(r"(-?\d+)\s*[–-]\s*(-?\d+)", k.replace("−", "-"))
                if m and float(m[1]) <= temp < float(m[2]) and v:
                    faktor = v
                    break
        faktor = faktor or a.get("kwh_pro_prozent") or 0.243
        return max(1.0, (100 - akku) * faktor)

    async def _saeulen(self, lat: float, lon: float) -> list[dict]:
        """Öffentliche Säulen (Register/Live/Mobilithek) im Umkreis ~2 km, je ~1 km-Zelle 10 Min. zwischengespeichert;
        jede mit 'live' = nächster Live-Standort ≤ 90 m (Ad-hoc-Preis der Mobilithek, Betreiber, kW)."""
        k = (round(lat, 2), round(lon, 2))
        if k in self.cache and time.time() - self.cache[k][0] < 600:
            return self.cache[k][1]
        async with self._sperre:
            if k in self.cache and time.time() - self.cache[k][0] < 600:
                return self.cache[k][1]
            return await self._saeulen_laden(k, lat, lon)

    async def _saeulen_laden(self, k, lat, lon) -> list[dict]:
        from . import auto, belegung, ladesaeulen  # noqa: PLC0415
        sitzung = async_get_clientsession(self.hass)
        ls = await ladesaeulen.holen(self.hass, sitzung, lat, lon, 2)
        reg = belegung.mit_mobilithek(self.hass, await belegung.holen(sitzung, lat, lon, 2, self.hass), lat, lon, 2)
        standorte = reg.get("standorte") or []
        tarife = await self._tarifliste()
        liste = belegung.nur_registriert(auto._ohne_doppelte(ls.get("ladesaeulen", []), {}, tarife), standorte)
        live = [b for b in standorte if not b.get("register")]
        for s in liste:
            nah = [b for b in live if _m((s["lat"], s["lon"]), (b["lat"], b["lon"])) <= 90]
            s["live"] = min(nah, key=lambda b: _m((s["lat"], s["lon"]), (b["lat"], b["lon"]))) if nah else None
        self.cache[k] = (time.time(), liste)
        if len(self.cache) > 40:
            for alt in sorted(self.cache, key=lambda x: self.cache[x][0])[:20]:
                self.cache.pop(alt, None)
        return liste

    async def _naechste(self, pos, max_m):
        liste = await self._saeulen(*pos)
        if not liste:
            return None, None
        s = min(liste, key=lambda x: _m(pos, (x["lat"], x["lon"])))
        d = _m(pos, (s["lat"], s["lon"]))
        return (s, d) if d <= max_m else (None, None)

    async def _senden(self, daten: dict) -> None:
        try:
            await self.hass.services.async_call("notify", konfig.notify_dienst(), daten, blocking=False)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("HA Auto Ladewächter: Nachricht nicht gesendet: %s", err)

    # ---------- Säulen-Nachricht ----------
    async def melden(self, s: dict, grund: str, auto_ui: bool = True) -> None:
        key = (round(s["lat"], 4), round(s["lon"], 4))
        if time.time() - self.gemeldet.get(key, 0) < WIEDERHOLEN_S:
            return
        self.gemeldet[key] = time.time()
        kwh = self._kwh()
        preise = preisliste(s, await self._tarifliste(), kwh, s.get("live"))
        name = s.get("n") or s.get("op") or "Ladesäule"
        if s.get("adr"):
            name += f", {s['adr']}"
        if not preise:
            return
        beste = preise[0]
        zeilen = [f"{i + 1}. {p['name']}: {_eur(p['preis'])}" + (f" ({p['detail']})" if p["detail"] else "")
                  for i, p in enumerate(preise[:6])]
        live = s.get("live") or {}
        if live and not live.get("veraltet"):
            gesamt = live.get("frei", 0) + live.get("belegt", 0) + live.get("gestoert", 0) + live.get("unbekannt", 0)
            zeilen.append(f"Live: {live.get('frei', 0)} von {gesamt} Ladepunkten frei")
        zeilen.append(f"je kWh bei Vollladung ab ~{round(self.akku_jetzt())} % (~{round(kwh)} kWh)")
        daten = {
            "title": f"⚡ {beste['name']} {_eur(beste['preis'])} – günstigster hier",
            "message": f"{name}\n" + "\n".join(zeilen),
            "data": {"tag": TAG, "channel": "Ladesäule", "importance": "high", "priority": "high",
                     "notification_icon": "mdi:ev-station", "car_ui": auto_ui, "ttl": 0, "sticky": False},
        }
        self.aktiv = {"pos": (s["lat"], s["lon"]), "key": key, "seit": time.time(), "aa": auto_ui}
        _LOGGER.info("HA Auto Ladewächter: %s (%s) – %s", name, grund, beste)
        await self._senden(daten)

    async def loeschen(self) -> None:
        if self.aktiv:
            self.aktiv = None
            await self._senden({"message": "clear_notification", "data": {"tag": TAG}})

    # ---------- Ereignisse ----------
    def _aa_an(self) -> bool:
        z = self.hass.states.get(konfig.e("android_auto"))
        return bool(z and z.state == "on")

    @callback
    def _position(self, event: Event) -> None:
        neu = event.data.get("new_state")
        if not neu:
            return
        la, lo = neu.attributes.get("latitude"), neu.attributes.get("longitude")
        if la is None or lo is None:
            return
        if self._aa_an():
            gen = neu.attributes.get("gps_accuracy") or 0
            try:
                faehrt = float(neu.attributes.get("speed") or 0) >= STILL_MS
            except (TypeError, ValueError):
                faehrt = False
            if self._km_pos and gen <= 30 and faehrt:   # GPS-Rauschen im Stand nicht mitzählen
                d = _m(self._km_pos, (la, lo)) / 1000
                if d < 2:                      # Sprünge ignorieren
                    self.km_seit_renault += d * 1.05   # Kurven zwischen den Punkten
            if gen <= 30:
                self._km_pos = (la, lo)
        else:
            self._km_pos = None
        self.pos = (la, lo)
        try:
            self.speed = float(neu.attributes.get("speed") or 0)
        except (TypeError, ValueError):
            self.speed = 0.0
        self.hass.async_create_task(self._bewerten())

    async def _bewerten(self) -> None:
        pos, jetzt = self.pos, time.time()
        if self.aktiv and (_m(pos, self.aktiv["pos"]) > WEG_M or self.speed > WEG_MS):
            await self.loeschen()
        if not self._aa_an() or self.hass.states.is_state(konfig.e("handy"), "home"):
            self.still_seit = None
            return
        # 1. Ziel-Säule der geplanten Route erreicht
        if self.route and jetzt - self.route["stand"] < ROUTE_GUELTIG_S:
            for st in self.route["stopps"]:
                if not st.get("erledigt") and _m(pos, (st["lat"], st["lon"])) <= NAH_ZIEL_M:
                    st["erledigt"] = True
                    s, _ = await self._naechste(pos, 120)
                    await self.melden(s or st["saeule"], "Ziel-Säule erreicht")
                    return
        # 2. Stillstand ≥ 15 s neben einer Säule
        if self.speed < STILL_MS:
            if self.still_seit is None or _m(pos, self.still_pos) > 20:
                self.still_seit, self.still_pos = jetzt, pos
                if not self.suche_laeuft:   # Säulen der Umgebung schon vorladen
                    self.suche_laeuft = True
                    try:
                        await self._saeulen(*pos)
                    finally:
                        self.suche_laeuft = False
            elif jetzt - self.still_seit >= STILL_SEKUNDEN and not self.aktiv:
                s, _ = await self._naechste(pos, NAH_STILL_M)
                if s:
                    await self.melden(s, "Stillstand")
        else:
            self.still_seit = None

    @callback
    def _aa(self, event: Event) -> None:
        alt, neu = event.data.get("old_state"), event.data.get("new_state")
        if alt and neu and alt.state == "on" and neu.state == "off" and self.pos:
            self.hass.async_create_task(self._aa_aus())

    async def _aa_aus(self) -> None:
        if self.hass.states.is_state(konfig.e("handy"), "home"):
            return
        s, _ = await self._naechste(self.pos, NAH_AA_AUS_M)
        if s:
            await self.melden(s, "Auto abgeschlossen", auto_ui=False)

    # ---------- Route: Belegung der Ladestopps ----------
    def route_merken(self, start, ziel, ergebnis: dict) -> None:
        try:
            v = ergebnis["varianten"][ergebnis.get("gewaehlt", 0)]
        except (KeyError, IndexError, TypeError):
            return
        stopps = [{"lat": s["saeule"]["lat"], "lon": s["saeule"]["lon"], "saeule": s["saeule"],
                   "name": s["saeule"].get("n") or s["saeule"].get("op") or "Ladesäule"} for s in v.get("stopps", [])]
        if not stopps and self.route and _m(self.route["ziel"], ziel) < 100:
            return   # gleiche Route ohne Stopps (z. B. nach Neuberechnung unterwegs) ändert nichts
        self.route = {"stand": time.time(), "start": start, "ziel": ziel, "stopps": stopps,
                      "akku": ergebnis.get("akku"), "rw": ergebnis.get("reichweite")}

    # ---------------------------------------------------------------- Einzelziel (Reichweite → Navigation)
    async def _live_um(self, lat: float, lon: float, km: float = 3) -> list[dict]:
        from . import belegung  # noqa: PLC0415
        d = belegung.mit_mobilithek(self.hass, await belegung.holen(async_get_clientsession(self.hass), lat, lon, km, self.hass),
                                    lat, lon, km)
        return [b for b in d.get("standorte") or [] if not b.get("register")]

    @staticmethod
    def _komplett_belegt(b: dict | None) -> bool:
        return bool(b) and not b.get("veraltet") and b.get("frei", 0) == 0 and b.get("belegt", 0) > 0

    async def ziel_setzen(self, lat: float, lon: float, name: str, app: str) -> dict:
        """Vor dem Navigieren: ist die gewählte Säule komplett belegt, gleich die nächste freie nehmen.
        Danach alle 2 Min. prüfen (Ladewächter-Takt) und bei Belegung umleiten."""
        app = "osmand" if app == "osmand" else "google"
        try:
            live = await self._live_um(lat, lon)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("HA Auto Ladewächter: Ziel-Prüfung fehlgeschlagen: %s", err)
            live = []
        eigen = min((b for b in live if _m((lat, lon), (b["lat"], b["lon"])) <= 90),
                    key=lambda b: _m((lat, lon), (b["lat"], b["lon"])), default=None)
        aus = {"lat": lat, "lon": lon, "name": name, "ersetzt": False,
               "status": None if not eigen or eigen.get("veraltet") else f"{eigen.get('frei', 0)} frei"}
        if self._komplett_belegt(eigen):
            alt = self._freie_alternative(live, lat, lon)
            if alt:
                aus = {"lat": alt["lat"], "lon": alt["lon"], "name": _name(alt), "ersetzt": True,
                       "status": f"{alt.get('frei')} frei", "abstand_m": round(_m((lat, lon), (alt["lat"], alt["lon"]))),
                       "belegt_name": name}
            else:
                aus["hinweis"] = "komplett belegt – keine freie Säule mit Live-Daten im Umkreis von 3 km"
        self.ziel = {"lat": aus["lat"], "lon": aus["lon"], "name": aus["name"], "app": app,
                     "stand": time.time(), "gemeldet": set()}
        _LOGGER.info("HA Auto Ladewächter: Navigationsziel %s (%s)%s", aus["name"], app, " – ersetzt" if aus["ersetzt"] else "")
        return aus

    @staticmethod
    def _freie_alternative(live: list[dict], lat: float, lon: float) -> dict | None:
        frei = [b for b in live if not b.get("veraltet") and b.get("frei", 0) > 0
                and 90 < _m((lat, lon), (b["lat"], b["lon"])) <= ALT_MAX_M]
        return min(frei, key=lambda b: _m((lat, lon), (b["lat"], b["lon"])), default=None)

    async def _ziel_pruefen(self) -> None:
        z = self.ziel
        if not z or time.time() - z["stand"] > ZIEL_GUELTIG_S:
            self.ziel = None
            return
        if self.pos and _m(self.pos, (z["lat"], z["lon"])) < 60:
            self.ziel = None     # angekommen – ab hier meldet der Ladewächter die Preise
            return
        live = await self._live_um(z["lat"], z["lon"])
        eigen = min((b for b in live if _m((z["lat"], z["lon"]), (b["lat"], b["lon"])) <= 90),
                    key=lambda b: _m((z["lat"], z["lon"]), (b["lat"], b["lon"])), default=None)
        if not self._komplett_belegt(eigen):
            return
        key = (round(z["lat"], 4), round(z["lon"], 4))
        if key in z["gemeldet"]:
            return
        z["gemeldet"].add(key)
        alt = self._freie_alternative(live, z["lat"], z["lon"])
        titel = f"🔴 Ziel-Säule belegt: {z['name']}"
        if alt:
            preise = preisliste({"op": alt.get("op") or "", "n": ""}, await self._tarifliste(), self._kwh(), alt)
            preis = f" · ab {_eur(preise[0]['preis'])} ({preise[0]['name']})" if preise else ""
            d = round(_m((z["lat"], z["lon"]), (alt["lat"], alt["lon"])))
            text = f"Nächste freie: {_name(alt)} – {d} m weiter, {alt.get('frei')} frei{preis}. Antippen zum Navigieren."
            klick = nav_klick(z["app"], alt["lat"], alt["lon"], _name(alt))
            self.ziel = {**z, "lat": alt["lat"], "lon": alt["lon"], "name": _name(alt), "stand": time.time()}
        else:
            text, klick = "Keine freie Säule mit Live-Daten im Umkreis von 3 km gefunden.", None
        daten = {"title": titel, "message": text,
                 "data": {"tag": TAG_ROUTE, "channel": "Ladesäule", "importance": "high", "priority": "high",
                          "notification_icon": "mdi:ev-station", "car_ui": True}}
        if klick:
            daten["data"]["clickAction"] = klick
        _LOGGER.warning("HA Auto Ladewächter: %s – %s", titel, text)
        await self._senden(daten)

    async def _daten_frisch(self) -> None:
        """Während einer Navigation: Mobilithek-Status jede Minute neu holen (sonst alle 2 Min.)."""
        bestand = (self.hass.data.get("mobilithek") or {}).get("bestand")
        if bestand and time.time() - getattr(bestand, "stand_dynamisch", 0) > 50:
            try:
                await bestand.dynamisch_aktualisieren()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("HA Auto Ladewächter: Mobilithek-Abruf fehlgeschlagen: %s", err)

    async def _route_pruefen(self, _jetzt=None) -> None:
        """Jede Minute – tut nur etwas, solange zu einer Säule bzw. einer geplanten Route navigiert wird."""
        jetzt = time.time()
        if not ((self.ziel and jetzt - self.ziel["stand"] < ZIEL_GUELTIG_S)
                or (self.route and jetzt - self.route["stand"] < ROUTE_GUELTIG_S)):
            return
        await self._daten_frisch()
        try:
            await self._ziel_pruefen()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("HA Auto Ladewächter: Ziel-Prüfung fehlgeschlagen: %s", err)
        r = self.route
        if not r or time.time() - r["stand"] > ROUTE_GUELTIG_S or not self._aa_an() or not self.pos:
            return
        if _m(self.pos, r["ziel"]) < 300:
            self.route = None
            return
        from . import belegung  # noqa: PLC0415
        sitzung = async_get_clientsession(self.hass)
        for st in r["stopps"]:
            if st.get("erledigt"):
                continue
            # schon vorbei? (Ziel näher als die Säule am Ziel)
            if _m(self.pos, r["ziel"]) < _m((st["lat"], st["lon"]), r["ziel"]) - 2000:
                st["erledigt"] = True
                continue
            d = belegung.mit_mobilithek(self.hass, await belegung.holen(sitzung, st["lat"], st["lon"], 2, self.hass),
                                        st["lat"], st["lon"], 2)
            nah = [b for b in d.get("standorte") or [] if not b.get("register")
                   and _m((st["lat"], st["lon"]), (b["lat"], b["lon"])) <= 90]
            if not nah:
                return   # keine Live-Daten für den nächsten Stopp
            b = min(nah, key=lambda x: _m((st["lat"], st["lon"]), (x["lat"], x["lon"])))
            if b.get("veraltet") or b.get("frei", 0) > 0 or b.get("belegt", 0) == 0:
                return   # nächster Stopp frei (oder unklar) – weiter hinten prüfen wir später
            key = (round(st["lat"], 4), round(st["lon"], 4))
            if key in self.belegt_gemeldet:
                return
            self.belegt_gemeldet.add(key)
            await self._neu_planen(st)
            return

    async def _neu_planen(self, belegt: dict) -> None:
        from . import route  # noqa: PLC0415
        r, st = self.route, self.hass.states
        try:
            akku_r = float(st.get(konfig.e("akku")).state)
            rw = float(st.get(konfig.e("reichweite")).state)
            akku = self.akku_jetzt()
            rw = rw * akku / akku_r if akku_r else rw
        except (AttributeError, ValueError):
            akku, rw = r.get("akku") or 50, r.get("rw") or 50
        punkt = (belegt["lat"], belegt["lon"])
        route.AUSSCHLUSS.append(punkt)
        try:
            erg = await route._rechnen(self.hass, async_get_clientsession(self.hass), self.pos, r["ziel"], akku, rw)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("HA Auto Ladewächter: Neuberechnung fehlgeschlagen: %s", err)
            erg = {}
        finally:
            route.AUSSCHLUSS.remove(punkt)
        neu = None
        try:
            v = erg["varianten"][erg.get("gewaehlt", 0)]
            neu = v["stopps"][0]["saeule"] if v.get("stopps") else None
        except (KeyError, IndexError, TypeError):
            v = None
        titel = f"🔴 Ladestopp belegt: {belegt['name']}"
        if neu:
            preise = preisliste(neu, await self._tarifliste(), self._kwh(), None)
            preis = f" · ab {_eur(preise[0]['preis'])} ({preise[0]['name']})" if preise else ""
            text = (f"Neuer Stopp: {neu.get('n') or neu.get('op') or 'Ladesäule'}"
                    f"{', ' + neu['adr'] if neu.get('adr') else ''}{preis}. Antippen zum Navigieren.")
            klick = nav_klick(r.get("app", "google"), neu["lat"], neu["lon"], neu.get("n") or neu.get("op") or "Ladesäule")
            self.route_merken(r["start"], r["ziel"], erg)
        elif v is not None:
            text, klick = "Neue Berechnung: Ziel ohne weiteren Ladestopp erreichbar.", nav_klick(r.get("app", "google"), r["ziel"][0], r["ziel"][1], "Ziel")
        else:
            text, klick = "Keine Ersatzsäule gefunden – bitte in der App neu planen.", None
        daten = {"title": titel, "message": text,
                 "data": {"tag": TAG_ROUTE, "channel": "Ladesäule", "importance": "high", "priority": "high",
                          "notification_icon": "mdi:ev-station", "car_ui": True}}
        if klick:
            daten["data"]["clickAction"] = klick
        _LOGGER.warning("HA Auto Ladewächter: %s – %s", titel, text)
        await self._senden(daten)
