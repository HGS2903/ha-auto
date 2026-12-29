"""Ausland: Deutschland-Grenze und Live-Daten der Niederlande.

1. Deutschland-Raster (`de_raster.json`, 0,01°-Zellen): 1 = sicher in Deutschland, 0 = sicher außerhalb,
   2 = Grenzsaum (~1,5 km beiderseits). Der Filter „nur öffentliche Säulen“ (BNetzA-Register) gilt nur für
   Säulen sicher in Deutschland – im Ausland und im Grenzsaum bleiben alle OSM-Säulen sichtbar.
2. Niederlande: DOT-NL (NDW, nationaler AFIR-Zugangspunkt), offen und ohne Anmeldung.
   Live-Belegung je Standort über die GeoJSON-API (Bounding Box, max. 1000 Treffer je Abfrage),
   Ad-hoc-Tarife (OCPI 2.2.1) aus der täglichen Gesamtdatei.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import math
import os
import time
from datetime import datetime

import aiohttp

_LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------- Deutschland-Raster
_raster: dict | None = None


def _raster_laden() -> dict | None:
    pfad = os.path.join(os.path.dirname(__file__), "de_raster.json")
    try:
        with open(pfad, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as err:
        _LOGGER.warning("Twingo App: Deutschland-Raster nicht lesbar: %s", err)
        return None
    zeilen = []
    for z in d["rows"]:
        werte = bytearray()
        for teil in z.split(","):
            werte.extend(bytes([int(teil[0])]) * int(teil[1:]))
        zeilen.append(bytes(werte))
    return {"s": d["s"], "w": d["w"], "step": d["step"], "cols": d["cols"], "zeilen": zeilen}


async def laden(hass) -> None:
    global _raster  # noqa: PLW0603
    if _raster is None:
        _raster = await hass.async_add_executor_job(_raster_laden)


def lage(lat: float, lon: float) -> int | None:
    """1 = sicher Deutschland, 0 = sicher Ausland, 2 = Grenzsaum, None = Raster fehlt."""
    r = _raster
    if r is None:
        return None
    i = int((lat - r["s"]) / r["step"])
    j = int((lon - r["w"]) / r["step"])
    if i < 0 or j < 0 or i >= len(r["zeilen"]) or j >= r["cols"]:
        return 0
    return r["zeilen"][i][j]


def sicher_deutschland(lat: float, lon: float) -> bool:
    """Für den Register-Filter: nur wenn sicher in Deutschland (fehlt das Raster: wie bisher True)."""
    w = lage(lat, lon)
    return w is None or w == 1


# ---------------------------------------------------------------- Niederlande (DOT-NL)
NL_API = "https://dotnl.ndw.nu/api/rest/geojson/dynamic-road-status/charge-point-data/v1/features"
NL_TARIFE = "https://opendata.ndw.nu/charging_point_tariffs_ocpi.json.gz"
NL_BOX = (50.70, 3.30, 53.60, 7.25)       # s, w, n, o (grob, inkl. Grenzsaum)
NL_MAX_KM = 15                            # Live-Daten nur im Nahbereich (API max. 1000 Treffer je Abfrage)
KACHEL = 0.1                              # Grad
CACHE_S = 55
VERALTET_TAGE = 7                         # DOT-NL meldet Stand der letzten Änderung – Säulen stehen oft tagelang frei
MWST_NL = 21

_kacheln: dict[tuple, tuple[float, list]] = {}
_tarife: dict = {"stand": 0, "daten": {}, "laeuft": False}
_sperre = asyncio.Lock()
UA = {"User-Agent": "HA-Auto/1.1 (+https://github.com/HGS2903/ha-auto)"}


def _schneidet_nl(s: float, w: float, n: float, o: float) -> bool:
    return not (n < NL_BOX[0] or s > NL_BOX[2] or o < NL_BOX[1] or w > NL_BOX[3])


def _tarif_auswerten(t: dict) -> dict | None:
    """OCPI-2.2.1-Tarif → {kwh, min, start, min_ab} brutto (Preise in OCPI ohne MwSt., Feld vat in %)."""
    kwh = minute = start = None
    min_ab = None
    for el in t.get("elements") or []:
        r = el.get("restrictions") or {}
        if r.get("start_time") or r.get("day_of_week") or r.get("max_kwh") or r.get("min_kwh"):
            # zeit- oder mengenabhängige Bestandteile: nur nehmen, wenn sonst nichts da ist
            if kwh is not None:
                continue
        for pc in el.get("price_components") or []:
            try:
                p = float(pc.get("price") or 0)
            except (TypeError, ValueError):
                continue
            vat = pc.get("vat")
            f = 1 + (float(vat) if vat is not None else MWST_NL) / 100
            typ = pc.get("type")
            if typ == "ENERGY" and kwh is None:
                kwh = p * f
            elif typ == "FLAT" and start is None:
                start = p * f
            elif typ in ("TIME", "PARKING_TIME") and minute is None and p > 0:
                minute = p * f / 60
                if r.get("min_duration"):
                    min_ab = round(float(r["min_duration"]) / 60)
    if kwh is None and not start:
        return None
    return {"kwh": round(kwh or 0, 4), "min": round(minute or 0, 4), "start": round(start or 0, 4),
            **({"min_ab": min_ab} if min_ab else {})}


def _tarife_lesen(roh: bytes) -> dict:
    daten = json.loads(gzip.decompress(roh))
    if isinstance(daten, dict):
        daten = daten.get("data") or daten.get("tariffs") or []
    aus = {}
    for t in daten:
        tid = t.get("id")
        if not tid:
            continue
        w = _tarif_auswerten(t)
        if w:
            aus[str(tid)] = w
    return aus


async def _tarife_holen(hass, session: aiohttp.ClientSession) -> None:
    if _tarife["laeuft"] or time.time() - _tarife["stand"] < 20 * 3600:
        return
    _tarife["laeuft"] = True
    try:
        async with session.get(NL_TARIFE, timeout=aiohttp.ClientTimeout(total=120), headers=UA) as a:
            a.raise_for_status()
            roh = await a.read()
        _tarife["daten"] = await hass.async_add_executor_job(_tarife_lesen, roh)
        _tarife["stand"] = time.time()
        _LOGGER.info("Twingo App: DOT-NL-Tarife geladen: %s (%s KB)", len(_tarife["daten"]), len(roh) // 1024)
    except (aiohttp.ClientError, TimeoutError, ValueError, OSError) as err:
        _LOGGER.warning("Twingo App: DOT-NL-Tarife nicht abrufbar: %s", err)
        _tarife["stand"] = time.time() - 19 * 3600     # in einer Stunde neu versuchen
    finally:
        _tarife["laeuft"] = False


async def _kachel(session, s, w, n, o, tiefe=0) -> list:
    k = (round(s, 4), round(w, 4), round(n, 4), round(o, 4))
    e = _kacheln.get(k)
    if e and time.time() - e[0] < CACHE_S:
        return e[1]
    params = {"bbox": f"{w:.4f},{s:.4f},{o:.4f},{n:.4f}"}
    async with session.get(NL_API, params=params, timeout=aiohttp.ClientTimeout(total=20), headers=UA) as a:
        if a.status == 429:
            await asyncio.sleep(1.5)
            return e[1] if e else []
        a.raise_for_status()
        d = await a.json(content_type=None)
    feats = d.get("features") or []
    if len(feats) >= 1000 and tiefe < 3:      # Obergrenze erreicht → vierteln
        ms, mw = (s + n) / 2, (w + o) / 2
        feats = []
        for t in ((s, w, ms, mw), (s, mw, ms, o), (ms, w, n, mw), (ms, mw, n, o)):
            feats += await _kachel(session, *t, tiefe + 1)
            await asyncio.sleep(0.12)
    _kacheln[k] = (time.time(), feats)
    if len(_kacheln) > 400:
        for alt in sorted(_kacheln, key=lambda x: _kacheln[x][0])[:200]:
            _kacheln.pop(alt, None)
    return feats


def _standort(f: dict, tarife: dict) -> dict | None:
    p = f.get("properties") or {}
    try:
        lon, lat = (f.get("geometry") or {}).get("coordinates")[:2]
    except (TypeError, ValueError):
        return None
    av = p.get("availabilities") or []
    typ2 = [a for a in av if a.get("connector_type") == "IEC_62196_T2"] or av
    total = sum(int(a.get("total") or 0) for a in typ2)
    frei = sum(int(a.get("available") or 0) for a in typ2)
    stand = p.get("last_updated")
    alt = True
    if stand:
        try:
            alt = time.time() - datetime.fromisoformat(str(stand).replace("Z", "+00:00")).timestamp() > VERALTET_TAGE * 86400
        except ValueError:
            pass
    adhoc = None
    ac = [a for a in typ2 if str(a.get("power_type", "")).startswith("AC")]
    for a in ac or typ2:
        for tid in a.get("tariff_ids") or []:
            if str(tid) in tarife:
                adhoc = {"ac": tarife[str(tid)]}
                break
        if adhoc:
            break
    kw = max((float(a.get("power_max") or 0) for a in typ2), default=0) / 1000
    s = {"lat": round(lat, 6), "lon": round(lon, 6), "op": p.get("operator_name") or p.get("owner_name") or "",
         "adr": p.get("address") or "", "frei": 0 if alt else frei, "belegt": 0 if alt else max(0, total - frei),
         "gestoert": 0, "unbekannt": total if alt else 0, "kw": round(kw) or None, "stand": stand, "veraltet": alt,
         "quelle": "DOT-NL", "register": False, "land": p.get("country") or "NLD"}
    if adhoc:
        s["adhoc"] = adhoc
        s["preisquelle"] = "DOT-NL (Ad-hoc-Tarif des Betreibers)"
    return s


async def nl_standorte(hass, session: aiohttp.ClientSession, lat: float, lon: float, km: float) -> list[dict]:
    km = min(km, NL_MAX_KM)
    dlat = km / 111.0
    dlon = km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    s, w, n, o = lat - dlat, lon - dlon, lat + dlat, lon + dlon
    if not _schneidet_nl(s, w, n, o):
        return []
    hass.async_create_background_task(_tarife_holen(hass, session), "twingo_app_dotnl_tarife")
    feats = []
    async with _sperre:
        try:
            i0, i1 = math.floor(s / KACHEL), math.floor(n / KACHEL)
            j0, j1 = math.floor(w / KACHEL), math.floor(o / KACHEL)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    ks, kw_ = i * KACHEL, j * KACHEL
                    if not _schneidet_nl(ks, kw_, ks + KACHEL, kw_ + KACHEL):
                        continue
                    neu = (ks, kw_) not in {(k[0], k[1]) for k in _kacheln}
                    feats += await _kachel(session, ks, kw_, ks + KACHEL, kw_ + KACHEL)
                    if neu:
                        await asyncio.sleep(0.12)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.warning("Twingo App: DOT-NL nicht abrufbar: %s", err)
    tarife = _tarife["daten"]
    aus, gesehen = [], set()
    for f in feats:
        if f.get("id") in gesehen:
            continue
        gesehen.add(f.get("id"))
        st = _standort(f, tarife)
        if st and s <= st["lat"] <= n and w <= st["lon"] <= o:
            aus.append(st)
    return aus
