"""Community-Kartenpreise: von HA-Auto-Nutzern gemeldete Preise (GitHub, community/preise.json).

Gemeldet wird über ein Formular auf GitHub (Issue); eine GitHub Action prüft die Meldung und übernimmt einen Preis,
sobald zwei verschiedene Nutzer denselben Wert gemeldet haben. HA Auto lädt die Datei beim Start und danach alle 12 Stunden
und merkt sich den letzten Stand (offline nutzbar). Abschaltbar über die Option „community_preise“.
"""
from __future__ import annotations

import logging
from datetime import timedelta

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from . import konfig

_LOGGER = logging.getLogger(__name__)
URL = "https://raw.githubusercontent.com/HGS2903/ha-auto/main/community/preise.json"
MELDEN = "https://github.com/HGS2903/ha-auto/issues/new?template=kartenpreis.yml"
INTERVALL = timedelta(hours=12)


class Community:
    def __init__(self, hass: HomeAssistant, schluessel: str) -> None:
        self.hass = hass
        self.store = Store(hass, 1, schluessel)
        self._abmelden = None

    async def starten(self) -> None:
        gespeichert = await self.store.async_load() or {}
        konfig.community_setzen(gespeichert.get("preise") or [])
        self.hass.async_create_background_task(self.laden(), "ha_auto_community_preise")
        self._abmelden = async_track_time_interval(self.hass, self._zeit, INTERVALL)

    def stoppen(self) -> None:
        if self._abmelden:
            self._abmelden()
            self._abmelden = None

    async def _zeit(self, _jetzt) -> None:
        await self.laden()

    async def laden(self) -> int:
        if not konfig.schalter("community_preise"):
            return 0
        try:
            async with async_get_clientsession(self.hass).get(URL, timeout=aiohttp.ClientTimeout(total=20)) as antwort:
                if antwort.status == 404:
                    return 0
                antwort.raise_for_status()
                daten = await antwort.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.info("HA Auto: Community-Kartenpreise nicht abrufbar (%s) – letzter Stand bleibt", err)
            return -1
        preise = [p for p in (daten or {}).get("preise") or [] if isinstance(p, dict) and p.get("karte") and p.get("betreiber")
                  and isinstance(p.get("preis"), (int, float)) and 0.1 <= p["preis"] <= 2]
        konfig.community_setzen(preise)
        await self.store.async_save({"preise": preise, "stand": (daten or {}).get("stand")})
        return len(preise)
