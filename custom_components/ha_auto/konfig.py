"""Einstellbare Entitäten von HA Auto (Auto, Handy, Benachrichtigung, Wetter).

Die Werte stehen in den Optionen des Integrations-Eintrags (Einstellungsseite der App oder „Konfigurieren“).
Fehlt eine Option, gilt der Standard bzw. die automatische Erkennung.
"""
from __future__ import annotations

from datetime import date

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

# Rolle → (Standard, Beschreibung)
ROLLEN: dict[str, tuple[str, str]] = {
    "akku": ("", "Akkustand in %"),
    "reichweite": ("", "Reichweite in km"),
    "kilometerstand": ("", "Kilometerstand"),
    "standort": ("", "Standort des Autos"),
    "laedt": ("", "Lädt gerade (an/aus)"),
    "stecker": ("", "Stecker eingesteckt (an/aus)"),
    "restladezeit": ("", "Verbleibende Ladezeit"),
    "batterietemperatur": ("", "Batterietemperatur"),
    "aussentemperatur": ("", "Außentemperatur am Auto"),
    "wetter": ("sensor.ha_auto_temperatur_am_auto", "Temperatur am Standort des Autos (Ersatz für die Außentemperatur)"),
    "handy": ("", "Handy-Standort (Companion-App, hohe Genauigkeit)"),
    "android_auto": ("", "Android Auto bzw. CarPlay verbunden (binary_sensor oder input_boolean)"),
    "benachrichtigung": ("", "Benachrichtigungsdienst des Handys"),
}
# Zahlen (Rolle → (Standard, Beschreibung))
ZAHLEN: dict[str, tuple[float, str]] = {
    "kwh_je_prozent": (0.19, "Nutzbare Akku-kWh je % (Ersatzwert, solange nichts gelernt ist)"),
}

# Schalter (Rolle → (Standard, Beschreibung))
SCHALTER: dict[str, tuple[bool, str]] = {
    "strecken_speichern": (True, "Fahrstrecken speichern (Karte und GPX je Fahrt in der App)"),
    "fahrtenbuch_schatten": (False, "Probelauf: Fahrtenbuch nur nach /media/auto_schatten/ schreiben"),
    "community_preise": (True, "Kartenpreise anderer HA-Auto-Nutzer verwenden (von GitHub, zweimal täglich)"),
}

# Fahrtarten (Reihenfolge = Vorrang bei gedrückten Schaltern und Prüfreihenfolge der Automatik).
# auto: Fahrten zwischen zone_a und zone_b (beide Richtungen), optional nur im Zeitfenster
# (Wochentag 0 = Montag … 6 = Sonntag, Abfahrt zwischen tag_von/uhr_von und tag_bis/uhr_bis).
FAHRTARTEN_STANDARD: list[dict] = [
    {"key": "dienst", "name": "Dienst", "datei": "fahrtenbuch_dienst.csv", "schalter": ""},
    {"key": "pendel", "name": "Pendel", "datei": "fahrtenbuch_pendel.csv", "schalter": ""},
]
PRIVAT = {"key": "privat", "name": "Privat", "datei": "fahrtenbuch_privat.csv"}

# Automatisierte Dokumentation per Mail. intervall: fahrt | taeglich | woechentlich | monatlich | jaehrlich
MAIL_STANDARD: list[dict] = []
INTERVALLE = {"fahrt": "nach jeder Fahrt", "taeglich": "täglich", "woechentlich": "wöchentlich (montags)",
              "monatlich": "monatlich (am 1.)", "jaehrlich": "jährlich (am 1. Januar)"}
FORMATE = {"csv": "CSV", "xlsx": "Excel (.xlsx)"}

STROMPREIS_STANDARD = 0.30   # €/kWh zu Hause

_werte: dict = {}


def setzen(optionen: dict) -> None:
    _werte.clear()
    _werte.update({k: v for k, v in (optionen or {}).items() if v is not None and v != ""})


_abgeleitet: dict = {}


def e(rolle: str) -> str:
    """Entität (bzw. Dienst) für eine Rolle. Den Benachrichtigungsdienst ermittelt HA Auto aus dem Handy."""
    if rolle == "benachrichtigung" and _abgeleitet.get(rolle):
        return _abgeleitet[rolle]
    return _werte.get(rolle) or ROLLEN[rolle][0]


def zahl(rolle: str) -> float:
    try:
        return float(_werte.get(rolle, ZAHLEN[rolle][0]))
    except (TypeError, ValueError):
        return ZAHLEN[rolle][0]


def schalter(rolle: str) -> bool:
    w = _werte.get(rolle)
    return SCHALTER[rolle][0] if w is None else bool(w)


def notify_dienst() -> str:
    """'notify.mobile_app_x' → 'mobile_app_x' (für hass.services.async_call)."""
    return e("benachrichtigung").split(".", 1)[-1]


def fahrzeug_entitaeten(hass: HomeAssistant) -> list[str]:
    """Alle Entitäten des Auto-Geräts (Gerät der Akku-Entität) – für den Reiter „Fahrzeug“."""
    ent = er.async_get(hass)
    eintrag = ent.async_get(e("akku"))
    if not eintrag or not eintrag.device_id:
        # Ersatz: gleiche Vorsilbe wie die Akku-Entität
        vors = e("akku").split(".", 1)[-1].rsplit("_", 1)[0] + "_"
        return sorted(s.entity_id for s in hass.states.async_all() if s.entity_id.split(".", 1)[-1].startswith(vors))
    liste = [x.entity_id for x in er.async_entries_for_device(ent, eintrag.device_id) if not x.disabled_by]
    return sorted(liste)


def alles(hass: HomeAssistant) -> dict:
    geraet = None
    eintrag = er.async_get(hass).async_get(e("akku"))
    if eintrag and eintrag.device_id:
        d = dr.async_get(hass).async_get(eintrag.device_id)
        if d:
            geraet = {"name": d.name_by_user or d.name, "hersteller": d.manufacturer, "modell": d.model}
    return {"rollen": {k: e(k) for k in ROLLEN}, "zahlen": {k: zahl(k) for k in ZAHLEN},
            "schalter": {k: schalter(k) for k in SCHALTER},
            "fahrtarten": [{"key": f["key"], "name": f["name"], "datei": f.get("datei") or f"fahrtenbuch_{f['key']}.csv"} for f in alle_buecher()],
            "tarife": tarife_auswahl(), "strompreis": strompreis(), "steckertypen": steckertypen(),
            "fahrzeug": fahrzeug_entitaeten(hass), "geraet": geraet}


def fahrtarten() -> list[dict]:
    w = _werte.get("fahrtarten")
    return [dict(f) for f in (w if isinstance(w, list) and w else FAHRTARTEN_STANDARD)]


def alle_buecher() -> list[dict]:
    """Alle Fahrtenbücher einschließlich Privat (Sammelbuch für alle übrigen Fahrten)."""
    return fahrtarten() + [dict(PRIVAT)]


def mail_auftraege() -> list[dict]:
    w = _werte.get("mail")
    return [dict(m) for m in (w if isinstance(w, list) else MAIL_STANDARD)]


def tarife_auswahl() -> list[str] | None:
    """Namen der eigenen Ladekarten; None = noch nichts gewählt (dann alle Karten aus tarife.json)."""
    w = _werte.get("tarife")
    return list(w) if isinstance(w, list) else None


def eigene_tarife() -> list[dict]:
    """Selbst eingetragene Ladetarife (Name, Grundgebühr, Preis im eigenen Netz, Netze, Roaming, Startgebühr)."""
    w = _werte.get("eigene_tarife")
    return [dict(t) for t in w] if isinstance(w, list) else []


def tarif_eintrag(t: dict) -> dict:
    """Selbst eingetragenen Tarif in das Format von tarife.json bringen."""
    netz = [n.strip().lower() for n in str(t.get("netz") or "").split(",") if n.strip()]
    eintrag = {"name": t.get("name") or "Eigener Tarif", "grund": float(t.get("grund") or 0), "eigen": float(t.get("eigen") or 0),
               "netz": netz, "start": float(t.get("start") or 0), "quelle": "selbst eingetragen", "meine": True, "selbst": True}
    eintrag["fremd"] = [float(t["fremd"]), None] if t.get("fremd") not in (None, "") else [None, None]
    if not netz:                              # ohne eigenes Netz gilt der Preis überall
        eintrag["fremd"] = [eintrag["eigen"], None]
    return eintrag


def tarife_filtern(daten: dict) -> dict:
    """Nur die eigenen Ladekarten (Auswahl) plus die selbst eingetragenen Tarife; markiert sie mit „meine“."""
    if not isinstance(daten, dict):
        return daten
    wahl = tarife_auswahl()
    neu = dict(daten)
    katalog = [dict(t) for t in daten.get("tarife", []) if wahl is None or t.get("name") in wahl]
    if wahl is not None:
        for t in katalog:
            t["meine"] = True
    eigene = [tarif_eintrag(t) for t in eigene_tarife()]
    namen = {t["name"] for t in eigene}
    neu["tarife"] = [t for t in katalog if t.get("name") not in namen] + eigene
    # Vorrang („sonder“ wird zuerst geprüft): selbst eingetragene Preise, dann Community-Preise, dann die Tabelle
    heute = date.today()
    extra: dict[str, list] = {}

    def eintrag(p: dict, art: str) -> dict:
        try:
            alter = (heute - date.fromisoformat(p.get("datum") or heute.isoformat())).days
        except ValueError:
            alter = 0
        tag = (p.get("datum") or heute.isoformat()).split("-")
        wann = f"{tag[2]}.{tag[1]}.{tag[0]}" if len(tag) == 3 else ""
        if art == "eigen":
            zusatz, an = f"selbst eingetragen am {wann}", "selbst eingetragen"
        else:
            n = p.get("meldungen") or 2
            zusatz, an = f"Community-Preis, gemeldet am {wann} ({n} Meldungen)", "Community"
        if alter > ALT_TAGE:
            zusatz += " – bitte prüfen, älter als 3 Monate"
        return {"netz": betreiber_stichworte(p["betreiber"]), "preis": p["preis"], "start": p.get("start") or 0,
                "zusatz": zusatz, "an": an, "quelle": an}

    eigen_schluessel = set()
    for p in eigene_preise():
        extra.setdefault(p["karte"], []).append(eintrag(p, "eigen"))
        eigen_schluessel.add((p["karte"], str(p["betreiber"]).lower().replace("-", " ").strip()))
    if schalter("community_preise"):
        for p in _community:
            if p.get("adhoc"):
                continue
            if (p["karte"], str(p["betreiber"]).lower().replace("-", " ").strip()) not in eigen_schluessel:
                extra.setdefault(p["karte"], []).append(eintrag(p, "community"))
        # Ad-hoc-Preise aus Rechnungen anderer Nutzer: nach eigenen Belegen, vor der Tabelle
        adhoc = [dict(a) for a in daten.get("adhoc", [])]
        belege = [a for a in adhoc if a.get("beleg")]
        neu_adhoc = []
        for p in _community:
            if not p.get("adhoc"):
                continue
            netz = betreiber_stichworte(p.get("betreiber") or "") + ([p["evse_code"].lower()] if p.get("evse_code") else [])
            if not netz or any(set(netz) & {n.lower() for n in b.get("netz", [])} for b in belege):
                continue
            e = eintrag(p, "community")
            neu_adhoc.append({"name": p.get("betreiber") or p.get("evse_code"), "netz": netz, "preis": p["preis"],
                              "start": p.get("start") or 0, "quelle": e["zusatz"],
                              "community": True})
        if neu_adhoc:
            neu["adhoc"] = belege + neu_adhoc + [a for a in adhoc if not a.get("beleg")]
    for t in neu["tarife"]:
        if t.get("name") in extra:
            t["sonder"] = extra[t["name"]] + list(t.get("sonder") or [])
    return neu


_community: list[dict] = []


def community_setzen(preise: list[dict]) -> None:
    """Von community.py geladene Preise übernehmen."""
    global _community
    _community = [dict(p) for p in preise or []]


ALT_TAGE = 92


def _kurzname(w: str) -> str:
    """„TankE GmbH von chargecloud GmbH“ → „tanke“, „Chargeforce GmbH & CO. KG“ → „chargeforce“, „Mark-E Aktiengesellschaft“ → „mark-e“."""
    import re
    w = re.split(r"\s+(?:von|by|powered by|betrieben von)\s+", w.strip().lower())[0]
    w = re.sub(r"\b(gmbh\s*&\s*co\.?\s*kg|gmbh|mbh|ag|aktiengesellschaft|kg|se|e\.?\s?v\.?|ug|ohg|co\.?|b\.?v\.?|ltd\.?|inc\.?|&)(?=\s|$|\.)", " ", w)
    w = re.sub(r"\s+", " ", w).strip(" .&")
    return w if len(w) >= 3 else w


TEMP_SENSOR = "sensor.ha_auto_temperatur_am_auto"


def temperatur(hass) -> float | None:
    """Außentemperatur am Auto: der geprüfte HA-Auto-Sensor (Auto-Wert, sonst Wetterdienst), sonst die Rollen."""
    for eid in (TEMP_SENSOR, e("aussentemperatur"), e("wetter")):
        st = hass.states.get(eid or "")
        if not st:
            continue
        try:
            v = float(st.state if st.domain == "sensor" else st.attributes.get("temperature"))
        except (TypeError, ValueError):
            continue
        if -40 <= v <= 55:
            return v
    return None


def betreiber_stichworte(text: str) -> list[str]:
    """„Mark-E, Enervie“ → ['mark-e', 'mark e', 'enervie'] (Bindestrich und Leerzeichen gleichwertig)."""
    aus = []
    for w in str(text or "").lower().split(","):
        w = _kurzname(w)
        for v in (w, w.replace("-", " "), w.replace(" ", "-")):
            if v and v not in aus:
                aus.append(v)
    return aus


STECKERTYPEN = {"typ2": "Typ 2 (AC)", "schuko": "Schuko", "ccs": "CCS (DC)", "chademo": "CHAdeMO (DC)",
                "typ1": "Typ 1 (AC)", "ccs1": "CCS Typ 1 (DC)", "tesla": "Tesla/NACS"}
STECKER_STANDARD = ["typ2", "schuko"]
_OSM_STECKER = {"type2": "typ2", "type2_cable": "typ2", "type2_combo": "ccs", "chademo": "chademo", "schuko": "schuko",
                "type1": "typ1", "type1_combo": "ccs1", "tesla_supercharger": "tesla", "tesla_standard": "tesla", "nacs": "tesla"}


def steckertypen() -> list[str]:
    """Steckertypen des Autos (Option „steckertypen“, Standard Typ 2 + Schuko)."""
    w = _werte.get("steckertypen")
    w = [x for x in w if x in STECKERTYPEN] if isinstance(w, list) else []
    return w or list(STECKER_STANDARD)


def stecker_von(s: dict) -> tuple[list[str], bool]:
    """Stecker einer Säule und ob sie nur angenommen sind (keine Angabe in den Daten)."""
    if s.get("stecker"):
        return list(s["stecker"]), bool(s.get("stecker_geschaetzt"))
    if s.get("t2") is not None or s.get("and"):          # OpenStreetMap
        aus = ["typ2"] if s.get("t2") else []
        for a in s.get("and") or []:
            k = _OSM_STECKER.get(str(a).split(":")[0])
            if k and k not in aus:
                aus.append(k)
        return aus, False
    return [], True


def stecker_passt(s: dict) -> bool:
    """Säule hat einen der gewählten Steckertypen (unbekannte Stecker zählen als passend)."""
    liste, _ = stecker_von(s)
    return not liste or any(x in steckertypen() for x in liste)


def eigene_preise() -> list[dict]:
    """Selbst eingetragene Kartenpreise: [{karte, betreiber, preis, start, datum}]."""
    w = _werte.get("eigene_preise")
    return [dict(p) for p in w if isinstance(p, dict) and p.get("karte") and p.get("betreiber") and p.get("preis")] if isinstance(w, list) else []


def strompreis() -> float:
    try:
        return float(_werte.get("strompreis", STROMPREIS_STANDARD))
    except (TypeError, ValueError):
        return STROMPREIS_STANDARD


def fahrer() -> list[dict]:
    """Fahrer mit ihren Handys. Ohne Eintrag: ein Fahrer mit dem Handy aus „Fahrzeug & Handy“.
    Je Fahrer: name, handy (device_tracker), android_auto (binary_sensor), adresse (Adress-Sensor), fahrtart (optional)."""
    w = _werte.get("fahrer")
    if isinstance(w, list) and w:
        return [dict(f) for f in w]
    handy = e("handy")
    return [{"name": "Fahrer", "handy": handy, "android_auto": e("android_auto"),
             "adresse": ("sensor." + handy.split(".", 1)[-1] + "_geocoded_location") if handy else ""}]


def benachrichtigung_ableiten(hass) -> str | None:
    """notify-Dienst der Companion App zum eingetragenen Handy (notify.mobile_app_<gerätename>)."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
    from homeassistant.util import slugify  # noqa: PLC0415
    ent = er.async_get(hass).async_get(e("handy"))
    if not ent or not ent.device_id:
        return None
    geraet = dr.async_get(hass).async_get(ent.device_id)
    if not geraet:
        return None
    for name in (geraet.name_by_user, geraet.name):
        if name and hass.services.has_service("notify", "mobile_app_" + slugify(name)):
            return "notify.mobile_app_" + slugify(name)
    return None
