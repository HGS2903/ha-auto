"""Daten für die Android-Auto-Ansicht: Fahrzeugwerte und die nächsten Typ-2-Ladesäulen mit Preis – fertig aufbereitet."""
from __future__ import annotations

import json
import math
import os

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import konfig   # Entitäten aus den Optionen der Integration
RESERVE = 0.85   # wie Reichweitenkarte: 15 % Reserve


def _hass(request):
    from . import _hass as h  # noqa: PLC0415
    return h(request)


def _zahl(hass, eid):
    s = hass.states.get(eid)
    try:
        return float(s.state) if s else None
    except (TypeError, ValueError):
        return None


def _abstand(a, b):
    r = math.pi / 180
    x = (b[1] - a[1]) * r * math.cos((a[0] + b[0]) * r / 2)
    y = (b[0] - a[0]) * r
    return 6371 * math.hypot(x, y)


def _tarife(pfad):
    """tarife.json – nur mit den in den Optionen gewählten eigenen Ladekarten."""
    from . import konfig  # noqa: PLC0415
    try:
        with open(pfad, encoding="utf-8") as f:
            return konfig.tarife_filtern(json.load(f))
    except (OSError, ValueError):
        return {}


def _bester_preis(s, tarife, kwh=15.0, mk=None, live_op=""):
    """Günstigster Preis (Karten mit Grundgebühr nur, wenn es die eigenen sind) (wie die Farbe auf der Karte): (Preis, Text) oder (None, Grund).
    mk = Ad-hoc-AC-Tarif des Betreibers aus der Mobilithek ({kwh, min, start, min_ab}) – geht vor Tabelle und Ø."""
    text = " ".join([str(s.get(k) or "") for k in ("op", "br", "n", "ec")] + [live_op or ""]).lower()   # Betreiber aus Live-Daten zählt mit
    passt = lambda netz: any(n in text for n in netz or [])  # noqa: E731
    kandidaten = []
    ad = next((a for a in tarife.get("adhoc", []) if passt(a.get("netz"))), None)
    if ad and ad.get("beleg"):
        mk = None   # Preis aus einer Rechnung geht den Live-Daten vor
    if mk and mk.get("kwh") is not None:
        dauer = kwh / 22 / 0.9 * 60   # Minuten bei 22 kW AC
        p = mk["kwh"] + (mk.get("start") or 0) / kwh + (mk.get("min") or 0) * max(0, dauer - (mk.get("min_ab") or 0)) / kwh
        kandidaten.append((p, f"{p:.2f} € ad hoc".replace(".", ",")))
    elif ad:
        p = ad["preis"] + (ad.get("start") or 0) / kwh
        kandidaten.append((p, f"{p:.2f} € ad hoc".replace(".", ",")))
    elif tarife.get("adhoc_mittel_ac"):
        p = tarife["adhoc_mittel_ac"]["preis"]
        kandidaten.append((p, f"≈ {p:.2f} € ad hoc (Ø)".replace(".", ",")))
    for t in ([] if ad and ad.get("nur_adhoc") else tarife.get("tarife", [])):  # Säule ohne Ladekarten
        if t.get("grund") and not t.get("meine"):   # Grundgebühr zählt nur bei eigenen Karten nicht
            continue
        zu = (t.get("start") or 0) / kwh  # Gebühr je Ladevorgang auf die kWh umgelegt
        sonder = next((x for x in t.get("sonder") or [] if passt(x.get("netz"))), None)
        if sonder:
            p = sonder["preis"] + (sonder.get("start") or 0) / kwh
            kandidaten.append((p, f"{p:.2f} € {t['name']}".replace(".", ",")))
        elif passt(t.get("netz")):
            kandidaten.append((t["eigen"] + zu, f"{t['eigen'] + zu:.2f} € {t['name']}".replace(".", ",")))
        elif np := next((n for n in t.get("netzpreise") or [] if passt(n.get("netz"))), None):
            p = np["preis"] + (np.get("start") or 0) / kwh
            kandidaten.append((p, f"{p:.2f} € {t['name']}".replace(".", ",")))
        elif (t.get("fremd") or [None])[0] is not None:
            kandidaten.append((t["fremd"][0] + zu, f"ab {t['fremd'][0] + zu:.2f} € {t['name']}".replace(".", ",")))
    if not kandidaten:
        return None, "Preis unbekannt"
    return min(kandidaten, key=lambda k: k[0])


def _mobilithek_raster(hass, lat, lon, km):
    """Mobilithek-Standorte (Integration „mobilithek“) im Umkreis, nach ~100-m-Raster abgelegt."""
    bestand = (hass.data.get("mobilithek") or {}).get("bestand")
    raster = {}
    if not bestand:
        return raster
    try:
        for m in bestand.umkreis(lat, lon, km):
            raster.setdefault((math.floor(m["lat"] * 1000), math.floor(m["lon"] * 1000)), []).append(m)
    except Exception:  # noqa: BLE001
        return {}
    return raster


def _naechster(raster, lat, lon, max_m):
    if not raster:
        return None
    a, b = math.floor(lat * 1000), math.floor(lon * 1000)
    best, best_m = None, max_m
    for i in range(-1, 2):
        for j in range(-1, 2):
            for m in raster.get((a + i, b + j), []):
                d = _abstand((lat, lon), (m["lat"], m["lon"])) * 1000
                if d < best_m:
                    best, best_m = m, d
    return best


def _ohne_doppelte(liste, raster, tarife):
    """Wie in der Karte: OSM-Punkte ≤ 80 m auseinander am selben Live-Standort (oder ≤ 15 m) nur einmal zeigen;
    behalten wird der Eintrag mit bekanntem Betreiber/kW."""
    netze = [n for t in tarife.get("adhoc", []) + tarife.get("tarife", []) for n in t.get("netz") or []]

    def wert(s):
        t = " ".join(str(s.get(k) or "") for k in ("op", "br", "n")).lower()
        return (4 if any(n in t for n in netze) else 0) + (2 if s.get("kw") else 0) + (1 if s.get("t2") else 0)

    aus, pro_live = [], {}
    for s in liste:
        live = _naechster(raster, s["lat"], s["lon"], 90)
        doppel = pro_live.get(id(live)) if live else None
        if doppel is not None and _abstand((doppel["lat"], doppel["lon"]), (s["lat"], s["lon"])) > 0.08:
            doppel = None
        if doppel is None:
            doppel = next((x for x in aus if _abstand((x["lat"], x["lon"]), (s["lat"], s["lon"])) <= 0.015), None)
        if doppel is None:
            k = dict(s)
            aus.append(k)
            if live:
                pro_live[id(live)] = k
            continue
        if wert(s) > wert(doppel):
            weg = dict(doppel)
            doppel.clear()
            doppel.update(s, kw=s.get("kw") or weg.get("kw"))
        else:
            doppel["kw"] = doppel.get("kw") or s.get("kw")
    return aus


def _fahrtarten(hass):
    """Fahrtarten mit Zustand ihres Schalters – für die Auswahl in Android Auto."""
    from .switch import schalter_id  # noqa: PLC0415
    aus = []
    for f in konfig.fahrtarten():
        eid = schalter_id(hass, f["key"])
        if eid:
            aus.append({"key": f["key"], "name": f.get("name") or f["key"], "an": hass.states.is_state(eid, "on")})
    return aus


class HAAutoAutoView(HomeAssistantView):
    """/api/ha_auto/auto[?anzahl=6] – nur mit HA-Anmeldung."""

    url = "/api/ha_auto/auto"
    name = "api:ha_auto:auto"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        hass = _hass(request)
        akku, rw = _zahl(hass, konfig.e("akku")), _zahl(hass, konfig.e("reichweite"))
        km = _zahl(hass, konfig.e("kilometerstand"))
        stecker = hass.states.get(konfig.e("stecker"))
        laden = hass.states.get(konfig.e("laedt"))
        rest = _zahl(hass, konfig.e("restladezeit"))
        auto = hass.states.get(konfig.e("standort"))
        lat = auto.attributes.get("latitude") if auto else None
        lon = auto.attributes.get("longitude") if auto else None
        daten = {
            "akku": akku, "reichweite": rw, "km": km,
            "stecker": stecker.state == "on" if stecker else None,
            "laedt": laden.state == "on" if laden else None,
            "restladezeit_min": rest, "ort": auto.state if auto else None,
            "lat": lat, "lon": lon, "stand": auto.last_updated.isoformat() if auto else None,
            "saeulen": [], "fahrtarten": _fahrtarten(hass),
            "zonen": [{"name": "Zuhause" if z.entity_id == "zone.home" else z.name,
                       "lat": z.attributes.get("latitude"), "lon": z.attributes.get("longitude")}
                      for z in hass.states.async_all("zone")
                      if z.attributes.get("latitude") is not None and not z.attributes.get("passive")],
        }
        if lat is None or lon is None:
            return self.json(daten)
        from .ladesaeulen import holen  # noqa: PLC0415
        radius = max(8.0, min(60.0, (rw or 30) * RESERVE))
        ls = await holen(hass, async_get_clientsession(hass), lat, lon, radius)
        tarife = await hass.async_add_executor_job(_tarife, os.path.join(os.path.dirname(__file__), "www", "tarife.json"))
        mobi_raster = _mobilithek_raster(hass, lat, lon, radius)
        from . import belegung as bel  # noqa: PLC0415
        try:   # nur öffentlich zugängliche Säulen (Ladesäulenregister / Live-Daten / Mobilithek)
            reg = bel.mit_mobilithek(hass, await bel.holen(async_get_clientsession(hass), lat, lon, radius, hass), lat, lon, radius)
            oeffentlich = reg.get("standorte") or []
        except Exception:  # noqa: BLE001
            oeffentlich = []
        for m in oeffentlich:   # Ad-hoc-Preise aus den Niederlanden (DOT-NL) wie Mobilithek-Preise nutzen
            if m.get("quelle") == "DOT-NL" and m.get("adhoc"):
                mobi_raster.setdefault((math.floor(m["lat"] * 1000), math.floor(m["lon"] * 1000)), []).append(m)
        liste = []
        for s in bel.nur_registriert(_ohne_doppelte(ls.get("ladesaeulen", []), mobi_raster, tarife), oeffentlich):
            if not konfig.stecker_passt(s):
                continue
            live = _naechster(mobi_raster, s["lat"], s["lon"], 90)
            mk = ((live or {}).get("adhoc") or {}).get("ac")
            preis, text = _bester_preis(s, tarife, max(1.0, (100 - (akku or 50)) * 0.2), mk, (live or {}).get("op") or "")
            liste.append({"name": s.get("n") or s.get("op") or "Ladesäule", "betreiber": s.get("op") or "",
                          "adresse": s.get("adr") or "", "lat": s["lat"], "lon": s["lon"],
                          "km": round(_abstand((lat, lon), (s["lat"], s["lon"])), 1), "typ2": s.get("t2"),
                          "kw": s.get("kw") or "", "preis": preis, "preis_text": text})
        # bestätigte Typ-2-Säulen zuerst, dann nach Entfernung
        liste.sort(key=lambda x: (x["typ2"] is None, x["km"]))
        try:
            anzahl = max(1, min(20, int(request.query.get("anzahl", 6))))
        except ValueError:
            anzahl = 6
        daten["saeulen"] = liste[:anzahl]
        daten["saeulen_laden"] = ls.get("status") == "laedt"
        return self.json(daten)
