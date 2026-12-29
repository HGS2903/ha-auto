"""Realistische Reichweite des Twingo nach echten Straßen und Höhenmetern.

Für 36 Himmelsrichtungen wird je eine Route (Valhalla, OpenStreetMap) mit Höhenprofil (alle 200 m) geholt.
Entlang der Route wird der Akku „verbraucht“: jeder Kilometer kostet einen Kilometer Reichweite, jeder Meter
bergauf zusätzlich Energie für die Höhe, bergab wird ein Teil zurückgewonnen. Wo das Budget (Reichweite laut
Renault minus Sicherheitsabschlag) aufgebraucht ist, liegt der Rand der Fläche.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time

import aiohttp

_LOGGER = logging.getLogger(__name__)
VALHALLA = ["https://valhalla1.openstreetmap.de/route", "https://valhalla2.openstreetmap.de/route"]
RICHTUNGEN = 36
MASSE_KG = 1250          # Twingo ZE (≈ 1170 kg) + Fahrer
WIRKUNG_BERGAUF = 0.85   # Akku → Rad
REKUPERATION = 0.55      # zurückgewonnener Anteil der Lageenergie bergab
KWH_JE_PROZENT = 0.19    # nutzbare Akku-kWh je % (Renault-Ladehistorie)
TEMPO_BEZUG = 60.0       # km/h, bei dem der Renault-Verbrauch gilt (gemischtes Fahren)
# Ein E-Auto fährt mit Reichweite im Blick lieber kurz und Landstraße statt Autobahn-Umweg
# Je Ziel werden mehrere Routen geholt und die mit dem geringsten Stromverbrauch genommen
# Nur befestigte, normale Straßen: keine Feld-/Waldwege, keine Schotterpisten, Wohnstraßen möglichst meiden
_STRASSE = {"top_speed": 120, "exclude_unpaved": True, "use_tracks": 0.0, "use_living_streets": 0.1}
ROUTE_VARIANTEN = [({**_STRASSE, "use_highways": 0.1}, 2),   # Landstraße bevorzugt + 2 Alternativen
                   ({**_STRASSE, "shortest": True}, 0),       # kürzeste Strecke
                   (dict(_STRASSE), 0)]                       # schnellste (meist Autobahn)
LUFT_ANTEIL = 0.20       # Anteil des Luftwiderstands am Verbrauch bei TEMPO_BEZUG
_CACHE: dict[tuple, tuple[float, dict]] = {}
_LAUFEND: dict[tuple, asyncio.Task] = {}
CACHE_SEKUNDEN = 6 * 3600


def _polyline6(text: str) -> list[tuple[float, float]]:
    punkte, i, lat, lon = [], 0, 0, 0
    while i < len(text):
        for achse in (0, 1):
            ergebnis, verschiebung = 0, 0
            while True:
                b = ord(text[i]) - 63
                i += 1
                ergebnis |= (b & 0x1F) << verschiebung
                verschiebung += 5
                if b < 0x20:
                    break
            wert = ~(ergebnis >> 1) if ergebnis & 1 else ergebnis >> 1
            if achse == 0:
                lat += wert
            else:
                lon += wert
        punkte.append((lat / 1e6, lon / 1e6))
    return punkte


def _abstand(a, b) -> float:
    r = 6371.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _ziel(lat, lon, richtung_grad, km):
    r = 6371.0
    d, b = km / r, math.radians(richtung_grad)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), math.degrees(l2)


def _punkt_bei(form, km):
    """Punkt auf der Routenform nach km Strecke."""
    gesamt = 0.0
    for a, b in zip(form, form[1:]):
        s = _abstand(a, b)
        if gesamt + s >= km and s > 0:
            f = (km - gesamt) / s
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        gesamt += s
    return form[-1]


def _route_aus(trip):
    bein = trip["legs"][0]
    tempo, bis = [], 0.0
    for m in bein.get("maneuvers") or []:
        if m.get("length"):
            bis += m["length"]
            tempo.append((bis, min(120.0, 3600 * m["length"] / max(m.get("time") or 1, 1))))
    return {"laenge": bein["summary"]["length"], "zeit": bein["summary"].get("time") or 0, "form": _polyline6(bein["shape"]),
            "hoehe": bein.get("elevation") or [], "tempo": tempo}


async def _route_variante(session, start, ziel, optionen, alternativen):
    anfrage = {"locations": [{"lat": start[0], "lon": start[1]}, {"lat": ziel[0], "lon": ziel[1], "radius": 3000}],
               "costing": "auto", "elevation_interval": 200, "directions_type": "maneuvers",
               "costing_options": {"auto": dict(optionen)}}
    if alternativen:
        anfrage["alternates"] = alternativen
    letzter = "unbekannt"
    for versuch in range(4):
        url = VALHALLA[versuch % len(VALHALLA)] if versuch >= 2 else VALHALLA[0]
        try:
            async with session.post(url, json=anfrage, timeout=aiohttp.ClientTimeout(total=45),
                                    headers={"User-Agent": "HA-Auto/1.1 (+https://github.com/HGS2903/ha-auto)"}) as antwort:
                status = antwort.status
                text = await antwort.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            letzter = f"{url}: {type(err).__name__} {err}"
            await asyncio.sleep(2)
            continue
        try:
            daten = json.loads(text)
        except ValueError:
            letzter = f"{url}: HTTP {status} {text[:120]}"
            await asyncio.sleep(3 if status == 429 else 1)
            continue
        if "trip" in daten:
            return [_route_aus(daten["trip"])] + [_route_aus(a["trip"]) for a in daten.get("alternates") or [] if "trip" in a]
        if daten.get("error_code") in (170, 171, 442, 443):  # kein Weg / keine Straße in der Nähe
            return []
        letzter = f"{url}: HTTP {status} {str(daten)[:160]}"
        await asyncio.sleep(3 if status == 429 else 1)
    raise ConnectionError(letzter)


async def _route(session, start, ziel, pause=0.0):
    """Alle Routenvarianten zu einem Ziel (Liste, leer = keine Straße erreichbar)."""
    routen, fehler = [], None
    for optionen, alternativen in ROUTE_VARIANTEN:
        try:
            routen += await _route_variante(session, start, ziel, optionen, alternativen)
        except ConnectionError as err:
            fehler = err
        if pause:
            await asyncio.sleep(pause)
    if not routen and fehler:
        raise fehler
    return routen


def _glaetten(hoehe):
    """Höhenprofil über ~1 km glätten: Die Geländedaten zeigen unter Talbrücken und in Einschnitten
    den Talboden bzw. den Berg statt der Fahrbahn – das würde sonst zu viele Höhenmeter ergeben."""
    werte = [h for h in hoehe if h is not None]
    if len(werte) < 3:
        return hoehe
    letzte, voll = werte[0], []
    for h in hoehe:
        letzte = h if h is not None else letzte
        voll.append(letzte)
    n = len(voll)
    return [sum(voll[max(0, i - 2):min(n, i + 3)]) / (min(n, i + 3) - max(0, i - 2)) for i in range(n)]


def _tempo_faktor(kmh):
    """Mehr-/Minderverbrauch je km gegenüber TEMPO_BEZUG (Luftwiderstand ~ v²). 120 km/h ≈ ×1,6, 50 km/h ≈ ×0,94."""
    kmh = max(kmh, 50.0)  # langsamer spart nicht mehr: Kurven, Bremsen und Anfahren fressen den Vorteil auf
    r = (kmh / TEMPO_BEZUG) ** 2
    return (1 - LUFT_ANTEIL + LUFT_ANTEIL * r) / 1.0


def _tempo_bei(tempo, km):
    for bis, kmh in tempo:
        if km < bis:
            return kmh
    return tempo[-1][1] if tempo else TEMPO_BEZUG


def _auswerten(route, budget, k_auf, k_ab):
    """Wie weit kommt man auf dieser Route? Ergebnis: (km Straße, Rest-Budget, Höhe auf, Höhe ab)."""
    hoehe, laenge, rest = _glaetten(route["hoehe"]), route["laenge"], budget
    auf = ab = 0.0
    if len(hoehe) < 2:
        f = sum(_tempo_faktor(v) * (b - a) for (a, _), (b, v) in zip([(0.0, 0)] + (route.get("tempo") or [])[:-1], route.get("tempo") or [])) / laenge if route.get("tempo") and laenge else 1.0
        return min(laenge, budget / f), max(0.0, budget - laenge * f), 0.0, 0.0
    for i in range(1, len(hoehe)):
        d0, d1 = (i - 1) * 0.2, min(i * 0.2, laenge)
        if d1 <= d0:
            break
        dh = (hoehe[i] or 0) - (hoehe[i - 1] or 0)
        kosten = (d1 - d0) * _tempo_faktor(_tempo_bei(route.get("tempo") or [], d0)) + k_auf * max(0.0, dh) - k_ab * max(0.0, -dh)
        kosten = max(kosten, 0.0)  # bergab nie mehr als „kostenlos“ rechnen
        if kosten >= rest:
            return d0 + (d1 - d0) * (rest / kosten if kosten else 1), 0.0, auf, ab
        rest -= kosten
        auf += max(0.0, dh)
        ab += max(0.0, -dh)
    return laenge, rest, auf, ab


def _verlaengern(lat, lon, punkt, km, rest):
    """Ziel der Route erreicht, aber Akku übrig: Rand um den Rest weiter nach außen schieben.
    Rest (km ebene Strecke) → Luftlinie über das Verhältnis Luftlinie/Straße dieser Route (Umwegfaktor)."""
    if rest <= 0 or km <= 0:
        return punkt
    luft = _abstand((lat, lon), punkt)
    if luft < 0.5:
        return punkt
    zusatz = rest * min(1.0, luft / km)
    # Richtung vom Start zum erreichten Punkt
    p1, p2 = math.radians(lat), math.radians(punkt[0])
    dl = math.radians(punkt[1] - lon)
    peil = math.degrees(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)))
    return _ziel(lat, lon, peil, luft + zusatz)


async def _strahl(session, sem, lat, lon, richtung, budget, k_auf, k_ab):
    weite, letzter = budget, None
    for _versuch in range(3):
        ziel = _ziel(lat, lon, richtung, weite)
        async with sem:
            routen = await _route(session, (lat, lon), ziel, pause=1.1)  # fairer Umgang mit dem freien Routing-Server
        if not routen:
            weite *= 0.8
            continue
        beste = None
        for route in routen:
            km, rest, auf, ab = _auswerten(route, budget, k_auf, k_ab)
            punkt = _punkt_bei(route["form"], km)
            wert = (round(_abstand((lat, lon), punkt), 1), rest)
            if beste is None or wert > beste[0]:
                beste = (wert, km, rest, auf, ab, punkt)
        _, km, rest, auf, ab, punkt = beste
        # Bisher endete der Strahl hier am Routenziel, obwohl noch bis zu 12 % Budget übrig waren → Rand zu nah.
        # Jetzt: den Rest als zusätzliche Luftlinie anhängen (z. B. lange Gefällestrecken).
        weiter = _verlaengern(lat, lon, punkt, km, rest)
        if rest > 0.12 * budget and weite < budget * 1.6:
            weite *= 1.35  # Ziel erreicht, Akku reicht weiter → weiter draußen nochmal
            letzter = {"richtung": richtung, "punkt": weiter, "km": round(km + rest, 1), "luft": round(_abstand((lat, lon), weiter), 1),
                       "auf": round(auf), "ab": round(ab), "ende": True}
            continue
        return {"richtung": richtung, "punkt": weiter, "km": round(km + rest, 1), "luft": round(_abstand((lat, lon), weiter), 1),
                "auf": round(auf), "ab": round(ab), "ende": False, "rest_verlaengert": round(rest, 1)}
    return letzter


async def _rechnen(session, lat, lon, akku, reichweite, toleranz):
    energie = akku * KWH_JE_PROZENT                      # kWh im Akku
    verbrauch = energie / reichweite                     # kWh je km (aus Renault-Reichweite)
    budget = reichweite * (1 - toleranz)                 # km „ebene Strecke“
    lage = MASSE_KG * 9.81 / 3.6e6                       # kWh je Höhenmeter
    k_auf, k_ab = lage / WIRKUNG_BERGAUF / verbrauch, lage * REKUPERATION / verbrauch
    sem = asyncio.Semaphore(1)
    strahlen = await asyncio.gather(*(_strahl(session, sem, lat, lon, i * 360 / RICHTUNGEN, budget, k_auf, k_ab)
                                      for i in range(RICHTUNGEN)), return_exceptions=True)
    gut = [s for s in strahlen if isinstance(s, dict)]
    fehler = [str(s) for s in strahlen if isinstance(s, Exception)]
    if len(gut) < RICHTUNGEN / 3:
        raise ConnectionError("; ".join(fehler[:3]) or "zu wenige Routen")
    gut.sort(key=lambda s: s["richtung"])
    return {"stand": int(time.time()), "akku": akku, "reichweite": reichweite, "toleranz": toleranz, "budget": round(budget, 1),
            "verbrauch_kwh_100km": round(verbrauch * 100, 1), "polygon": [[round(s["punkt"][0], 5), round(s["punkt"][1], 5)] for s in gut],
            "strahlen": [{k: v for k, v in s.items() if k != "punkt"} for s in gut],
            "km_luft_min": min(s["luft"] for s in gut), "km_luft_max": max(s["luft"] for s in gut),
            "km_strasse_mittel": round(sum(s["km"] for s in gut) / len(gut), 1), "fehlend": RICHTUNGEN - len(gut)}


async def holen(session, lat: float, lon: float, akku: float, reichweite: float, toleranz: float = 0.15) -> dict:
    schluessel = (round(lat, 3), round(lon, 3), int(akku), int(reichweite), round(toleranz, 2))
    jetzt = time.time()
    if schluessel in _CACHE and jetzt - _CACHE[schluessel][0] < CACHE_SEKUNDEN:
        return _CACHE[schluessel][1]
    aufgabe = _LAUFEND.get(schluessel)
    if aufgabe is None:
        async def ausfuehren():
            try:
                daten = await _rechnen(session, lat, lon, akku, reichweite, toleranz)
                _CACHE[schluessel] = (time.time(), daten)
                _LOGGER.debug("Twingo App: Reichweite berechnet (%s Strahlen)", len(daten["polygon"]))
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Twingo App: Reichweite nicht berechenbar: %s", err)
                _CACHE[schluessel] = (time.time() - CACHE_SEKUNDEN + 300, {"fehler": str(err)})
            finally:
                _LAUFEND.pop(schluessel, None)
        _LAUFEND[schluessel] = asyncio.get_running_loop().create_task(ausfuehren())
    return {"status": "rechnet"}


async def ziel_pruefen(session, lat, lon, akku, reichweite, ziele, toleranz=0.15):
    """Diagnose: Energiebilanz der Route zu einzelnen Zielen (für Tests)."""
    energie = akku * KWH_JE_PROZENT
    verbrauch = energie / reichweite
    lage = MASSE_KG * 9.81 / 3.6e6
    k_auf, k_ab = lage / WIRKUNG_BERGAUF / verbrauch, lage * REKUPERATION / verbrauch
    ergebnis = []
    for name, zlat, zlon in ziele:
        routen = await _route(session, (lat, lon), (zlat, zlon), pause=1.1)
        if not routen:
            ergebnis.append({"ziel": name, "fehler": "keine Route"})
            continue
        bewertet = sorted(((10000.0 - _auswerten(r, 10000.0, k_auf, k_ab)[1], r) for r in routen), key=lambda x: x[0])
        kosten, route = bewertet[0]
        km, rest, auf, ab = _auswerten(route, 10000.0, k_auf, k_ab)
        varianten = [(round(r["laenge"], 1), round(k * verbrauch / KWH_JE_PROZENT, 1)) for k, r in bewertet]
        hoehe = [h for h in route["hoehe"] if h is not None]
        t = route.get("tempo") or []
        zeit_h = sum((b - a) / v for (a, _), (b, v) in zip([(0.0, 0)] + t[:-1], t) if v)
        ergebnis.append({"ziel": name, "km": round(route["laenge"], 1), "auf": round(auf), "ab": round(ab),
                         "kmh": round(route["laenge"] / zeit_h) if zeit_h else None,
                         "start_m": round(hoehe[0]) if hoehe else None, "ziel_m": round(hoehe[-1]) if hoehe else None,
                         "kosten_km_eben": round(kosten, 1), "budget": round(reichweite * (1 - toleranz), 1),
                         "kwh": round(kosten * verbrauch, 2), "akku_prozent": round(kosten * verbrauch / KWH_JE_PROZENT, 1),
                         "varianten_km_prozent": varianten})
        await asyncio.sleep(1.1)
    return {"verbrauch_kwh_100km": round(verbrauch * 100, 1), "k_auf_km_je_m": round(k_auf, 4), "k_ab_km_je_m": round(k_ab, 4), "ziele": ergebnis}
