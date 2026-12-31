"""Routenplanung mit Ladestopps für das Auto.

Ablauf: Routenvarianten holen (Landstraße + Alternativen, kürzeste, schnellste), je Variante den Verbrauch aus
Strecke, Höhenprofil und Tempo rechnen und bei Bedarf Ladestopps an Typ-2-Säulen entlang der Route einplanen.
Gewählt wird die sparsamste Variante – außer die schnellste ist inklusive Ladezeit mindestens 40 Minuten schneller.
"""
from __future__ import annotations

import asyncio
import logging
import time

from . import konfig, ladesaeulen
from .reichweite import (KWH_JE_PROZENT, MASSE_KG, REKUPERATION, ROUTE_VARIANTEN, WIRKUNG_BERGAUF, _abstand, _glaetten,
                         _route, _route_variante, _tempo_bei, _tempo_faktor)

_LOGGER = logging.getLogger(__name__)
SICHERHEIT = 1.15          # Verbrauch wird mit 15 % Aufschlag gerechnet (wie bei der Reichweitenkarte)
MIN_ANKUNFT = 10.0         # % Akku, mit denen man mindestens ankommen soll (am Ziel und an jeder Säule)
LADEN_MAX = 100.0
MAX_STOPPS = 8
ZEIT_VORTEIL = 40 * 60     # so viel schneller muss die schnellste Route sein, damit sie gewählt wird
LADE_KW_STANDARD, LADE_KW_MAX, LADE_WIRKUNG = 11.0, 22.0, 0.9
NEBENZEIT = 6 * 60         # Anfahren, Anstecken, Freischalten je Ladestopp
AUSSCHLUSS: list[tuple[float, float]] = []   # Säulen, die nicht gewählt werden dürfen (z. B. gerade belegt)
SUCH_KM_ROUTE = 2.5        # Säule höchstens so weit (Luftlinie) neben der Route
CACHE_SEKUNDEN = 20 * 60
_cache: dict[str, dict] = {}
_aufgaben: dict[str, asyncio.Task] = {}


def _faktoren(akku, reichweite):
    verbrauch = akku * KWH_JE_PROZENT / reichweite                  # kWh je km „eben“ (Renault-Reichweite)
    lage = MASSE_KG * 9.81 / 3.6e6
    return verbrauch, lage / WIRKUNG_BERGAUF / verbrauch, lage * REKUPERATION / verbrauch


def _profil(route, k_auf, k_ab):
    """Kumulierte Kosten (km „eben“) alle 200 m: Liste von (km, kosten)."""
    hoehe, laenge = _glaetten(route["hoehe"]), route["laenge"]
    tempo = route.get("tempo") or []
    punkte, summe = [(0.0, 0.0)], 0.0
    if len(hoehe) < 2:
        schritte = max(1, int(laenge / 0.2))
        for i in range(1, schritte + 1):
            d0, d1 = (i - 1) * laenge / schritte, i * laenge / schritte
            summe += (d1 - d0) * _tempo_faktor(_tempo_bei(tempo, d0))
            punkte.append((d1, summe))
        return punkte
    for i in range(1, len(hoehe)):
        d0, d1 = (i - 1) * 0.2, min(i * 0.2, laenge)
        if d1 <= d0:
            break
        dh = (hoehe[i] or 0) - (hoehe[i - 1] or 0)
        summe += max(0.0, (d1 - d0) * _tempo_faktor(_tempo_bei(tempo, d0)) + k_auf * max(0.0, dh) - k_ab * max(0.0, -dh))
        punkte.append((d1, summe))
    if punkte[-1][0] < laenge:  # Rest ohne Höhendaten
        summe += (laenge - punkte[-1][0]) * _tempo_faktor(_tempo_bei(tempo, punkte[-1][0]))
        punkte.append((laenge, summe))
    return punkte


def _prozent(kosten_km, verbrauch):
    return kosten_km * verbrauch / KWH_JE_PROZENT * SICHERHEIT


def _km_entlang(form):
    werte, summe = [0.0], 0.0
    for a, b in zip(form, form[1:]):
        summe += _abstand(a, b)
        werte.append(summe)
    return werte


def _vereinfachen(form, max_punkte=1200):
    if len(form) <= max_punkte:
        return [[round(a, 5), round(b, 5)] for a, b in form]
    schritt = len(form) / max_punkte
    auswahl = [form[int(i * schritt)] for i in range(max_punkte)] + [form[-1]]
    return [[round(a, 5), round(b, 5)] for a, b in auswahl]


def _sparsamste(routen, k_auf, k_ab):
    return min(routen, key=lambda r: _profil(r, k_auf, k_ab)[-1][1]) if routen else None


async def _saeule_suchen(hass, session, route, km_bis, km_von):
    """Typ-2-Säule möglichst weit vorn zwischen km_von und km_bis, höchstens SUCH_KM_ROUTE neben der Route."""
    form = route["form"]
    entlang = _km_entlang(form)
    if entlang[-1] > 0:  # auf die Routenlänge skalieren, damit km zum Verbrauchsprofil passen
        entlang = [k * route["laenge"] / entlang[-1] for k in entlang]
    idx = [i for i, k in enumerate(entlang) if km_von <= k <= km_bis][::4] or [min(range(len(entlang)), key=lambda i: abs(entlang[i] - km_bis))]
    mitte = form[idx[len(idx) // 2]]
    radius = max(_abstand(mitte, form[idx[0]]), _abstand(mitte, form[idx[-1]])) + SUCH_KM_ROUTE + 1
    daten = await ladesaeulen.holen(hass, session, mitte[0], mitte[1], radius)
    beste = None
    alle = daten.get("ladesaeulen", [])
    # nur öffentlich zugängliche Säulen (Ladesäulenregister / Live-Daten / Mobilithek), wie Karte und Android Auto
    from . import belegung  # noqa: PLC0415
    try:
        reg = belegung.mit_mobilithek(hass, await belegung.holen(session, mitte[0], mitte[1], radius, hass),
                                      mitte[0], mitte[1], radius)
        alle = belegung.nur_registriert(alle, reg.get("standorte") or [])
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("HA Auto Route: Register-Abgleich nicht möglich, alle Säulen genutzt: %s", err)
    bestaetigt = [s for s in alle if s.get("t2")]
    # nur Säulen mit eingetragenem Typ-2-Anschluss – Säulen ohne Steckerangabe nur, wenn es keine anderen gibt
    for s in (bestaetigt or [s for s in alle if s.get("t2") is None]):
        if not konfig.stecker_passt(s):
            continue
        p = (s["lat"], s["lon"])
        if any(_abstand(p, x) < 0.15 for x in AUSSCHLUSS):
            continue
        nah = min(idx, key=lambda i: _abstand(p, form[i]))
        abstand = _abstand(p, form[nah])
        if abstand > SUCH_KM_ROUTE:
            continue
        try:
            kw = float(str(s.get("kw") or "").lower().replace("kw", "").replace(",", ".").split()[0])
        except (ValueError, IndexError):
            kw = 0.0
        # weit vorn, nah an der Route, bestätigter Typ-2-Anschluss, mehr Leistung
        wert = entlang[nah] - 2 * abstand + (3 if s.get("t2") else 0) + min(kw, LADE_KW_MAX) / 4
        if beste is None or wert > beste[0]:
            beste = (wert, s, entlang[nah], abstand)
    return beste, daten.get("status") == "laedt"


async def _plan(hass, session, start, ziel, akku, verbrauch, k_auf, k_ab, route, name):
    """Plan für eine Startroute: Abschnitte, Ladestopps, Zeiten."""
    variante = ROUTE_VARIANTEN[2] if name == "schnell" else ROUTE_VARIANTEN[0]

    def wahl(routen):
        return min(routen, key=lambda r: r["zeit"]) if name == "schnell" and routen else _sparsamste(routen, k_auf, k_ab)
    stopps, abschnitte, jetzt, stand, hinweise = [], [], start, akku, []
    for _ in range(MAX_STOPPS + 1):
        profil = _profil(route, k_auf, k_ab)
        bedarf = _prozent(profil[-1][1], verbrauch)
        if stand - bedarf >= MIN_ANKUNFT:
            abschnitte.append({"route": route, "von": stand, "bis": stand - bedarf})
            break
        # wie weit kommt man, bis noch MIN_ANKUNFT übrig sind?
        grenze = max((k for k, c in profil if stand - _prozent(c, verbrauch) >= MIN_ANKUNFT), default=0.0)
        if grenze < 3:
            hinweise.append("Akku reicht nicht bis zur nächsten Ladesäule")
            abschnitte.append({"route": route, "von": stand, "bis": stand - bedarf})
            break
        treffer, laedt = await _saeule_suchen(hass, session, route, grenze, max(0.0, grenze - 40))
        if not treffer:
            hinweise.append("Keine Typ-2-Säule entlang der Route gefunden" + (" (Ladesäulen werden noch geladen – später erneut versuchen)" if laedt else ""))
            abschnitte.append({"route": route, "von": stand, "bis": stand - bedarf})
            break
        _, saeule, km_route, neben = treffer
        sp = (saeule["lat"], saeule["lon"])
        hin = wahl(await _route_variante(session, jetzt, sp, *variante))
        await asyncio.sleep(1.1)
        weiter = wahl(await _route_variante(session, sp, ziel, *variante))
        await asyncio.sleep(1.1)
        if not hin or not weiter:
            hinweise.append("Route zur Ladesäule nicht berechenbar")
            abschnitte.append({"route": route, "von": stand, "bis": stand - bedarf})
            break
        an = stand - _prozent(_profil(hin, k_auf, k_ab)[-1][1], verbrauch)
        rest = _prozent(_profil(weiter, k_auf, k_ab)[-1][1], verbrauch)
        bis = min(LADEN_MAX, max(an, rest + MIN_ANKUNFT + 5))
        if an < MIN_ANKUNFT - 3:
            hinweise.append(f"Ladesäule {saeule.get('n') or ''} nur mit {round(an)} % erreichbar")
        if bis <= an + 1:  # Laden doch nicht nötig (Weg über die Säule ist sparsamer) → ohne Stopp weiter
            abschnitte.append({"route": hin, "von": stand, "bis": an})
            jetzt, stand, route = sp, an, weiter
            continue
        try:
            kw = float(str(saeule.get("kw") or "").lower().replace("kw", "").replace(",", ".").split()[0])
        except (ValueError, IndexError):
            kw = LADE_KW_STANDARD
        kw = min(LADE_KW_MAX, kw or LADE_KW_STANDARD)
        kwh_akku = (bis - an) * KWH_JE_PROZENT
        dauer = kwh_akku / (kw * LADE_WIRKUNG) * 3600 + NEBENZEIT
        abschnitte.append({"route": hin, "von": stand, "bis": an})
        stopps.append({"saeule": saeule, "km_route": round(km_route, 1), "neben_km": round(neben, 1), "ankunft": round(an),
                       "laden_bis": round(bis), "kwh_netz": round(kwh_akku / LADE_WIRKUNG, 1), "kw": kw, "minuten": round(dauer / 60)})
        jetzt, stand, route = sp, bis, weiter
    else:
        hinweise.append("Zu viele Ladestopps nötig")
    fahrt = sum(a["route"]["zeit"] for a in abschnitte)
    laden = sum(s["minuten"] * 60 for s in stopps)
    km = sum(a["route"]["laenge"] for a in abschnitte)
    kosten_km = sum(_profil(a["route"], k_auf, k_ab)[-1][1] for a in abschnitte)
    form = [p for a in abschnitte for p in a["route"]["form"]]
    return {"typ": name, "km": round(km, 1), "fahrzeit_min": round(fahrt / 60), "ladezeit_min": round(laden / 60),
            "gesamt_min": round((fahrt + laden) / 60), "kwh": round(kosten_km * verbrauch, 1),
            "ankunft_prozent": round(abschnitte[-1]["bis"]) if abschnitte else None, "machbar": not hinweise,
            "stopps": stopps, "hinweise": hinweise, "form": _vereinfachen(form)}


async def _rechnen(hass, session, start, ziel, akku, reichweite):
    verbrauch, k_auf, k_ab = _faktoren(akku, reichweite)
    routen = await _route(session, start, ziel, pause=1.1)
    if not routen:
        return {"fehler": "Keine Straßenverbindung zum Ziel gefunden", "stand": time.time()}
    sparsam = _sparsamste(routen, k_auf, k_ab)
    schnell = min(routen, key=lambda r: r["zeit"])
    varianten = [await _plan(hass, session, start, ziel, akku, verbrauch, k_auf, k_ab, sparsam, "sparsam")]
    if schnell is not sparsam:
        varianten.append(await _plan(hass, session, start, ziel, akku, verbrauch, k_auf, k_ab, schnell, "schnell"))
    gewaehlt, grund = 0, "Sparsamste Route"
    if len(varianten) == 2:
        a, b = varianten
        vorteil = a["gesamt_min"] - b["gesamt_min"]
        if not a["machbar"] and not b["machbar"]:
            grund = "Mit den bekannten Ladesäulen nicht sicher planbar – Hinweise beachten"
        elif b["machbar"] and (vorteil >= ZEIT_VORTEIL / 60 or not a["machbar"]):
            gewaehlt = 1
            grund = (f"Schnellste Route – {vorteil} Min. schneller als die sparsamste" if a["machbar"]
                     else "Schnellste Route – die sparsamste ist nicht machbar")
        elif vorteil > 0:
            grund = f"Sparsamste Route – die schnellste wäre nur {vorteil} Min. schneller (Grenze 40 Min.)"
        else:
            grund = "Sparsamste Route – sie ist auch nicht langsamer"
    return {"status": "fertig", "stand": int(time.time()), "akku": akku, "reichweite": reichweite,
            "verbrauch_kwh_100km": round(verbrauch * 100, 1), "varianten": varianten, "gewaehlt": gewaehlt, "grund": grund}


async def holen(hass, session, start, ziel, akku, reichweite) -> dict:
    schluessel = f"{start[0]:.3f},{start[1]:.3f}|{ziel[0]:.4f},{ziel[1]:.4f}|{round(akku)}|{round(reichweite)}"
    eintrag = _cache.get(schluessel)
    if eintrag and time.time() - eintrag["stand"] < CACHE_SEKUNDEN:
        return eintrag
    aufgabe = _aufgaben.get(schluessel)
    if aufgabe is None:
        async def lauf():
            try:
                _cache[schluessel] = await _rechnen(hass, session, start, ziel, akku, reichweite)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("HA Auto: Routenplanung fehlgeschlagen: %s", err)
                _cache[schluessel] = {"fehler": f"Routenplanung fehlgeschlagen: {err}", "stand": time.time() - CACHE_SEKUNDEN + 120}
            finally:
                _aufgaben.pop(schluessel, None)
        _aufgaben[schluessel] = hass.async_create_background_task(lauf(), "ha_auto_route")
    return {"status": "rechnet"}
