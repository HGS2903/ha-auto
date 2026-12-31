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
        _LOGGER.warning("HA Auto: DOT-NL-Fehler: %s", err)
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
        _LOGGER.warning("HA Auto: Belegung (MobiData BW) nicht abrufbar: %s", err)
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
        _LOGGER.warning("HA Auto: Mobilithek-Daten nicht lesbar: %s", err)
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
        if m.get("stecker"):
            bester["stecker"] = m["stecker"]
        if m.get("evse"):
            bester["evse"] = m["evse"]   # Ladepunkt-Nummern (EVSE-IDs) mit Status
        if not m["veraltet"] and (bester.get("veraltet") or (m["stand"] or "") >= (bester.get("stand") or "")):
            for f in ("frei", "belegt", "gestoert", "unbekannt", "stand", "veraltet", "quelle"):
                bester[f] = m[f]
    return {**ergebnis, "standorte": liste,
            "quelle": (ergebnis.get("quelle") or "") + " + Mobilithek (AFIR-Daten der Betreiber)"}


def evse_codes(evse) -> str:
    """Betreiber-Codes aus den Ladepunkt-Nummern: „DE*AEG*E00041*001“ → „de*aeg“ (für die Tarif-Zuordnung)."""
    codes = []
    for e in evse or []:
        nr = str(e[0] if isinstance(e, (list, tuple)) else e).replace(" ", "")
        teile = nr.split("*") if "*" in nr else [nr[:2], nr[2:5]] if len(nr) >= 6 else []   # „DESLGE001502“ = DE*SLG*E001502
        if len(teile) >= 2 and len(teile[0]) == 2:
            c = (teile[0] + "*" + teile[1]).lower()
            if c not in codes:
                codes.append(c)
    return " ".join(codes)


def nur_registriert(osm: list[dict], standorte: list[dict], max_m: float = 100.0) -> list[dict]:
    """Ladesäulen nur aus amtlichen bzw. Betreiber-Quellen (seit 30.12.2026, Wunsch: OSM ist zu oft falsch):
    Mobilithek, MobiData BW (Live-Daten) und Ladesäulenregister der BNetzA, in den Niederlanden DOT-NL.
    OpenStreetMap-Säulen bleiben nur im Ausland ohne solche Daten (z. B. Belgien), wenn ≤ 80 m kein amtlicher Standort liegt.
    Amtliche Standorte werden untereinander ≤ 50 m zusammengefasst (Live-Quellen vor Register)."""
    def schluessel(la, lo):
        return math.floor(la * 500), math.floor(lo * 300)

    def nah(a, b, m):
        return math.hypot((a["lat"] - b["lat"]) * 111000, (a["lon"] - b["lon"]) * 70000) <= m

    amtlich: list[dict] = []
    raster: dict[tuple[int, int], list[dict]] = {}
    for b in sorted(standorte or [], key=lambda x: (x.get("register", False), not x.get("adhoc"))):
        a, c = schluessel(b["lat"], b["lon"])
        doppelt = next((x for i in (-1, 0, 1) for j in (-1, 0, 1) for x in raster.get((a + i, c + j), []) if nah(x, b, 50)), None)
        if doppelt is not None:
            # Register nennt den eigentlichen Betreiber (z. B. Mark-E), Live-Daten oft nur die Plattform (z. B. Ladenetz)
            if b.get("register") and b.get("op") and not doppelt.get("reg_op") and b["op"].lower() not in (doppelt.get("op") or "").lower():
                doppelt["reg_op"] = b["op"]
            if b.get("evse") and not doppelt.get("evse"):
                doppelt["evse"] = b["evse"]
            if b.get("stecker") and not doppelt.get("stecker"):
                doppelt["stecker"] = b["stecker"]
            continue
        b = dict(b)
        amtlich.append(b)
        raster.setdefault((a, c), []).append(b)
    aus = []
    from . import ausland  # noqa: PLC0415
    for s in osm:
        if not (s.get("ausl") or not ausland.sicher_deutschland(s["lat"], s["lon"])):
            continue                          # Deutschland: nur amtliche Daten
        a, c = schluessel(s["lat"], s["lon"])
        if any(nah(x, s, 80) for i in (-1, 0, 1) for j in (-1, 0, 1) for x in raster.get((a + i, c + j), [])):
            continue                          # Ausland mit amtlichem Standort daneben (z. B. NL): der gilt
        aus.append(s)
    for b in amtlich:
        k = (round(b["lat"], 4), round(b["lon"], 4))
        punkte = b.get("frei", 0) + b.get("belegt", 0) + b.get("gestoert", 0) + b.get("unbekannt", 0)
        kw = b.get("kw")
        stecker = list(b.get("stecker") or [])
        geschaetzt = not stecker
        if geschaetzt:   # keine Angabe: bis 43 kW nach AFIR Typ 2, darüber meist CCS
            stecker = ["typ2"] if not kw or kw <= 43 else ["ccs"]
        aus.append({"id": f"r{k[0]}_{k[1]}", "lat": b["lat"], "lon": b["lon"], "n": b.get("reg_op") or b.get("op") or "Ladesäule",
                    "op": b.get("reg_op") or b.get("op") or "", "br": b.get("op") or "", "adr": b.get("adr") or "",
                    # AC bis 43 kW hat nach AFIR Typ 2; darüber kann es eine reine DC-Säule sein → unbekannt
                    "t2": (punkte or 1) if "typ2" in stecker else (0 if not geschaetzt else None),
                    "stecker": stecker, "stecker_geschaetzt": geschaetzt,
                    "kw": f"{kw} kW" if kw else "", "and": [], "cap": str(punkte or ""),
                    "fee": "", "pr": "", "oh": "", "acc": "yes", "register": bool(b.get("register")),
                    "amtlich": True, "quelle": b.get("preisquelle") or b.get("quelle") or "",
                    "evse": b.get("evse") or [], "ec": evse_codes(b.get("evse"))})
    from . import konfig  # noqa: PLC0415
    return [s for s in aus if konfig.stecker_passt(s)]   # nur Säulen mit den Steckern des Autos
