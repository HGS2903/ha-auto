"""Ladesäulen aus OpenStreetMap (Overpass) – in Kacheln geladen und dauerhaft zwischengespeichert.

Die öffentlichen Overpass-Server sind oft überlastet. Deshalb wird das Gebiet in Kacheln (ca. 28 × 28 km)
zerlegt, die einzeln, nacheinander und im Hintergrund geladen und auf der HA-Festplatte gespeichert werden
(14 Tage gültig, nach 7 Tagen wird im Hintergrund aufgefrischt). Die App bekommt sofort alles, was schon da ist.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time

import aiohttp

from . import ausland

_LOGGER = logging.getLogger(__name__)
SERVER = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
NICHT_OEFFENTLICH = {"private", "no", "permit", "delivery", "employees", "residents"}
NUR_RAD = re.compile(r"e-?bike|pedelec|fahrrad|\brad\b|bike|v[eé]lo|fiets|fietsen|cykel|bicycle|roller|scooter|moped|motorrad|rollstuhl", re.I)


def _nur_rad(s: dict) -> bool:
    """Ladepunkte nur für E-Bikes/Roller (keine Typ-2-Steckdose eingetragen)."""
    return not s.get("t2") and bool(NUR_RAD.search(f"{s.get('n', '')} {s.get('br', '')}"))
KACHEL_LAT, KACHEL_LON = 0.25, 0.4
GUELTIG, AUFFRISCHEN = 14 * 86400, 7 * 86400
_kacheln: dict[str, dict] | None = None
_laeuft: asyncio.Task | None = None
_warteschlange: list[str] = []
_fehler: dict[str, float] = {}


def _anzahl(wert: str) -> int:
    if not wert or wert in ("no", "0"):
        return 0
    zahlen = re.findall(r"\d+", wert)
    return sum(int(z) for z in zahlen) if zahlen else 1


def _kompakt(el: dict) -> dict | None:
    t = el.get("tags") or {}
    if t.get("access") in NICHT_OEFFENTLICH:
        return None
    if t.get("motorcar") == "no" or (t.get("bicycle") in ("yes", "designated") and t.get("motorcar") != "yes" and not t.get("socket:type2")):
        return None
    lat = el.get("lat") or (el.get("center") or {}).get("lat")
    lon = el.get("lon") or (el.get("center") or {}).get("lon")
    if lat is None or lon is None:
        return None
    sockets = {k: v for k, v in t.items() if re.fullmatch(r"socket:[a-z0-9_]+", k)}
    typ2 = sum(_anzahl(v) for k, v in sockets.items() if k in ("socket:type2", "socket:type2_cable"))
    andere = [k[7:] for k, v in sockets.items() if k not in ("socket:type2", "socket:type2_cable") and _anzahl(v)]
    if sockets and not typ2:
        return None  # nur andere Stecker (z. B. nur CCS/Tesla) – für das Auto nicht nutzbar
    adresse = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
    ort = " ".join(x for x in (t.get("addr:postcode"), t.get("addr:city")) if x)
    return {
        "id": f"{el.get('type', 'n')[0]}{el.get('id')}", "lat": round(lat, 6), "lon": round(lon, 6),
        "n": t.get("name") or "", "op": t.get("operator") or t.get("network") or t.get("brand") or "",
        "br": " ".join(x for x in (t.get("brand"), t.get("network"), t.get("operator")) if x),
        "adr": ", ".join(x for x in (adresse, ort) if x), "t2": typ2 if sockets else None,
        "kw": t.get("socket:type2:output") or t.get("socket:type2_cable:output") or "", "and": andere,
        "cap": t.get("capacity") or "", "fee": t.get("fee") or "", "pr": t.get("charge") or t.get("charge:conditional") or "",
        "oh": t.get("opening_hours") or "", "acc": t.get("access") or "",
    }


def _pfad(hass) -> str:
    return hass.config.path(".storage", "ha_auto_ladesaeulen.json")


def _lesen(pfad):
    try:
        with open(pfad, encoding="utf-8") as datei:
            return json.load(datei)
    except (OSError, ValueError):
        return {}


def _schreiben(pfad, daten):
    tmp = pfad + ".tmp"
    with open(tmp, "w", encoding="utf-8") as datei:
        json.dump(daten, datei, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, pfad)


def _ganz_deutschland(schluessel: str) -> bool:
    """Kachel liegt vollständig sicher in Deutschland (Raster aus ausland.py, 5×5 Punkte geprüft)."""
    from . import ausland  # noqa: PLC0415
    i, j = (int(x) for x in schluessel.split("_"))
    return all(ausland.lage(i * KACHEL_LAT + a * KACHEL_LAT / 4, j * KACHEL_LON + b * KACHEL_LON / 4) == 1
               for a in range(5) for b in range(5))


def _kacheln_fuer(lat, lon, km):
    dlat = km / 111.0
    dlon = km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    i0, i1 = math.floor((lat - dlat) / KACHEL_LAT), math.floor((lat + dlat) / KACHEL_LAT)
    j0, j1 = math.floor((lon - dlon) / KACHEL_LON), math.floor((lon + dlon) / KACHEL_LON)
    mitte_i, mitte_j = lat / KACHEL_LAT, lon / KACHEL_LON
    liste = [f"{i}_{j}" for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)]
    liste.sort(key=lambda k: (int(k.split("_")[0]) + 0.5 - mitte_i) ** 2 + (int(k.split("_")[1]) + 0.5 - mitte_j) ** 2)
    return liste  # nächste Kacheln zuerst


async def _kachel_laden(session, schluessel):
    i, j = (int(x) for x in schluessel.split("_"))
    s, w = i * KACHEL_LAT, j * KACHEL_LON
    abfrage = (f'[out:json][timeout:60];nwr["amenity"="charging_station"]'
               f"({s:.4f},{w:.4f},{s + KACHEL_LAT:.4f},{w + KACHEL_LON:.4f});out center tags qt;")
    letzter = ""
    for runde in range(2):
        for url in SERVER:
            try:
                async with session.post(url, data={"data": abfrage}, timeout=aiohttp.ClientTimeout(total=80),
                                        headers={"User-Agent": "HA-Auto/1.1 (+https://github.com/HGS2903/ha-auto)"}) as antwort:
                    text = await antwort.text()
                    if antwort.status != 200:
                        letzter = f"{url}: HTTP {antwort.status}"
                        continue
                roh = json.loads(text)
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                letzter = f"{url}: {type(err).__name__}"
                continue
            if roh.get("remark") and "error" in roh.get("remark", "").lower():
                letzter = f"{url}: {roh['remark'][:80]}"
                continue
            return [k for k in (_kompakt(e) for e in roh.get("elements", [])) if k]
        await asyncio.sleep(10 + 20 * runde)
    raise ConnectionError(letzter)


async def _abarbeiten(hass, session):
    pfad = _pfad(hass)
    geaendert = 0
    while _warteschlange:
        schluessel = _warteschlange.pop(0)
        try:
            liste = await _kachel_laden(session, schluessel)
        except ConnectionError as err:
            _fehler[schluessel] = time.time()
            _LOGGER.info("HA Auto: Ladesäulen-Kachel %s nicht ladbar: %s", schluessel, err)
            continue
        _kacheln[schluessel] = {"t": int(time.time()), "l": liste}
        _fehler.pop(schluessel, None)
        geaendert += 1
        if geaendert % 4 == 0:
            await hass.async_add_executor_job(_schreiben, pfad, _kacheln)
        await asyncio.sleep(1.5)
    if geaendert:
        await hass.async_add_executor_job(_schreiben, pfad, _kacheln)


async def holen(hass, session: aiohttp.ClientSession, lat: float, lon: float, km: float) -> dict:
    global _kacheln, _laeuft
    km = max(5.0, min(150.0, km))
    if _kacheln is None:
        _kacheln = await hass.async_add_executor_job(_lesen, _pfad(hass))
    jetzt = time.time()
    # Seit 30.12.2026: OpenStreetMap nur noch im Ausland ohne amtliche Daten → Kacheln ganz in Deutschland gar nicht laden
    noetig = [k for k in _kacheln_fuer(lat, lon, km) if not _ganz_deutschland(k)]
    fehlend, alt = [], []
    for k in noetig:
        eintrag = _kacheln.get(k)
        if not eintrag or jetzt - eintrag["t"] > GUELTIG:
            fehlend.append(k)
        elif jetzt - eintrag["t"] > AUFFRISCHEN:
            alt.append(k)
    for k in fehlend + alt:
        if k not in _warteschlange and jetzt - _fehler.get(k, 0) > 600:
            _warteschlange.append(k)
    if _warteschlange and (_laeuft is None or _laeuft.done()):
        _laeuft = hass.async_create_background_task(_abarbeiten(hass, session), "ha_auto_ladesaeulen")
    grenze = km / 111.0
    liste, gesehen = [], set()
    for k in noetig:
        for s in (_kacheln.get(k) or {}).get("l", []):
            if s["id"] in gesehen or _nur_rad(s):
                continue
            for feld in ("op", "br"):  # OSM-Verweise wie „wikipedia=hu:…“ sind keine Namen
                if "=" in (s.get(feld) or ""):
                    s = {**s, feld: " ".join(w for w in s[feld].split() if "=" not in w)}
            dy = s["lat"] - lat
            dx = (s["lon"] - lon) * math.cos(math.radians(lat))
            if dx * dx + dy * dy <= grenze * grenze:
                gesehen.add(s["id"])
                if not ausland.sicher_deutschland(s["lat"], s["lon"]):
                    s = {**s, "ausl": True}     # Ausland/Grenzsaum: Register-Filter gilt nicht
                liste.append(s)
    offen = sum(1 for k in fehlend if k not in _kacheln)
    return {"stand": int(jetzt), "km": km, "kacheln": len(noetig), "fehlend": offen,
            "status": "laedt" if offen and _warteschlange else "fertig", "anzahl": len(liste), "ladesaeulen": liste,
            **({"fehler": "Ladesäulen-Server gerade überlastet – es wird weiter versucht"} if offen and not liste else {})}
