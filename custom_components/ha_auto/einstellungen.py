"""HA Auto – Einstellungsseite der App (/ha_auto/#einstellungen).

GET  /api/ha_auto/einstellungen  → aktuelle Optionen (mit Vorgaben), Auswahllisten, erkannte Fahrzeuge und Handys
POST /api/ha_auto/einstellungen  {"optionen": {...}} → übernimmt die genannten Schlüssel sofort (nur Administratoren)
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.util import dt as dt_util
from homeassistant.helpers import device_registry as dr, entity_registry as er

from . import konfig
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
ERLAUBT = set(konfig.ROLLEN) | set(konfig.ZAHLEN) | set(konfig.SCHALTER) | {
    "fahrtarten", "mail", "fahrer", "tarife", "strompreis", "eigene_tarife", "eigene_preise", "steckertypen"}
AUTO_PLATTFORMEN = ["renault", "tesla_fleet", "teslemetry", "tessie", "volkswagen_we_connect_id", "volkswagencarnet",
                    "kia_uvo", "hyundai_kia_connect", "bmw_connected_drive", "mercedes_me", "polestar_api", "nissan_leaf",
                    "skodaconnect", "myskoda", "audiconnect", "smart", "mg_saic", "toyota", "ford", "peugeot", "psa_car_controller"]


def _hass(request):
    try:
        from homeassistant.helpers.http import KEY_HASS  # noqa: PLC0415
        return request.app[KEY_HASS]
    except (ImportError, KeyError):
        return request.app["hass"]


def _eintrag(hass):
    return next(iter(hass.config_entries.async_entries(DOMAIN)), None)


def _name(hass, eid: str) -> str:
    st = hass.states.get(eid)
    return st.name if st else eid


def erkennen(hass) -> dict:
    """Fahrzeuge (Gerät mit Akku-% und Kilometerstand) und Handys (Companion App mit Android Auto) vorschlagen."""
    ents, devs = er.async_get(hass), dr.async_get(hass)
    je_geraet: dict[str, list] = {}
    for e in ents.entities.values():
        if e.device_id and not e.disabled_by:
            je_geraet.setdefault(e.device_id, []).append(e)
    autos, handys = [], []
    carplay = next((s.entity_id for s in hass.states.async_all("input_boolean") if "carplay" in s.entity_id), None)
    for did, liste in je_geraet.items():
        g = devs.async_get(did)
        if not g:
            continue
        def attr(e, k):
            st = hass.states.get(e.entity_id)
            return (st.attributes.get(k) if st else None) or getattr(e, k, None) or getattr(e, "original_" + k, None)

        def such(domain, pred):
            return next((e.entity_id for e in liste if e.domain == domain and pred(e)), None)
        txt = lambda e: (e.entity_id + " " + (e.original_name or "") + " " + (e.name or "")).lower()  # noqa: E731
        akku = such("sensor", lambda e: attr(e, "device_class") == "battery" and attr(e, "unit_of_measurement") == "%")
        km = such("sensor", lambda e: attr(e, "device_class") == "distance" and attr(e, "state_class") == "total_increasing")
        if akku and km:
            plattform = liste[0].platform
            autos.append({
                "geraet": g.name_by_user or g.name or did, "plattform": plattform,
                "bekannt": plattform in AUTO_PLATTFORMEN,
                "rollen": {k: v for k, v in {
                    "akku": akku, "kilometerstand": km,
                    "reichweite": such("sensor", lambda e: attr(e, "device_class") == "distance" and e.entity_id != km
                                       and re.search(r"range|reichweite|autonomy", txt(e))),
                    "standort": such("device_tracker", lambda e: True),
                    "laedt": such("binary_sensor", lambda e: attr(e, "device_class") == "battery_charging" or "lade" in txt(e) or "charg" in txt(e)),
                    "stecker": such("binary_sensor", lambda e: attr(e, "device_class") == "plug" or "stecker" in txt(e) or "plug" in txt(e)),
                    "restladezeit": such("sensor", lambda e: attr(e, "device_class") == "duration" and re.search(r"lade|charg", txt(e))),
                    "batterietemperatur": such("sensor", lambda e: attr(e, "device_class") == "temperature" and re.search(r"batter", txt(e))),
                    "aussentemperatur": such("sensor", lambda e: attr(e, "device_class") == "temperature" and re.search(r"au(ss|ß)en|outside|outdoor", txt(e))),
                }.items() if v},
            })
        aa = such("binary_sensor", lambda e: "android_auto" in e.entity_id)
        if not aa and carplay and any(e.platform == "mobile_app" for e in liste) and (g.manufacturer or "").lower() == "apple":
            aa = carplay   # iPhone: Helfer, den ein Kurzbefehl bei CarPlay ein-/ausschaltet
        if aa and any(e.platform == "mobile_app" for e in liste):
            handys.append({
                "name": g.name_by_user or g.name or did, "android_auto": aa,
                "handy": such("device_tracker", lambda e: True),
                "adresse": such("sensor", lambda e: e.entity_id.endswith("geocoded_location")),
            })
    autos.sort(key=lambda a: (not a["bekannt"], a["geraet"]))
    return {"autos": autos, "handys": handys}


def _auswahl(hass) -> dict:
    """Entitäten je Domain für die Auswahllisten (id, name, Gerät)."""
    ents, devs = er.async_get(hass), dr.async_get(hass)
    aus: dict[str, list] = {}
    for st in hass.states.async_all(("sensor", "binary_sensor", "device_tracker", "weather", "zone", "input_boolean", "notify")):
        e = ents.async_get(st.entity_id)
        g = devs.async_get(e.device_id) if e and e.device_id else None
        eintrag = {"id": st.entity_id, "name": st.name, "geraet": (g.name_by_user or g.name) if g else ""}
        if st.domain in ("sensor", "binary_sensor", "device_tracker", "weather", "input_boolean"):
            eintrag["wert"] = st.state
            seit = dt_util.as_local(st.last_changed)
            eintrag["seit"] = seit.strftime("%H:%M") if seit.date() == dt_util.now().date() else seit.strftime("%d.%m. %H:%M")
        if st.domain == "sensor":
            eintrag["dc"] = st.attributes.get("device_class") or ""
            eintrag["einheit"] = st.attributes.get("unit_of_measurement") or ""
        if st.domain == "notify":
            if not e or e.platform != "smtp":
                continue
        aus.setdefault(st.domain, []).append(eintrag)
    for liste in aus.values():
        liste.sort(key=lambda x: (x["geraet"], x["name"]))
    return aus


def _karten() -> list[dict]:
    pfad = os.path.join(os.path.dirname(__file__), "www", "tarife.json")
    try:
        with open(pfad, encoding="utf-8") as f:
            return [{"name": t["name"], "grund": t.get("grund") or 0, "eigen": t.get("eigen"), "zusatz": t.get("zusatz") or ""}
                    for t in json.load(f).get("tarife", []) if t.get("name")]
    except (OSError, ValueError):
        return []


def _optionen(entry) -> dict:
    o = copy.deepcopy(dict(entry.options))
    for rolle, (standard, _b) in konfig.ROLLEN.items():
        o.setdefault(rolle, standard)
    for k, (standard, _b) in konfig.ZAHLEN.items():
        o.setdefault(k, standard)
    for k, (standard, _b) in konfig.SCHALTER.items():
        o.setdefault(k, standard)
    if not o.get("fahrtarten"):
        o["fahrtarten"] = copy.deepcopy(konfig.FAHRTARTEN_STANDARD)
    if not isinstance(o.get("mail"), list):
        o["mail"] = copy.deepcopy(konfig.MAIL_STANDARD)
    if not o.get("fahrer"):
        o["fahrer"] = konfig.fahrer()
    o.setdefault("eigene_tarife", [])
    o.setdefault("eigene_preise", [])
    o.setdefault("steckertypen", konfig.steckertypen())
    o.setdefault("strompreis", konfig.STROMPREIS_STANDARD)
    return o


def _pruefen(neu: dict) -> dict:
    """Eingaben säubern: Schlüssel und Dateien der Fahrtarten, Zahlen."""
    if "fahrtarten" in neu:
        gesehen, liste = set(), []
        for f in neu["fahrtarten"]:
            name = str(f.get("name") or "").strip()
            if not name:
                continue
            key = f.get("key") or re.sub(r"[^a-z0-9]+", "_", name.lower().replace("ä", "ae").replace("ö", "oe")
                                         .replace("ü", "ue").replace("ß", "ss")).strip("_") or "fahrt"
            basis, n = key, 2
            while key in gesehen or key == "privat":
                key, n = f"{basis}_{n}", n + 1
            gesehen.add(key)
            g = {"key": key, "name": name, "datei": f.get("datei") or f"fahrtenbuch_{key}.csv"}
            for k in ("schalter", "zone_a", "zone_b"):
                if f.get(k):
                    g[k] = f[k]
            if f.get("zeit") and g.get("zone_a") and g.get("zone_b"):
                g["zeit"] = {k: int(f["zeit"].get(k, 0)) for k in ("tag_von", "uhr_von", "tag_bis", "uhr_bis")}
            liste.append(g)
        neu["fahrtarten"] = liste
    if "strompreis" in neu:
        neu["strompreis"] = float(str(neu["strompreis"]).replace(",", ".") or 0)
    if "eigene_tarife" in neu:
        for t in neu["eigene_tarife"]:
            for k in ("eigen", "fremd", "start", "grund"):
                if t.get(k) in ("", None):
                    t.pop(k, None) if k == "fremd" else t.__setitem__(k, 0)
                else:
                    t[k] = float(str(t[k]).replace(",", "."))
    if "eigene_preise" in neu:
        liste = []
        for p in neu["eigene_preise"] or []:
            try:
                preis = float(str(p.get("preis", "")).replace(",", "."))
            except ValueError:
                preis = 0
            try:
                start = float(str(p.get("start") or 0).replace(",", "."))
            except ValueError:
                start = 0
            liste.append({"karte": str(p.get("karte") or ""), "betreiber": str(p.get("betreiber") or "").strip(),
                          "preis": round(preis, 4) if 0 < preis < 5 else "", "start": round(max(0, start), 2), "datum": p.get("datum") or ""})
        neu["eigene_preise"] = liste
    if "fahrer" in neu:
        neu["fahrer"] = [f for f in neu["fahrer"] if f.get("name") and f.get("handy") and f.get("android_auto")]
        for f in neu["fahrer"]:
            if not f.get("fahrtart"):
                f.pop("fahrtart", None)
    return neu


class HAAutoEinstellungenView(HomeAssistantView):
    url = "/api/ha_auto/einstellungen"
    name = "api:ha_auto:einstellungen"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        hass = _hass(request)
        entry = _eintrag(hass)
        if not entry:
            return self.json({"fehler": "HA Auto ist nicht eingerichtet"}, status_code=404)
        user = request.get("hass_user")
        return self.json({
            "optionen": _optionen(entry), "karten": await hass.async_add_executor_job(_karten),
            "auswahl": _auswahl(hass), "erkannt": erkennen(hass), "admin": bool(user and user.is_admin),
            "intervalle": konfig.INTERVALLE, "formate": konfig.FORMATE, "privat": konfig.PRIVAT,
            "benachrichtigung": konfig.e("benachrichtigung"),
            "steckertypen_namen": konfig.STECKERTYPEN,
            "rollen": {k: v[1] for k, v in konfig.ROLLEN.items() if k != "benachrichtigung"},
        })

    async def post(self, request: web.Request) -> web.Response:
        hass = _hass(request)
        user = request.get("hass_user")
        if not user or not user.is_admin:
            return self.json({"fehler": "Nur Administratoren dürfen die Einstellungen ändern"}, status_code=403)
        entry = _eintrag(hass)
        if not entry:
            return self.json({"fehler": "HA Auto ist nicht eingerichtet"}, status_code=404)
        try:
            neu = (await request.json()).get("optionen") or {}
        except ValueError:
            return self.json({"fehler": "kein JSON"}, status_code=400)
        neu = _pruefen({k: v for k, v in neu.items() if k in ERLAUBT})
        o = dict(entry.options)
        if "eigene_preise" in neu:   # Datum nur bei neuem oder geändertem Preis setzen
            heute = dt_util.now().date().isoformat()
            alt = {(a.get("karte"), str(a.get("betreiber", "")).lower()): a for a in o.get("eigene_preise") or []}
            for p in neu["eigene_preise"]:
                a = alt.get((p["karte"], p["betreiber"].lower()))
                p["datum"] = a.get("datum") or heute if a and a.get("preis") == p["preis"] and a.get("start", 0) == p["start"] else heute
        o.update(neu)
        hass.config_entries.async_update_entry(entry, options=o)
        _LOGGER.info("HA Auto: Einstellungen in der App geändert: %s", ", ".join(sorted(neu)))
        return self.json({"ok": True, "optionen": _optionen(entry)})
