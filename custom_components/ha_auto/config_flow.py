"""Config Flow für HA Auto: Eintrag anlegen und unter „Konfigurieren“ einstellen.

„Konfigurieren“ ist ein Menü: Fahrzeug & Handy, Ladetarife & Strompreis, Fahrten (Fahrtarten und
automatisierte Dokumentation per Mail). Änderungen werden gesammelt und mit „Speichern“ übernommen.
"""
from __future__ import annotations

import copy
import json
import os
import re

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import DOMAIN
from . import konfig
from .konfig import ROLLEN, SCHALTER, ZAHLEN

DOMAENEN = {
    "akku": "sensor", "reichweite": "sensor", "kilometerstand": "sensor", "standort": "device_tracker",
    "laedt": "binary_sensor", "stecker": "binary_sensor", "restladezeit": "sensor", "batterietemperatur": "sensor", "aussentemperatur": "sensor",
    "wetter": ["weather", "sensor"], "handy": "device_tracker", "android_auto": ["binary_sensor", "input_boolean"],
}
TAGE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
ALLE = "_alle"


def _auswahl(optionen: list[tuple[str, str]], mehrfach: bool = False, eigene: bool = False):
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=[selector.SelectOptionDict(value=v, label=l) for v, l in optionen], multiple=mehrfach,
        mode=selector.SelectSelectorMode.LIST if mehrfach else selector.SelectSelectorMode.DROPDOWN, custom_value=eigene))


def _notify_dienste(hass, aktuell: str | None = None) -> list[tuple[str, str]]:
    dienste = sorted(f"notify.{d}" for d in hass.services.async_services().get("notify", {}))
    if aktuell and aktuell not in dienste:
        dienste.insert(0, aktuell)
    return [(d, d) for d in dienste]


def _schema_fahrzeug(hass, werte: dict) -> vol.Schema:
    felder = {vol.Optional("zurueck", default=False): selector.BooleanSelector()}
    for rolle, (standard, _beschr) in ROLLEN.items():
        aktuell = werte.get(rolle) or standard
        if rolle == "benachrichtigung":
            continue          # wird aus dem Handy ermittelt (Companion App)
        else:
            felder[vol.Optional(rolle, description={"suggested_value": aktuell})] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=DOMAENEN[rolle]))
    for rolle, (standard, _beschr) in ZAHLEN.items():
        felder[vol.Optional(rolle, default=float(werte.get(rolle, standard)))] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=0.05, max=2, step=0.001, mode=selector.NumberSelectorMode.BOX))
    for rolle, (standard, _beschr) in SCHALTER.items():
        felder[vol.Optional(rolle, default=bool(werte.get(rolle, standard)))] = selector.BooleanSelector()
    felder[vol.Optional("steckertypen", default=werte.get("steckertypen") or konfig.STECKER_STANDARD)] = selector.SelectSelector(
        selector.SelectSelectorConfig(options=[selector.SelectOptionDict(value=k, label=v) for k, v in konfig.STECKERTYPEN.items()],
                                      multiple=True, mode=selector.SelectSelectorMode.LIST))
    return vol.Schema(felder)


def _karten() -> list[str]:
    pfad = os.path.join(os.path.dirname(__file__), "www", "tarife.json")
    try:
        with open(pfad, encoding="utf-8") as f:
            return [t["name"] for t in json.load(f).get("tarife", []) if t.get("name")]
    except (OSError, ValueError):
        return []


def _schluessel(name: str, vorhanden: set[str]) -> str:
    k = re.sub(r"[^a-z0-9]+", "_", name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")).strip("_") or "fahrt"
    basis, n = k, 2
    while k in vorhanden or k == "privat":
        k, n = f"{basis}_{n}", n + 1
    return k


class HAAutoAppConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Legt den einzigen Eintrag an; eingestellt wird danach unter „Konfigurieren“."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="HA Auto", data={})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HAAutoAppOptionsFlow()


class HAAutoAppOptionsFlow(config_entries.OptionsFlow):
    """Menü mit Unterseiten; alles wird erst mit „Speichern“ übernommen."""

    def __init__(self) -> None:
        self._opt: dict | None = None
        self._index: int | None = None
        self._geaendert = False

    def _o(self) -> dict:
        if self._opt is None:
            self._opt = copy.deepcopy(dict(self.config_entry.options))
            if not self._opt.get("fahrtarten"):
                self._opt["fahrtarten"] = copy.deepcopy(konfig.FAHRTARTEN_STANDARD)
            if not isinstance(self._opt.get("mail"), list):
                self._opt["mail"] = copy.deepcopy(konfig.MAIL_STANDARD)
            if not self._opt.get("fahrer"):
                handy = self._opt.get("handy") or ROLLEN["handy"][0]
                self._opt["fahrer"] = [{"name": "Fahrer 1", "handy": handy,
                                        "android_auto": self._opt.get("android_auto") or ROLLEN["android_auto"][0],
                                        "adresse": "sensor." + handy.split(".", 1)[-1] + "_geocoded_location"}]
        return self._opt

    def _hinweis(self) -> str:
        return ""

    def _sichern(self) -> None:
        """Jede Änderung sofort übernehmen (Optionen des Eintrags schreiben)."""
        self.hass.config_entries.async_update_entry(self.config_entry, options=copy.deepcopy(self._o()))

    # ------------------------------------------------------------------ Menü
    async def async_step_init(self, user_input=None):
        self._o()
        return self.async_show_menu(step_id="init", menu_options=["fahrzeug", "ladetarife", "fahrten", "fertig"],
                                    description_placeholders={"hinweis": self._hinweis()})

    async def async_step_fertig(self, user_input=None):
        return self.async_create_entry(data=self._o())

    async_step_speichern = async_step_fertig

    # ------------------------------------------------------------------ Fahrzeug & Handy
    async def async_step_fahrzeug(self, user_input=None):
        o = self._o()
        if user_input is not None:
            if user_input.get("zurueck"):
                return await self.async_step_init()
            for k in [r for r in ROLLEN if r != "benachrichtigung"] + list(ZAHLEN) + list(SCHALTER) + ["steckertypen"]:
                if k in user_input:
                    o[k] = user_input[k]
                else:
                    o.pop(k, None)
            self._sichern()
            return await self.async_step_init()
        return self.async_show_form(step_id="fahrzeug", data_schema=_schema_fahrzeug(self.hass, o))

    # ------------------------------------------------------------------ Ladetarife & Strompreis
    async def async_step_ladetarife(self, user_input=None):
        o = self._o()
        eigene = ", ".join(t.get("name", "?") for t in o.get("eigene_tarife") or []) or "keine"
        return self.async_show_menu(step_id="ladetarife", menu_options=["ladekarten", "tarif_waehlen", "tarif_neu", "init"],
                                    description_placeholders={"eigene": eigene})

    async def async_step_ladekarten(self, user_input=None):
        o = self._o()
        karten = await self.hass.async_add_executor_job(_karten)
        if user_input is not None:
            if user_input.get("zurueck"):
                return await self.async_step_ladetarife()
            wahl = user_input.get("tarife") or []
            o["tarife"] = list(wahl)
            o["strompreis"] = float(user_input.get("strompreis", konfig.STROMPREIS_STANDARD))
            self._sichern()
            return await self.async_step_ladetarife()
        aktuell = o["tarife"] if isinstance(o.get("tarife"), list) else karten
        schema = vol.Schema({
            vol.Optional("zurueck", default=False): selector.BooleanSelector(),
            vol.Optional("tarife", default=[k for k in aktuell if k in karten]): _auswahl([(k, k) for k in karten], mehrfach=True),
            vol.Optional("strompreis", default=float(o.get("strompreis", konfig.STROMPREIS_STANDARD))): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=2, step="any", unit_of_measurement="€/kWh", mode=selector.NumberSelectorMode.BOX)),
        })
        return self.async_show_form(step_id="ladekarten", data_schema=schema)

    async def async_step_tarif_waehlen(self, user_input=None):
        o = self._o()
        liste = o.get("eigene_tarife") or []
        if user_input is not None:
            if user_input["tarif"] == "zurueck":
                return await self.async_step_ladetarife()
            self._index = int(user_input["tarif"])
            return await self.async_step_tarif()
        if not liste:
            return await self.async_step_tarif_neu()
        schema = vol.Schema({vol.Required("tarif", default="zurueck"): _auswahl([("zurueck", "⬅️ Zurück")] + [(str(i), t.get("name", "?")) for i, t in enumerate(liste)])})
        return self.async_show_form(step_id="tarif_waehlen", data_schema=schema)

    async def async_step_tarif_neu(self, user_input=None):
        self._index = None
        return await self.async_step_tarif()

    async def async_step_tarif(self, user_input=None):
        o = self._o()
        liste = o.setdefault("eigene_tarife", [])
        t = liste[self._index] if self._index is not None else {}
        fehler = {}
        if user_input is not None:
            if user_input.get("zurueck"):
                return await self.async_step_ladetarife()
            if user_input.get("loeschen") and self._index is not None:
                liste.pop(self._index)
                self._sichern()
                return await self.async_step_ladetarife()
            name = (user_input.get("name") or "").strip()
            if not name:
                fehler["name"] = "name_fehlt"
            if not fehler:
                neu = {"name": name, "eigen": float(user_input.get("eigen") or 0), "grund": float(user_input.get("grund") or 0),
                       "start": float(user_input.get("start") or 0), "netz": (user_input.get("netz") or "").strip()}
                if user_input.get("fremd") is not None:
                    neu["fremd"] = float(user_input["fremd"])
                if self._index is None:
                    liste.append(neu)
                else:
                    liste[self._index] = neu
                self._sichern()
                return await self.async_step_ladetarife()
        preis = lambda: selector.NumberSelector(selector.NumberSelectorConfig(  # noqa: E731
            min=0, max=5, step="any", unit_of_measurement="€/kWh", mode=selector.NumberSelectorMode.BOX))
        euro = lambda: selector.NumberSelector(selector.NumberSelectorConfig(  # noqa: E731
            min=0, max=100, step="any", unit_of_measurement="€", mode=selector.NumberSelectorMode.BOX))
        felder = {
            vol.Optional("zurueck", default=False): selector.BooleanSelector(),
            vol.Optional("name", default=t.get("name", "")): selector.TextSelector(),
            vol.Optional("eigen", default=float(t.get("eigen", 0.5))): preis(),
            vol.Optional("netz", description={"suggested_value": t.get("netz", "")}): selector.TextSelector(),
            vol.Optional("fremd", description={"suggested_value": t.get("fremd")}): preis(),
            vol.Optional("start", default=float(t.get("start", 0))): euro(),
            vol.Optional("grund", default=float(t.get("grund", 0))): euro(),
        }
        if self._index is not None:
            felder[vol.Optional("loeschen", default=False)] = selector.BooleanSelector()
        return self.async_show_form(step_id="tarif", data_schema=vol.Schema(felder), errors=fehler)

    # ------------------------------------------------------------------ Fahrten
    async def async_step_fahrten(self, user_input=None):
        o = self._o()
        arten = ", ".join(f["name"] for f in o["fahrtarten"]) or "–"
        mails = "; ".join(f"{m['name']} ({konfig.INTERVALLE.get(m.get('intervall'), m.get('intervall'))})" for m in o["mail"]) or "keine"
        return self.async_show_menu(step_id="fahrten",
                                    menu_options=["fahrtart_waehlen", "fahrtart_neu", "fahrer_waehlen", "fahrer_neu",
                                                  "mail_waehlen", "mail_neu", "init"],
                                    description_placeholders={"arten": arten, "mails": mails,
                                                              "fahrer": ", ".join(f.get("name", "?") for f in o["fahrer"])})

    async def async_step_fahrtart_waehlen(self, user_input=None):
        o = self._o()
        if user_input is not None:
            if user_input["fahrtart"] == "zurueck":
                return await self.async_step_fahrten()
            self._index = int(user_input["fahrtart"])
            return await self.async_step_fahrtart()
        if not o["fahrtarten"]:
            return await self.async_step_fahrtart_neu()
        schema = vol.Schema({vol.Required("fahrtart", default="zurueck"): _auswahl([("zurueck", "⬅️ Zurück")] + [(str(i), f["name"]) for i, f in enumerate(o["fahrtarten"])])})
        return self.async_show_form(step_id="fahrtart_waehlen", data_schema=schema)

    async def async_step_fahrtart_neu(self, user_input=None):
        self._index = None
        return await self.async_step_fahrtart()

    async def async_step_fahrtart(self, user_input=None):
        o = self._o()
        f = o["fahrtarten"][self._index] if self._index is not None else {}
        fehler = {}
        if user_input is not None:
            if user_input.get("zurueck"):
                return await self.async_step_fahrten()
            name = (user_input.get("name") or "").strip()
            if user_input.get("loeschen") and self._index is not None:
                weg = o["fahrtarten"].pop(self._index)
                for m in o["mail"]:
                    m["buecher"] = [b for b in m.get("buecher", []) if b != weg["key"]]
                self._sichern()
                return await self.async_step_fahrten()
            if not name:
                fehler["name"] = "name_fehlt"
            elif (user_input.get("zone_a") is None) != (user_input.get("zone_b") is None):
                fehler["zone_b"] = "zonen_paar"
            if not fehler:
                neu = dict(f)
                if self._index is None:
                    key = _schluessel(name, {x["key"] for x in o["fahrtarten"]})
                    neu.update({"key": key, "datei": f"fahrtenbuch_{key}.csv"})
                neu["name"] = name
                for k in ("schalter", "zone_a", "zone_b"):
                    if user_input.get(k):
                        neu[k] = user_input[k]
                    else:
                        neu.pop(k, None)
                if user_input.get("zeit_aktiv") and neu.get("zone_a"):
                    neu["zeit"] = {k: int(user_input.get(k, 0)) for k in ("tag_von", "uhr_von", "tag_bis", "uhr_bis")}
                else:
                    neu.pop("zeit", None)
                if self._index is None:
                    o["fahrtarten"].append(neu)
                else:
                    o["fahrtarten"][self._index] = neu
                self._sichern()
                return await self.async_step_fahrten()
        z = f.get("zeit") or {}
        tage = [(str(i), t) for i, t in enumerate(TAGE)]
        felder = {
            vol.Optional("zurueck", default=False): selector.BooleanSelector(),
            vol.Optional("name", default=f.get("name", "")): selector.TextSelector(),
            vol.Optional("schalter", description={"suggested_value": f.get("schalter")}): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="input_boolean")),
            vol.Optional("zone_a", description={"suggested_value": f.get("zone_a")}): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="zone")),
            vol.Optional("zone_b", description={"suggested_value": f.get("zone_b")}): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="zone")),
            vol.Optional("zeit_aktiv", default=bool(z)): selector.BooleanSelector(),
            vol.Optional("tag_von", default=str(z.get("tag_von", 0))): _auswahl(tage),
            vol.Optional("uhr_von", default=int(z.get("uhr_von", 0))): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, step=1, unit_of_measurement="Uhr", mode=selector.NumberSelectorMode.BOX)),
            vol.Optional("tag_bis", default=str(z.get("tag_bis", 6))): _auswahl(tage),
            vol.Optional("uhr_bis", default=int(z.get("uhr_bis", 23))): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, step=1, unit_of_measurement="Uhr", mode=selector.NumberSelectorMode.BOX)),
        }
        if self._index is not None:
            felder[vol.Optional("loeschen", default=False)] = selector.BooleanSelector()
        return self.async_show_form(step_id="fahrtart", data_schema=vol.Schema(felder), errors=fehler,
                                    description_placeholders={"datei": f.get("datei", "wird aus dem Namen gebildet")})

    # ------------------------------------------------------------------ Fahrer & Handys
    async def async_step_fahrer_waehlen(self, user_input=None):
        o = self._o()
        if user_input is not None:
            if user_input["fahrer"] == "zurueck":
                return await self.async_step_fahrten()
            self._index = int(user_input["fahrer"])
            return await self.async_step_fahrer()
        schema = vol.Schema({vol.Required("fahrer", default="zurueck"): _auswahl([("zurueck", "⬅️ Zurück")] + [(str(i), f.get("name", "?")) for i, f in enumerate(o["fahrer"])])})
        return self.async_show_form(step_id="fahrer_waehlen", data_schema=schema)

    async def async_step_fahrer_neu(self, user_input=None):
        self._index = None
        return await self.async_step_fahrer()

    async def async_step_fahrer(self, user_input=None):
        o = self._o()
        f = o["fahrer"][self._index] if self._index is not None else {}
        fehler = {}
        arten = [("_keine", "keine feste Fahrtart (Schalter, dann Automatik)")] + [(x["key"], x["name"]) for x in o["fahrtarten"]] + [
            (konfig.PRIVAT["key"], konfig.PRIVAT["name"])]
        if user_input is not None:
            if user_input.get("zurueck"):
                return await self.async_step_fahrten()
            if user_input.get("loeschen") and self._index is not None:
                if len(o["fahrer"]) > 1:
                    o["fahrer"].pop(self._index)
                    self._sichern()
                return await self.async_step_fahrten()
            name = (user_input.get("name") or "").strip()
            if not name:
                fehler["name"] = "name_fehlt"
            elif any(x.get("name") == name for i, x in enumerate(o["fahrer"]) if i != self._index):
                fehler["name"] = "name_doppelt"
            elif not user_input.get("handy") or not user_input.get("android_auto"):
                fehler["handy"] = "handy_fehlt"
            if not fehler:
                neu = {"name": name, "handy": user_input["handy"], "android_auto": user_input["android_auto"]}
                if user_input.get("adresse"):
                    neu["adresse"] = user_input["adresse"]
                if user_input.get("fahrtart") not in (None, "", "_keine"):
                    neu["fahrtart"] = user_input["fahrtart"]
                if self._index is None:
                    o["fahrer"].append(neu)
                else:
                    o["fahrer"][self._index] = neu
                self._sichern()
                return await self.async_step_fahrten()
        felder = {
            vol.Optional("zurueck", default=False): selector.BooleanSelector(),
            vol.Optional("name", default=f.get("name", "")): selector.TextSelector(),
            vol.Optional("fahrtart", default=f.get("fahrtart") or "_keine"): _auswahl(arten),
            (vol.Optional("handy", default=f["handy"]) if f.get("handy") else vol.Optional("handy")): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="device_tracker")),
            (vol.Optional("android_auto", default=f["android_auto"]) if f.get("android_auto") else vol.Optional("android_auto")):
                selector.EntitySelector(selector.EntitySelectorConfig(domain=["binary_sensor", "input_boolean"])),
            vol.Optional("adresse", description={"suggested_value": f.get("adresse")}): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")),
        }
        if self._index is not None and len(o["fahrer"]) > 1:
            felder[vol.Optional("loeschen", default=False)] = selector.BooleanSelector()
        return self.async_show_form(step_id="fahrer", data_schema=vol.Schema(felder), errors=fehler)

    # ------------------------------------------------------------------ Dokumentation per Mail
    async def async_step_mail_waehlen(self, user_input=None):
        o = self._o()
        if user_input is not None:
            if user_input["auftrag"] == "zurueck":
                return await self.async_step_fahrten()
            self._index = int(user_input["auftrag"])
            return await self.async_step_mail()
        if not o["mail"]:
            return await self.async_step_mail_neu()
        schema = vol.Schema({vol.Required("auftrag", default="zurueck"): _auswahl([("zurueck", "⬅️ Zurück")] + [(str(i), m["name"]) for i, m in enumerate(o["mail"])])})
        return self.async_show_form(step_id="mail_waehlen", data_schema=schema)

    async def async_step_mail_neu(self, user_input=None):
        self._index = None
        return await self.async_step_mail()

    async def async_step_mail(self, user_input=None):
        o = self._o()
        m = o["mail"][self._index] if self._index is not None else {}
        buecher = [(ALLE, "Alle Fahrtenbücher")] + [(f["key"], f["name"]) for f in o["fahrtarten"]] + [(konfig.PRIVAT["key"], konfig.PRIVAT["name"])]
        fehler = {}
        if user_input is not None:
            if user_input.get("zurueck"):
                return await self.async_step_fahrten()
            if user_input.get("loeschen") and self._index is not None:
                o["mail"].pop(self._index)
                self._sichern()
                return await self.async_step_fahrten()
            wahl = user_input.get("buecher") or []
            if not (user_input.get("name") or "").strip():
                fehler["name"] = "name_fehlt"
            elif not wahl:
                fehler["buecher"] = "buch_fehlt"
            elif not user_input.get("dienst"):
                fehler["dienst"] = "dienst_fehlt"
            if not fehler:
                neu = {"name": user_input["name"].strip(), "dienst": user_input["dienst"],
                       "buecher": [ALLE] if ALLE in wahl else wahl,
                       "intervall": user_input.get("intervall", "monatlich"), "format": user_input.get("format", "xlsx")}
                if self._index is None:
                    o["mail"].append(neu)
                else:
                    o["mail"][self._index] = neu
                self._sichern()
                return await self.async_step_fahrten()
        felder = {
            vol.Optional("zurueck", default=False): selector.BooleanSelector(),
            vol.Optional("name", default=m.get("name", "")): selector.TextSelector(),
            vol.Required("buecher", default=m.get("buecher", [ALLE])): _auswahl(buecher, mehrfach=True),
            vol.Required("intervall", default=m.get("intervall", "monatlich")): _auswahl(list(konfig.INTERVALLE.items())),
            vol.Required("format", default=m.get("format", "xlsx")): _auswahl(list(konfig.FORMATE.items())),
            (vol.Optional("dienst", default=m["dienst"]) if m.get("dienst") else vol.Optional("dienst")): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="notify", integration="smtp")),
        }
        if self._index is not None:
            felder[vol.Optional("loeschen", default=False)] = selector.BooleanSelector()
        return self.async_show_form(step_id="mail", data_schema=vol.Schema(felder), errors=fehler)
