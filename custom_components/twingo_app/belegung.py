"""Live-Belegung von Ladesäulen aus dem offenen MobiData-BW-Datensatz (bundesweit, gebündelt aus
EnBW, Eco-Movement, chargecloud, e-clearing.net u. a.; Lizenz: freie Nutzung/Open Data).

Quelle: https://api.mobidata-bw.de (GeoServer-WFS „charge_points“) – ohne Anmeldung.
Je Standort: Anzahl Ladepunkte frei / belegt / gestört, Zeitpunkt der letzten Statusmeldung.
"""
from __future__ import annotations

import logging
import math
import time

import aiohttp

_LOGGER = logging.getLogger(__name__)

WFS = "https://api.mobidata-bw.de/geoserver/MobiData-BW/ows"
CACHE_SEKUNDEN = 55           # Belegung ändert sich schnell – knapp 1 Min. zwischenspeichern (Navigation prüft jede Minute)
MAX_STANDORTE = 20000
VERALTET_STUNDEN = 6          # ältere Statusmeldungen gelten als unbekannt

_cache: dict[str, dict] = {}


def _bbox(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    dlat = km / 111.0
    dlon = km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon


def _zahl(p: dict, k: str) -> int:
    try:
        return int(p.get(k) or 0)
    except (TypeError, ValueError):
        return 0


def _auswerten(daten: dict) -> list[dict]:
    jetzt = time.time()
    liste = []
    for f in daten.get("features") or []:
        p = f.get("properties") or {}
        register = p.get("source") == "bnetza_api"   # Ladesäulenregister der BNetzA: nur Stammdaten, keine Live-Belegung
        try:
            lon, lat = (f.get("geometry") or {}).get("coordinates")[:2]
        except (TypeError, ValueError):
            continue
        frei = _zahl(p, "chargepoint_available_count")
        belegt = _zahl(p, "chargepoint_charging_count") + _zahl(p, "chargepoint_reserved_count")
        gestoert = _zahl(p, "chargepoint_inoperative_count") + _zahl(p, "chargepoint_outoforder_count")
        unbekannt = _zahl(p, "chargepoint_unknown_count") + _zahl(p, "chargepoint_static_count")
        stand = p.get("status_last_updated")
        alt = bool(p.get("realtime_data_outdated"))
        if stand:
            try:
                from datetime import datetime  # noqa: PLC0415
                alter = jetzt - datetime.fromisoformat(str(stand).replace("Z", "+00:00")).timestamp()
                alt = alt or alter > VERALTET_STUNDEN * 3600
            except ValueError:
                pass
        else:
            alt = True
        liste.append({
            "lat": round(lat, 6), "lon": round(lon, 6), "op": p.get("operator_name") or "",
            "adr": ", ".join(x for x in (p.get("address"), p.get("city")) if x),
            "frei": frei, "belegt": belegt, "gestoert": gestoert, "unbekannt": unbekannt,
            "kw": round(_zahl(p, "max_electric_power") / 1000) or None,
            "stand": stand, "veraltet": alt or register,
            "quelle": "Ladesäulenregister" if register else (p.get("source") or "").replace("datex2_", ""),
            "register": register,
        })
    return liste


def _zusammenfassen(liste: list[dict]) -> list[dict]:
    """Manche Quellen (z. B. e-clearing.net/Ladenetz) melden jeden Ladepunkt einzeln mit gleicher Position –
    zu einem Standort je ~10 m und Quelle zusammenfassen (Summen, neuester Stand)."""
    gruppen: dict[tuple, dict] = {}
    for e in liste:
        k = (round(e["lat"], 4), round(e["lon"], 4), e["quelle"])
        g = gruppen.get(k)
        if g is None:
            gruppen[k] = dict(e, _aktuell=not e["veraltet"])
            if e["veraltet"]:
                gruppen[k].update(frei=0, belegt=0, gestoert=0, unbekannt=e["frei"] + e["belegt"] + e["gestoert"] + e["unbekannt"])
            continue
        if e["veraltet"]:
            g["unbekannt"] += e["frei"] + e["belegt"] + e["gestoert"] + e["unbekannt"]
        else:
            for f in ("frei", "belegt", "gestoert", "unbekannt"):
                g[f] += e[f]
            g["_aktuell"] = True
        if (e["stand"] or "") > (g["stand"] or ""):
            g["stand"] = e["stand"]
        g["kw"] = max(g["kw"] or 0, e["kw"] or 0) or None
    aus = []
    for g in gruppen.values():
        g["veraltet"] = not g.pop("_aktuell")
        aus.append(g)
    return aus


async def holen(session: aiohttp.ClientSession, lat: float, lon: float, km: float, hass=None) -> dict:
    """MobiData BW (Deutschland); mit hass zusätzlich Niederlande (DOT-NL, ausland.py)."""
    ergebnis = await _holen_de(session, lat, lon, km)
    if hass is None:
        return ergebnis
    from . import ausland  # noqa: PLC0415
    try:
        nl = await ausland.nl_standorte(hass, session, lat, lon, km)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Twingo App: DOT-NL-Fehler: %s", err)
        nl = []
    if not nl:
        return ergebnis
    return {**ergebnis, "standorte": list(ergebnis.get("standorte") or []) + nl,
            "quelle": (ergebnis.get("quelle") or "") + " + DOT-NL (Niederlande)"}


async def _holen_de(session: aiohttp.ClientSession, lat: float, lon: float, km: float) -> dict:
    km = max(2.0, min(120.0, km))
    schluessel = f"{lat:.2f},{lon:.2f},{round(km)}"
    eintrag = _cache.get(schluessel)
    if eintrag and time.time() - eintrag["abruf"] < CACHE_SEKUNDEN:
        return eintrag
    s, w, n, o = _bbox(lat, lon, km)
    params = {
        "service": "WFS", "version": "2.0.0", "request": "GetFeature",
        "typeName": "MobiData-BW:charge_points", "outputFormat": "application/json",
        "count": str(MAX_STANDORTE),
        # Seit 25.12.2026 mit Register-Einträgen (bnetza_api): sie zeigen, welche Säulen öffentlich zugänglich sind.
        # BBOX in CQL hier in Achsenfolge Breite,Länge (so im Test 24.12.2026 bestätigt).
        "CQL_FILTER": f"BBOX(geometry,{s:.4f},{w:.4f},{n:.4f},{o:.4f})",
    }
    try:
        async with session.get(WFS, params=params, timeout=aiohttp.ClientTimeout(total=30),
                               headers={"User-Agent": "HA-Auto/1.1 (+https://github.com/HGS2903/ha-auto)"}) as antwort:
            antwort.raise_for_status()
            daten = await antwort.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        _LOGGER.warning("Twingo App: Belegung (MobiData BW) nicht abrufbar: %s", err)
        if eintrag:
            return {**eintrag, "fehler": "Live-Belegung gerade nicht abrufbar – letzter Stand"}
        return {"standorte": [], "fehler": "Live-Belegung gerade nicht abrufbar", "abruf": time.time()}
    ergebnis = {"standorte": _zusammenfassen(_auswerten(daten)), "abruf": time.time(),
                "quelle": "MobiData BW (Open Data, u. a. EnBW, Eco-Movement, chargecloud, e-clearing.net)"}
    _cache[schluessel] = ergebnis
    if len(_cache) > 50:
        for k in sorted(_cache, key=lambda k: _cache[k]["abruf"])[:25]:
            _cache.pop(k, None)
    return ergebnis


def mit_mobilithek(hass, ergebnis: dict, lat: float, lon: float, km: float) -> dict:
    """Mobilithek-Daten (eigene Integration „mobilithek“, AFIR: Ad-hoc-Preise + Live-Status) einmischen.
    Liegt ein MobiData-Standort ≤ 60 m daneben, bekommt er die Preise; der Mobilithek-Status gilt, wenn er aktuell ist.
    Standorte, die MobiData nicht kennt, kommen dazu."""
    bestand = (hass.data.get("mobilithek") or {}).get("bestand")
    if not bestand:
        return ergebnis
    try:
        mobi = bestand.umkreis(lat, lon, max(2.0, min(120.0, km)))
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Twingo App: Mobilithek-Daten nicht lesbar: %s", err)
        return ergebnis
    if not mobi:
        return ergebnis
    liste = [dict(s) for s in ergebnis.get("standorte") or []]
    raster: dict[tuple[int, int], list[dict]] = {}
    for s in liste:
        if not s.get("register"):   # Preise/Status nur an Standorte mit Live-Daten hängen
            raster.setdefault((math.floor(s["lat"] * 200), math.floor(s["lon"] * 200)), []).append(s)
    for m in mobi:
        a, b = math.floor(m["lat"] * 200), math.floor(m["lon"] * 200)
        bester, best_m = None, 60.0
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for s in raster.get((a + i, b + j), []):
                    d = math.hypot((s["lat"] - m["lat"]) * 111000, (s["lon"] - m["lon"]) * 111000 * math.cos(math.radians(lat)))
                    if d < best_m:
                        bester, best_m = s, d
        if bester is None:
            liste.append(m)
            continue
        if m.get("adhoc"):
            bester["adhoc"] = m["adhoc"]
            bester["preisquelle"] = m["quelle"]
        if not m["veraltet"] and (bester.get("veraltet") or (m["stand"] or "") >= (bester.get("stand") or "")):
            for f in ("frei", "belegt", "gestoert", "unbekannt", "stand", "veraltet", "quelle"):
                bester[f] = m[f]
    return {**ergebnis, "standorte": liste,
            "quelle": (ergebnis.get("quelle") or "") + " + Mobilithek (AFIR-Daten der Betreiber)"}


def nur_registriert(osm: list[dict], standorte: list[dict], max_m: float = 100.0) -> list[dict]:
    """Nur öffentlich zugängliche Säulen: OSM-Säulen bleiben, wenn ≤ max_m ein Eintrag aus Ladesäulenregister,
    MobiData-Live-Daten oder Mobilithek liegt. Register-/Live-Standorte ohne OSM-Säule daneben kommen als eigene
    Einträge dazu (Quelle „register“). Ohne Standortdaten (Abruf fehlgeschlagen) bleibt die OSM-Liste unverändert."""
    if not standorte:
        return osm
    def schluessel(la, lo):
        return math.floor(la * 500), math.floor(lo * 300)
    raster: dict[tuple[int, int], list[dict]] = {}
    for b in standorte:
        raster.setdefault(schluessel(b["lat"], b["lon"]), []).append(b)
    aus = []
    from . import ausland  # noqa: PLC0415
    for s in osm:
        if s.get("ausl") or not ausland.sicher_deutschland(s["lat"], s["lon"]):
            aus.append(s)          # Ausland/Grenzsaum: kein deutsches Register → nicht filtern
            continue
        a, c = schluessel(s["lat"], s["lon"])
        treffer = [b for i in (-1, 0, 1) for j in (-1, 0, 1) for b in raster.get((a + i, c + j), [])
                   if math.hypot((b["lat"] - s["lat"]) * 111000, (b["lon"] - s["lon"]) * 70000) <= max_m]
        if treffer:
            aus.append(s)
    # Register-/Live-Standorte, neben denen (≤ 80 m) keine OSM-Säule liegt, als eigene Einträge ergänzen
    # (z. B. Sparkasse Zur Alten Post, ~95 m neben Mark-E Volmestraße 1); untereinander ≤ 50 m zusammenfassen.
    osm_raster: dict[tuple[int, int], list[dict]] = {}
    for s in osm:
        osm_raster.setdefault(schluessel(s["lat"], s["lon"]), []).append(s)
    neu_liste: list[dict] = []
    for b in sorted(standorte, key=lambda x: x.get("register", False)):   # Live-Quellen zuerst
        a, c = schluessel(b["lat"], b["lon"])
        if any(math.hypot((s["lat"] - b["lat"]) * 111000, (s["lon"] - b["lon"]) * 70000) <= 80
               for i in (-1, 0, 1) for j in (-1, 0, 1) for s in osm_raster.get((a + i, c + j), [])):
            continue
        if any(math.hypot((x["lat"] - b["lat"]) * 111000, (x["lon"] - b["lon"]) * 70000) <= 50 for x in neu_liste):
            continue
        neu_liste.append(b)
    for b in neu_liste:
        k = (round(b["lat"], 4), round(b["lon"], 4))
        punkte = b.get("frei", 0) + b.get("belegt", 0) + b.get("gestoert", 0) + b.get("unbekannt", 0)
        aus.append({"id": f"r{k[0]}_{k[1]}", "lat": b["lat"], "lon": b["lon"], "n": b.get("op") or "Ladesäule",
                    "op": b.get("op") or "", "br": b.get("op") or "", "adr": b.get("adr") or "", "t2": None,
                    "kw": f"{b['kw']} kW" if b.get("kw") else "", "and": [], "cap": str(punkte or ""),
                    "fee": "", "pr": "", "oh": "", "acc": "yes", "register": True})
    return aus
