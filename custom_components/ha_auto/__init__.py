"""HA Auto: liefert die Web-App aus und stellt die Fahrtenbuch-/Ladedaten als JSON bereit.

- /ha_auto/            Web-App (oeffentlich, enthaelt keine Daten)
- /api/ha_auto/daten   alle CSV-Daten aus dem Medienordner (nur mit HA-Anmeldung)
"""
from __future__ import annotations

import base64
import logging
import csv
import glob
import io
import mimetypes
import os

from homeassistant.util import dt as dt_util
import re
import time

import aiohttp
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, SupportsResponse

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
WWW = os.path.join(os.path.dirname(__file__), "www")
TYPEN = {".js": "text/javascript", ".css": "text/css", ".html": "text/html",
         ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml",
         ".png": "image/png", ".json": "application/json"}


def _media(hass: HomeAssistant) -> str:
    return (getattr(hass.config, "media_dirs", None) or {}).get("local", "/media")


def _csv_lesen(pfad: str) -> dict | None:
    """CSV mit ';' lesen; Kopfzeile = erste Zeile, die mit Datum; oder Fahrt; beginnt."""
    try:
        with open(pfad, encoding="utf-8") as datei:
            zeilen = list(csv.reader(io.StringIO(datei.read()), delimiter=";"))
    except (OSError, UnicodeDecodeError):
        return None
    start = next((i for i, z in enumerate(zeilen) if z and z[0] in ("Datum", "Fahrt")), None)
    if start is None:
        return {"kopf": [], "zeilen": []}
    return {"kopf": zeilen[start], "zeilen": [z for z in zeilen[start + 1:] if any(f.strip() for f in z)]}


def _alles_lesen(media: str) -> dict:
    dateien = {}
    namen = sorted(glob.glob(os.path.join(media, "fahrtenbuch_*.csv")))
    namen += [os.path.join(media, n) for n in ("ladevorgaenge.csv", "fahrten_akku.csv")]
    for pfad in namen:
        if os.path.exists(pfad):
            inhalt = _csv_lesen(pfad)
            if inhalt is not None:
                dateien[os.path.basename(pfad)] = inhalt
    return {"dateien": dateien}


def _hass(request: web.Request) -> HomeAssistant:
    try:
        from homeassistant.helpers.http import KEY_HASS  # noqa: PLC0415
        return request.app[KEY_HASS]
    except (ImportError, KeyError):
        return request.app["hass"]


_ICONS: dict[int, bytes] = {}


def _datei_lesen(pfad: str) -> bytes | None:
    """Datei lesen; App-Icons werden mit Pillow gezeichnet, Binaerdateien koennen als <name>.b64 daneben liegen."""
    treffer = re.fullmatch(r"icon-(\d{2,4})\.png", os.path.basename(pfad))
    if treffer and not os.path.isfile(pfad):
        groesse = min(1024, int(treffer.group(1)))
        if groesse not in _ICONS:
            from .icon import zeichnen  # noqa: PLC0415
            _ICONS[groesse] = zeichnen(groesse)
        return _ICONS[groesse]
    if os.path.basename(pfad) == "tarife.json" and os.path.isfile(pfad):
        import json  # noqa: PLC0415
        from . import konfig  # noqa: PLC0415
        try:
            with open(pfad, encoding="utf-8") as datei:
                return json.dumps(konfig.tarife_filtern(json.load(datei)), ensure_ascii=False, indent=1).encode("utf-8")
        except ValueError:
            pass
    if os.path.isfile(pfad + ".b64"):
        with open(pfad + ".b64", encoding="ascii") as datei:
            return base64.b64decode("".join(datei.read().split()))
    if os.path.isfile(pfad):
        with open(pfad, "rb") as datei:
            return datei.read()
    return None


class HAAutoDatenView(HomeAssistantView):
    """Alle Fahrten- und Ladedaten (nur angemeldet)."""

    url = "/api/ha_auto/daten"
    name = "api:ha_auto:daten"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        hass = _hass(request)
        daten = await hass.async_add_executor_job(_alles_lesen, _media(hass))
        benutzer = request.get("hass_user")
        # Fahrtenbücher enthalten Adressen: nur für Administratoren
        if not (benutzer and benutzer.is_admin):
            return self.json_message("Nur für Administratoren", 403)
        return self.json(daten)


class HAAutoFehlerView(HomeAssistantView):
    """Absturzberichte der Android-Auto-App: POST /api/ha_auto/fehler {"text": "..."} → Log."""

    url = "/api/ha_auto/fehler"
    name = "api:ha_auto:fehler"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        try:
            text = str((await request.json()).get("text", ""))[:8000]
        except ValueError:
            return self.json_message("JSON erwartet", 400)
        _LOGGER.warning("HA-Auto-APK Absturzbericht:\n%s", text)
        return self.json({"ok": True})


class HAAutoBelegungView(HomeAssistantView):
    """Live-Belegung (MobiData BW, Open Data): /api/ha_auto/belegung?lat=..&lon=..&km=.."""

    url = "/api/ha_auto/belegung"
    name = "api:ha_auto:belegung"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        from .belegung import holen, mit_mobilithek  # noqa: PLC0415
        try:
            lat, lon = float(request.query["lat"]), float(request.query["lon"])
            km = float(request.query.get("km", 30))
        except (KeyError, ValueError):
            return self.json_message("lat, lon und km angeben", 400)
        hass = _hass(request)
        antwort = self.json(mit_mobilithek(hass, await holen(async_get_clientsession(hass), lat, lon, km, hass), lat, lon, km))
        antwort.enable_compression()
        return antwort


class HAAutoLadesaeulenView(HomeAssistantView):
    """Ladesäulen (OpenStreetMap) im Umkreis: /api/ha_auto/ladesaeulen?lat=..&lon=..&km=.."""

    url = "/api/ha_auto/ladesaeulen"
    name = "api:ha_auto:ladesaeulen"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        from .ladesaeulen import holen  # noqa: PLC0415
        try:
            lat, lon = float(request.query["lat"]), float(request.query["lon"])
            km = float(request.query.get("km", 50))
        except (KeyError, ValueError):
            return self.json_message("lat, lon und km angeben", 400)
        hass = _hass(request)
        daten = await holen(hass, async_get_clientsession(hass), lat, lon, km)
        antwort = self.json(daten)
        antwort.enable_compression()
        return antwort


class HAAutoReichweiteView(HomeAssistantView):
    """Realistische Reichweite (Straßen + Höhenmeter): /api/ha_auto/reichweite?lat&lon&akku&rw[&tol]"""

    url = "/api/ha_auto/reichweite"
    name = "api:ha_auto:reichweite"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        from .reichweite import holen  # noqa: PLC0415
        try:
            q = request.query
            lat, lon, akku, rw = float(q["lat"]), float(q["lon"]), float(q["akku"]), float(q["rw"])
            tol = min(0.4, max(0.0, float(q.get("tol", 0.15))))
        except (KeyError, ValueError):
            return self.json_message("lat, lon, akku und rw angeben", 400)
        if akku <= 0 or rw <= 0:
            return self.json({"fehler": "Akku leer oder Reichweite unbekannt"})
        return self.json(await holen(async_get_clientsession(_hass(request)), lat, lon, akku, rw, tol))


class HAAutoZielView(HomeAssistantView):
    """Navigation zu einer Säule aus „Reichweite“: POST {lat, lon, name, app} → ggf. nächste freie Säule,
    danach überwacht der Ladewächter die Belegung bis zur Ankunft (max. 3 Std.)."""

    url = "/api/ha_auto/ziel"
    name = "api:ha_auto:ziel"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        try:
            d = await request.json()
            lat, lon = float(d["lat"]), float(d["lon"])
        except (KeyError, ValueError, TypeError):
            return self.json_message("lat und lon angeben", 400)
        hass = _hass(request)
        w = (hass.data.get(DOMAIN) or {}).get("ladewaechter") if isinstance(hass.data.get(DOMAIN), dict) else None
        if not w:
            return self.json({"lat": lat, "lon": lon, "name": d.get("name") or "", "ersetzt": False})
        return self.json(await w.ziel_setzen(lat, lon, str(d.get("name") or "Ladesäule")[:80], str(d.get("app") or "google")))


class HAAutoRouteView(HomeAssistantView):
    """Routenplanung mit Ladestopps: /api/ha_auto/route?von_lat&von_lon&nach_lat&nach_lon&akku&rw"""

    url = "/api/ha_auto/route"
    name = "api:ha_auto:route"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        from .route import holen  # noqa: PLC0415
        try:
            q = request.query
            start = (float(q["von_lat"]), float(q["von_lon"]))
            ziel = (float(q["nach_lat"]), float(q["nach_lon"]))
            akku, rw = float(q["akku"]), float(q["rw"])
        except (KeyError, ValueError):
            return self.json_message("von_lat, von_lon, nach_lat, nach_lon, akku und rw angeben", 400)
        if akku <= 0 or rw <= 0:
            return self.json({"fehler": "Akku leer oder Reichweite unbekannt"})
        hass = _hass(request)
        ergebnis = await holen(hass, async_get_clientsession(hass), start, ziel, akku, rw)
        waechter = hass.data.get(DOMAIN, {}).get("ladewaechter") if isinstance(hass.data.get(DOMAIN), dict) else None
        if waechter and ergebnis.get("status") == "fertig":
            waechter.route_merken(start, ziel, ergebnis)
        return self.json(ergebnis)


class HAAutoEvseView(HomeAssistantView):
    """Ladepunkt nach Nummer (EVSE-ID) suchen: /api/ha_auto/evse?nr=DE*AEG*E00041*001 (Mobilithek-Daten)."""

    url = "/api/ha_auto/evse"
    name = "api:ha_auto:evse"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        hass = _hass(request)
        nr = (request.query.get("nr") or "").strip()
        bestand = (hass.data.get("mobilithek") or {}).get("bestand")
        if not bestand or not hasattr(bestand, "suchen"):
            return self.json({"treffer": [], "fehler": "Für die Suche nach Ladepunkt-Nummern wird die Mobilithek benötigt."})
        treffer = await hass.async_add_executor_job(bestand.suchen, nr)
        from .belegung import evse_codes  # noqa: PLC0415
        for t in treffer:
            t["ec"] = evse_codes(t.get("evse"))
        return self.json({"treffer": treffer})


class HAAutoSucheView(HomeAssistantView):
    """Adresssuche (Photon/Nominatim, OpenStreetMap): /api/ha_auto/suche?q[&lat&lon]"""

    url = "/api/ha_auto/suche"
    name = "api:ha_auto:suche"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        q = (request.query.get("q") or "").strip()
        if len(q) < 3:
            return self.json({"treffer": []})
        session = async_get_clientsession(_hass(request))
        kopf = {"User-Agent": "HA-Auto/1.1 (+https://github.com/HGS2903/ha-auto)", "Accept-Language": "de"}
        params = {"q": q, "lang": "de", "limit": "7"}
        if request.query.get("lat") and request.query.get("lon"):
            params.update(lat=request.query["lat"], lon=request.query["lon"])
        treffer, fehler = [], ""
        try:
            async with session.get("https://photon.komoot.io/api/", params=params, headers=kopf,
                                   timeout=aiohttp.ClientTimeout(total=12)) as antwort:
                daten = await antwort.json(content_type=None)
            for f in daten.get("features", []):
                p, (lon, lat) = f.get("properties", {}), f["geometry"]["coordinates"]
                strasse = " ".join(x for x in (p.get("street") or (p.get("name") if p.get("housenumber") else None), p.get("housenumber")) if x)
                ort = " ".join(x for x in (p.get("postcode"), p.get("city") or p.get("town") or p.get("village")) if x)
                titel = p.get("name") if p.get("name") and not p.get("housenumber") else strasse or ort
                unter = ", ".join(x for x in (strasse if titel != strasse else None, ort if titel != ort else None,
                                               p.get("state") if p.get("country") == "Deutschland" else p.get("country")) if x)
                treffer.append({"titel": titel or q, "unter": unter, "lat": lat, "lon": lon})
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as err:
            fehler = f"photon: {type(err).__name__}"
        if not treffer:
            try:
                async with session.get("https://nominatim.openstreetmap.org/search", headers=kopf,
                                       params={"q": q, "format": "jsonv2", "limit": "7", "countrycodes": "de,nl,be,lu,fr,at,ch,dk,pl,cz"},
                                       timeout=aiohttp.ClientTimeout(total=12)) as antwort:
                    for t in await antwort.json(content_type=None):
                        name = t.get("display_name", "")
                        treffer.append({"titel": name.split(",")[0], "unter": ", ".join(name.split(",")[1:4]).strip(),
                                        "lat": float(t["lat"]), "lon": float(t["lon"])})
            except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as err:
                fehler += f"; nominatim: {type(err).__name__}"
        return self.json({"treffer": treffer, **({"fehler": fehler} if not treffer and fehler else {})})


class HAAutoAppView(HomeAssistantView):
    """Statische Dateien der Web-App (keine Daten, daher ohne Anmeldung)."""

    url = "/ha_auto/{datei:.*}"
    name = "ha_auto:app"
    requires_auth = False

    async def get(self, request: web.Request, datei: str = "") -> web.StreamResponse:
        datei = datei or "index.html"
        if datei.endswith("/"):
            datei += "index.html"
        pfad = os.path.normpath(os.path.join(WWW, datei))
        if not pfad.startswith(WWW):
            return web.Response(status=404)
        inhalt = await _hass(request).async_add_executor_job(_datei_lesen, pfad)
        if inhalt is None:
            return web.Response(status=404)
        endung = os.path.splitext(pfad)[1]
        typ = TYPEN.get(endung) or mimetypes.guess_type(pfad)[0] or "application/octet-stream"
        if typ.startswith("text/") or "javascript" in typ or "json" in typ:
            typ += "; charset=utf-8"
        return web.Response(body=inhalt, headers={"Content-Type": typ, "Cache-Control": "no-cache",
                                                  "Service-Worker-Allowed": "/ha_auto/",
                                                  "Referrer-Policy": "strict-origin-when-cross-origin"})


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    return True


class HAAutoKonfigView(HomeAssistantView):
    """Gewählte Entitäten für die Web-App (Auto, Handy …) und die Entitäten des Auto-Geräts."""

    url = "/api/ha_auto/konfig"
    name = "api:ha_auto:konfig"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        from . import konfig  # noqa: PLC0415
        return self.json(konfig.alles(_hass(request)))


class HAAutoFahrtartView(HomeAssistantView):
    """POST /api/ha_auto/fahrtart {"key": "<fahrtart>" | "auto"} – Fahrtart der laufenden Fahrt wählen (Android Auto)."""

    url = "/api/ha_auto/fahrtart"
    name = "api:ha_auto:fahrtart"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        hass = _hass(request)
        from . import konfig  # noqa: PLC0415
        from .switch import schalter_id  # noqa: PLC0415
        try:
            key = str((await request.json()).get("key") or "auto")
        except ValueError:
            return self.json({"fehler": "kein JSON"}, status_code=400)
        for f in konfig.fahrtarten():
            eid = schalter_id(hass, f["key"])
            if eid:
                await hass.services.async_call("switch", "turn_on" if f["key"] == key else "turn_off", {"entity_id": eid}, blocking=True)
        _LOGGER.info("HA Auto: Fahrtart in Android Auto gewählt: %s", key)
        return self.json({"ok": True, "key": key})


def _fahrtart_schluessel(optionen) -> list:
    from . import konfig  # noqa: PLC0415
    alt = dict(konfig._werte)
    konfig.setzen(optionen)
    aus = [(f["key"], f.get("name"), f.get("schalter")) for f in konfig.fahrtarten()]
    konfig.setzen(alt)
    return aus


STROMPREIS_HELFER = "input_number.strompreis_zuhause"


def _strompreis_abgleichen(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Strompreis zu Hause aus den Einstellungen in den alten Helfer übernehmen (AppDaemon und Verbrauchsreiter lesen ihn)."""
    preis = entry.options.get("strompreis")
    st = hass.states.get(STROMPREIS_HELFER)
    if preis is None or st is None:
        return
    try:
        if abs(float(st.state) - float(preis)) < 0.00005:
            return
    except (TypeError, ValueError):
        pass
    hass.async_create_task(hass.services.async_call("input_number", "set_value",
                                                    {"entity_id": STROMPREIS_HELFER, "value": round(float(preis), 4)}))


async def _optionen_geaendert(hass: HomeAssistant, entry: ConfigEntry) -> None:
    from . import konfig  # noqa: PLC0415
    _strompreis_abgleichen(hass, entry)
    vorher = hass.data.get(DOMAIN + "_fahrtarten")
    jetzt = _fahrtart_schluessel(entry.options)
    if vorher is not None and vorher != jetzt:
        # andere Fahrtarten → andere Schalter-Entitäten: Eintrag neu laden
        hass.data[DOMAIN + "_fahrtarten"] = jetzt
        hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
        return
    konfig.setzen(entry.options)
    konfig._abgeleitet["benachrichtigung"] = konfig.benachrichtigung_ableiten(hass)
    w = (hass.data.get(DOMAIN) or {}).get("ladewaechter") if isinstance(hass.data.get(DOMAIN), dict) else None
    if w:
        w.starten()
    fb = (hass.data.get(DOMAIN) or {}).get("fahrtenbuch") if isinstance(hass.data.get(DOMAIN), dict) else None
    if fb:
        fb.starten()
    rt = (hass.data.get(DOMAIN) or {}).get("routen") if isinstance(hass.data.get(DOMAIN), dict) else None
    if rt:
        await rt.starten()
    _LOGGER.info("HA Auto: Einstellungen übernommen: %s", konfig.alles(hass)["rollen"])


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    try:
        from .icon import brand_anlegen  # noqa: PLC0415
        neu = await hass.async_add_executor_job(brand_anlegen, os.path.join(os.path.dirname(__file__), "brand"))
        if neu:
            _LOGGER.info("HA Auto: Symbole für die Integrationsliste angelegt: %s", neu)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("HA Auto: Symbole für die Integrationsliste konnten nicht angelegt werden")
    from . import konfig  # noqa: PLC0415
    konfig.setzen(entry.options)
    entry.async_on_unload(entry.add_update_listener(_optionen_geaendert))
    from homeassistant.helpers.start import async_at_started  # noqa: PLC0415
    entry.async_on_unload(async_at_started(hass, lambda _h: _strompreis_abgleichen(hass, entry)))
    hass.data[DOMAIN + "_fahrtarten"] = _fahrtart_schluessel(entry.options)
    from . import konfig as _k  # noqa: PLC0415
    _k._abgeleitet["benachrichtigung"] = _k.benachrichtigung_ableiten(hass)
    await hass.config_entries.async_forward_entry_setups(entry, ["switch", "sensor"])
    if isinstance(hass.data.get(DOMAIN), dict) and hass.data[DOMAIN].get("ladewaechter"):
        hass.data[DOMAIN]["ladewaechter"].starten()   # nach Neuladen des Eintrags
        if hass.data[DOMAIN].get("fahrtenbuch"):
            hass.data[DOMAIN]["fahrtenbuch"].starten()
        for teil in ("routen", "pruefung", "mail", "community"):
            if hass.data[DOMAIN].get(teil):
                await hass.data[DOMAIN][teil].starten()
    if not hass.data.get(DOMAIN):
        hass.http.register_view(HAAutoKonfigView())
        hass.http.register_view(HAAutoDatenView())
        hass.http.register_view(HAAutoLadesaeulenView())
        hass.http.register_view(HAAutoBelegungView())
        hass.http.register_view(HAAutoFehlerView())
        hass.http.register_view(HAAutoReichweiteView())
        hass.http.register_view(HAAutoRouteView())
        hass.http.register_view(HAAutoZielView())
        hass.http.register_view(HAAutoSucheView())
        hass.http.register_view(HAAutoEvseView())
        hass.http.register_view(HAAutoFahrtartView())
        from .einstellungen import HAAutoEinstellungenView  # noqa: PLC0415
        hass.http.register_view(HAAutoEinstellungenView())
        from .auto import HAAutoAutoView  # noqa: PLC0415
        hass.http.register_view(HAAutoAutoView())
        hass.http.register_view(HAAutoAppView())
        from . import ausland  # noqa: PLC0415
        await ausland.laden(hass)
        from .ladewaechter import Ladewaechter  # noqa: PLC0415
        waechter = Ladewaechter(hass)
        waechter.starten(entry)
        from .fahrtenbuch import Fahrtenbuch  # noqa: PLC0415
        fb = Fahrtenbuch(hass, schatten=konfig.schalter("fahrtenbuch_schatten"))   # Schattenbetrieb: nur Probelauf
        await fb.laden()
        fb.starten()
        from .routen import Routen, HAAutoStreckeView  # noqa: PLC0415
        routen = Routen(hass)
        await routen.starten()
        hass.http.register_view(HAAutoStreckeView())
        from .pruefung import Pruefung  # noqa: PLC0415
        pruefung = Pruefung(hass)
        await pruefung.starten()
        from .mail import Mailversand  # noqa: PLC0415
        mailversand = Mailversand(hass)
        await mailversand.starten()
        from .community import Community  # noqa: PLC0415
        community = Community(hass, f"{DOMAIN}_community")
        await community.starten()
        hass.data[DOMAIN] = {"ladewaechter": waechter, "fahrtenbuch": fb, "routen": routen, "pruefung": pruefung,
                             "mail": mailversand, "community": community}

        async def mail_testen(aufruf):
            """Mails zum Test erzeugen (nur_testen: Anhänge ablegen, nichts senden)."""
            nur = bool(aufruf.data.get("nur_testen", True))
            erg = {"fahrt": await mailversand.nach_fahrt(str(aufruf.data.get("kategorie", "dienst")), nur_testen=nur)}
            tag = dt_util.now().date()
            if aufruf.data.get("datum"):
                from datetime import date as _date  # noqa: PLC0415
                tag = _date.fromisoformat(str(aufruf.data["datum"]))
            erg["periodisch"] = await mailversand.periodisch(tag, nur_testen=nur, erzwingen=True)
            return erg

        hass.services.async_register(DOMAIN, "mail_testen", mail_testen, supports_response=SupportsResponse.OPTIONAL)

        async def fahrtenbuch_pruefen(aufruf):
            """Fahrtenbücher auf Plausibilität prüfen, Fehler berichtigen und Lücken aus dem Verlauf schließen."""
            return await pruefung.pruefen(int(aufruf.data.get("tage", 14)), bool(aufruf.data.get("nur_anzeigen", False)))

        hass.services.async_register(DOMAIN, "fahrtenbuch_pruefen", fahrtenbuch_pruefen,
                                     supports_response=SupportsResponse.OPTIONAL)

        async def fahrt_endzeit_setzen(aufruf):
            """Endzeit einer Fahrt in der Fahrtenbuch-CSV korrigieren (vorher Sicherung <datei>.bak-JJJJMMTT-HHMMSS).
            Daten: fahrt = „TT.MM.JJJJ HH:MM“ (Beginn), ende = „HH:MM“."""
            import glob as _glob  # noqa: PLC0415
            import re as _re  # noqa: PLC0415
            import shutil  # noqa: PLC0415
            datum, beginn = str(aufruf.data["fahrt"]).strip().split(" ")
            ende = str(aufruf.data["ende"]).strip()
            if not _re.fullmatch(r"\d{2}:\d{2}", ende):
                raise ValueError("ende als HH:MM angeben")

            def aendern():
                treffer = []
                for p in sorted(_glob.glob(os.path.join(_media(hass), "fahrtenbuch_*.csv"))):
                    with open(p, encoding="utf-8") as f:
                        zeilen = f.read().split("\n")
                    neu, geaendert = [], False
                    for z in zeilen:
                        t = z.split(";")
                        # nur Zeilen im aktuellen Format (Ende steht als HH:MM in Spalte 3) – ältere Dateien haben dort die Adresse
                        if len(t) > 3 and t[0] == datum and t[1] == beginn and _re.fullmatch(r"\d{2}:\d{2}", t[2] or ""):
                            treffer.append((os.path.basename(p), t[2]))
                            t[2] = ende
                            z = ";".join(t)
                            geaendert = True
                        neu.append(z)
                    if geaendert:
                        shutil.copy2(p, p + ".bak-" + dt_util.now().strftime("%Y%m%d-%H%M%S"))
                        with open(p, "w", encoding="utf-8") as f:
                            f.write("\n".join(neu))
                return treffer
            treffer = await hass.async_add_executor_job(aendern)
            _LOGGER.warning("Auto: Endzeit %s %s → %s gesetzt in %s", datum, beginn, ende, treffer)
            return {"geaendert": [{"datei": d, "alt": a} for d, a in treffer]}

        hass.services.async_register(DOMAIN, "fahrt_endzeit_setzen", fahrt_endzeit_setzen,
                                     supports_response=SupportsResponse.OPTIONAL)

        async def fahrtenbuch_sicherung_zurueck(aufruf):
            """Jüngste Sicherung <datei>.bak-* einer Fahrtenbuch-Datei zurückspielen (Datei: z. B. fahrtenbuch_dienst.csv)."""
            import glob as _glob  # noqa: PLC0415
            import shutil  # noqa: PLC0415
            name = os.path.basename(str(aufruf.data["datei"]))
            if not name.startswith("fahrtenbuch_") or not name.endswith(".csv"):
                raise ValueError("nur fahrtenbuch_*.csv")
            ziel = os.path.join(_media(hass), name)

            def zurueck():
                sich = sorted(_glob.glob(ziel + ".bak-*"))
                if not sich:
                    return None
                shutil.copy2(sich[-1], ziel)
                return os.path.basename(sich[-1])
            quelle = await hass.async_add_executor_job(zurueck)
            _LOGGER.warning("Auto: %s aus Sicherung %s wiederhergestellt", name, quelle)
            return {"datei": name, "aus_sicherung": quelle}

        async def fahrtenbuch_zeilen(aufruf):
            """Nur lesen: Kopfzeile und alle Zeilen eines Datums (TT.MM.JJJJ) aus allen fahrtenbuch_*.csv."""
            import glob as _glob  # noqa: PLC0415
            datum = str(aufruf.data["datum"]).strip()

            def lesen():
                aus = {}
                for p in sorted(_glob.glob(os.path.join(_media(hass), "fahrtenbuch_*.csv*"))):
                    with open(p, encoding="utf-8") as f:
                        zeilen = f.read().split("\n")
                    aus[os.path.basename(p)] = [zeilen[0]] + [z for z in zeilen[1:] if datum in z]
                return aus
            return await hass.async_add_executor_job(lesen)

        hass.services.async_register(DOMAIN, "fahrtenbuch_zeilen", fahrtenbuch_zeilen,
                                     supports_response=SupportsResponse.ONLY)

        hass.services.async_register(DOMAIN, "fahrtenbuch_sicherung_zurueck", fahrtenbuch_sicherung_zurueck,
                                     supports_response=SupportsResponse.OPTIONAL)

        async def routen_nachtragen(aufruf):
            """Strecken aller Fahrten ohne Datei aus dem HA-Verlauf nachtragen."""
            return await routen.nachtragen(bool(aufruf.data.get("neu_aus_verlauf")))

        hass.services.async_register(DOMAIN, "routen_nachtragen", routen_nachtragen,
                                     supports_response=SupportsResponse.OPTIONAL)

        async def fahrtenbuch_vergleichen(aufruf):
            """Neues (Schatten-)Fahrtenbuch mit dem bisherigen vergleichen; Ergebnis ins Log und als Antwort."""
            erg = await hass.async_add_executor_job(fb.vergleichen)
            _LOGGER.warning("Auto-Fahrtenbuch Vergleich: %s", erg)
            return erg

        hass.services.async_register(DOMAIN, "fahrtenbuch_vergleichen", fahrtenbuch_vergleichen,
                                     supports_response=SupportsResponse.OPTIONAL)

        async def ladewaechter_testen(aufruf):
            """Nachricht für die nächste öffentliche Säule an lat/lon sofort senden (Test)."""
            pos = (aufruf.data.get("lat", hass.config.latitude), aufruf.data.get("lon", hass.config.longitude))
            s, d = await waechter._naechste(pos, aufruf.data.get("m", 150))
            _LOGGER.warning("HA Auto Ladewächter-Test: %s in %s m", s and (s.get("n") or s.get("op")), d and round(d))
            if s:
                waechter.gemeldet.clear()
                await waechter.melden(s, "Test", auto_ui=aufruf.data.get("auto", True))

        hass.services.async_register(DOMAIN, "ladewaechter_testen", ladewaechter_testen)

        async def ladesaeulen_testen(aufruf):
            from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

            from .ladesaeulen import holen  # noqa: PLC0415
            daten = await holen(hass, async_get_clientsession(hass), aufruf.data.get("lat", hass.config.latitude),
                                aufruf.data.get("lon", hass.config.longitude), aufruf.data.get("km", 20))
            _LOGGER.warning("HA Auto Ladesäulen-Test: %s Stück, %s von %s Kacheln fehlen, Status %s",
                            daten.get("anzahl"), daten.get("fehlend"), daten.get("kacheln"), daten.get("status"))

        hass.services.async_register(DOMAIN, "ladesaeulen_testen", ladesaeulen_testen)

        async def belegung_testen(aufruf):
            from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

            from . import belegung as modul  # noqa: PLC0415
            modul._cache.clear()
            la, lo, km = aufruf.data.get("lat", hass.config.latitude), aufruf.data.get("lon", hass.config.longitude), aufruf.data.get("km", 30)
            d = modul.mit_mobilithek(hass, await modul.holen(async_get_clientsession(hass), la, lo, km, hass), la, lo, km)
            st = d.get("standorte", [])
            mk = [x for x in st if x.get("adhoc")]
            _LOGGER.warning("HA Auto Mobilithek im Umkreis: %s mit Ad-hoc-Preis, %s mit Mobilithek-Status; Beispiele %s", len(mk),
                            sum(1 for x in st if str(x.get("quelle", "")).startswith("Mobilithek") and not x["veraltet"]),
                            [f"{x['op']} {x['adr']}: {x['adhoc']} frei {x['frei']}/{x['frei'] + x['belegt'] + x['gestoert'] + x['unbekannt']}" for x in mk[:4]])
            voll = [f"{x['op']} {x['adr']}" for x in st if not x["veraltet"] and x["frei"] == 0 and x["belegt"] > 0]
            _LOGGER.warning("HA Auto Belegung-Test: %s Standorte, %s aktuell, %s komplett belegt %s %s",
                            len(st), sum(1 for x in st if not x["veraltet"]), len(voll), voll[:8], d.get("fehler", ""))

        hass.services.async_register(DOMAIN, "belegung_testen", belegung_testen)

        async def saeule_suchen(aufruf):
            """Gespeicherte OSM-Ladesäulen per Text (Name/Betreiber/Adresse) suchen und samt Live-/Mobilithek-Daten loggen."""
            import math  # noqa: PLC0415

            from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

            from . import belegung as bel, ladesaeulen as ls  # noqa: PLC0415

            text = str(aufruf.data.get("suche", "")).lower()
            if ls._kacheln is None:   # nach Neustart erst laden
                await ls.holen(hass, async_get_clientsession(hass), hass.config.latitude, hass.config.longitude, 10)
            treffer = []
            for k in (ls._kacheln or {}).values():
                for s in k.get("l", []):
                    if text and text in " ".join(str(s.get(f) or "") for f in ("n", "op", "br", "adr")).lower():
                        treffer.append(s)
                    elif "lat" in aufruf.data and math.hypot((s["lat"] - aufruf.data["lat"]) * 111000,
                                                             (s["lon"] - aufruf.data["lon"]) * 70000) < aufruf.data.get("m", 400):
                        treffer.append(s)
            uniq = {s["id"]: s for s in treffer}
            for s in list(uniq.values())[:10]:
                d = bel.mit_mobilithek(hass, await bel.holen(async_get_clientsession(hass), s["lat"], s["lon"], 2, hass),
                                       s["lat"], s["lon"], 2)
                nah = [x for x in d.get("standorte", [])
                       if math.hypot((x["lat"] - s["lat"]) * 111000, (x["lon"] - s["lon"]) * 70000) < 150]
                _LOGGER.warning("HA Auto Säule %s: %s | Live/Register ≤150 m: %s", s.get("id"), s,
                                [{k: x.get(k) for k in ("op", "adr", "quelle", "frei", "belegt", "unbekannt", "veraltet", "adhoc", "stand")}
                                 for x in nah])
            _LOGGER.warning("HA Auto Säulensuche '%s': %s Treffer", text, len(uniq))

        hass.services.async_register(DOMAIN, "saeule_suchen", saeule_suchen)

        async def reichweite_testen(aufruf):
            from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

            import importlib  # noqa: PLC0415

            from . import reichweite as modul  # noqa: PLC0415
            modul = importlib.reload(modul)
            _rechnen = modul._rechnen
            start = time.time()
            try:
                d = await _rechnen(async_get_clientsession(hass), aufruf.data.get("lat", hass.config.latitude), aufruf.data.get("lon", hass.config.longitude),
                                   aufruf.data.get("akku", 84), aufruf.data.get("rw", 102), 0.15)
                _LOGGER.warning("HA Auto Reichweite-Test: %.0f s, %s Strahlen (%s fehlen), Straße Ø %s km, Luftlinie %s-%s km, Verbrauch %s kWh/100km, Strahlen %s",
                                time.time() - start, len(d["polygon"]), d["fehlend"], d["km_strasse_mittel"], d["km_luft_min"],
                                d["km_luft_max"], d["verbrauch_kwh_100km"], d["strahlen"][:6])
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("HA Auto Reichweite-Test fehlgeschlagen: %s", err)

        hass.services.async_register(DOMAIN, "reichweite_testen", reichweite_testen)

        async def ziel_testen(aufruf):
            from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

            import importlib  # noqa: PLC0415

            from . import reichweite as modul  # noqa: PLC0415
            modul = importlib.reload(modul)
            try:
                d = await modul.ziel_pruefen(async_get_clientsession(hass), aufruf.data["lat"], aufruf.data["lon"],
                                             aufruf.data["akku"], aufruf.data["rw"], aufruf.data["ziele"])
                _LOGGER.warning("HA Auto Ziel-Test: %s", d)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("HA Auto Ziel-Test fehlgeschlagen: %s", err)

        hass.services.async_register(DOMAIN, "ziel_testen", ziel_testen)

        async def route_testen(aufruf):
            from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

            import importlib  # noqa: PLC0415

            from . import route as modul  # noqa: PLC0415
            modul = importlib.reload(modul)
            start = time.time()
            try:
                d = await modul._rechnen(hass, async_get_clientsession(hass), (aufruf.data["lat"], aufruf.data["lon"]),
                                         (aufruf.data["nach_lat"], aufruf.data["nach_lon"]), aufruf.data["akku"], aufruf.data["rw"])
                kurz = [{k: v for k, v in x.items() if k != "form"} | {"stopps": [(s["saeule"].get("n"), s["saeule"].get("op"), s["ankunft"], s["laden_bis"], s["minuten"]) for s in x["stopps"]]}
                        for x in d.get("varianten", [])]
                _LOGGER.warning("HA Auto Route-Test: %.0f s, %s, gewählt %s (%s), %s", time.time() - start, d.get("fehler", ""),
                                d.get("gewaehlt"), d.get("grund"), kurz)
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("HA Auto Route-Test fehlgeschlagen: %s", err)

        hass.services.async_register(DOMAIN, "route_testen", route_testen)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.config_entries.async_unload_platforms(entry, ["switch", "sensor"])
    w = (hass.data.get(DOMAIN) or {}).get("ladewaechter") if isinstance(hass.data.get(DOMAIN), dict) else None
    if w:
        w.stoppen()
    fb = (hass.data.get(DOMAIN) or {}).get("fahrtenbuch") if isinstance(hass.data.get(DOMAIN), dict) else None
    if fb:
        fb.stoppen()
    rt = (hass.data.get(DOMAIN) or {}).get("routen") if isinstance(hass.data.get(DOMAIN), dict) else None
    if rt:
        rt.stoppen()
    pr = (hass.data.get(DOMAIN) or {}).get("pruefung") if isinstance(hass.data.get(DOMAIN), dict) else None
    if pr:
        pr.stoppen()
    ml = (hass.data.get(DOMAIN) or {}).get("mail") if isinstance(hass.data.get(DOMAIN), dict) else None
    if ml:
        ml.stoppen()
    cm = (hass.data.get(DOMAIN) or {}).get("community") if isinstance(hass.data.get(DOMAIN), dict) else None
    if cm:
        cm.stoppen()
    return True
