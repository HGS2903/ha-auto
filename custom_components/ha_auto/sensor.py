"""HA Auto – Außentemperatur am Auto (sensor.ha_auto_temperatur_am_auto), geprüft.

Der Sensor holt die Lufttemperatur an der Position des Autos beim freien Wetterdienst Open-Meteo (open-meteo.com,
ohne Schlüssel, nicht kommerziell): alle 30 Minuten und sofort, wenn das Auto mehr als 3 km weiter steht.
Meldet die Auto-Integration eine Außentemperatur, gilt diese – solange sie plausibel ist. Fehlt sie oder weicht sie
mehr als ABWEICHUNG °C vom Wetterdienst ab, gilt der Wetterdienst; eine Abweichung wird gemeldet (höchstens alle 12 Std.).
Alle Teile von HA Auto (App, Ladewächter, Fahrtenbuch) lesen die Temperatur aus diesem Sensor.
"""
from __future__ import annotations

import logging
import math
from datetime import timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval

from . import konfig

_LOGGER = logging.getLogger(__name__)
URL = "https://api.open-meteo.com/v1/forecast"
TAKT = timedelta(minutes=30)
WEITER_M = 3000
ABWEICHUNG = 8.0          # °C
MELDEN_ALLE = timedelta(hours=12)


def _abstand(a: tuple[float, float], b: tuple[float, float]) -> float:
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    return 2 * r * math.asin(math.sqrt(math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([TemperaturAmAuto()])


class TemperaturAmAuto(SensorEntity):
    _attr_has_entity_name = False
    _attr_name = "HA Auto Temperatur am Auto"
    _attr_unique_id = "temperatur_am_auto"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_icon = "mdi:thermometer-auto"
    _attr_should_poll = False

    def __init__(self) -> None:
        self.entity_id = "sensor.ha_auto_temperatur_am_auto"
        self._pos: tuple[float, float] | None = None
        self._attr_native_value = None
        self._attr_extra_state_attributes = {"quelle": "Open-Meteo (open-meteo.com)"}
        self._wetter: float | None = None
        self._wetter_attr: dict = {}
        self._gemeldet = None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_track_time_interval(self.hass, self._takt, TAKT))
        e = konfig.e("standort")
        if e:
            self.async_on_remove(async_track_state_change_event(self.hass, [e], self._bewegt))
        a = konfig.e("aussentemperatur")
        if a:
            self.async_on_remove(async_track_state_change_event(self.hass, [a], lambda _ev: self._bewerten()))
        self.hass.async_create_task(self._holen())

    async def _takt(self, _now=None) -> None:
        await self._holen()

    @callback
    def _bewegt(self, ev: Event) -> None:
        neu = self._position()
        if neu and (self._pos is None or _abstand(self._pos, neu) > WEITER_M):
            self.hass.async_create_task(self._holen())

    def _position(self) -> tuple[float, float] | None:
        st = self.hass.states.get(konfig.e("standort") or "")
        try:
            return float(st.attributes["latitude"]), float(st.attributes["longitude"])
        except (AttributeError, KeyError, TypeError, ValueError):
            return None

    def _ort(self) -> str:
        st = self.hass.states.get(konfig.e("standort") or "")
        if not st:
            return ""
        if st.state == "home":
            z = self.hass.states.get("zone.home")
            return z.name if z else "Zuhause"
        if st.state not in ("not_home", "unknown", "unavailable"):
            z = next((z for z in self.hass.states.async_all("zone") if z.name == st.state or z.entity_id == f"zone.{st.state}"), None)
            return z.name if z else st.state
        return ""

    async def _holen(self) -> None:
        pos = self._position()
        quelle_pos = "Auto"
        if pos is None:
            pos, quelle_pos = (self.hass.config.latitude, self.hass.config.longitude), "Zuhause (Auto ohne Standort)"
        try:
            s = async_get_clientsession(self.hass)
            async with s.get(URL, params={"latitude": round(pos[0], 3), "longitude": round(pos[1], 3),
                                          "current": "temperature_2m", "timezone": "auto"}, timeout=20) as r:
                r.raise_for_status()
                j = await r.json()
            wert = j["current"]["temperature_2m"]
        except Exception as err:  # noqa: BLE001 – Wetterdienst nicht erreichbar: alten Wert behalten
            _LOGGER.debug("HA Auto: Temperatur am Auto nicht abrufbar: %s", err)
            return
        self._pos = pos
        self._wetter = round(float(wert), 1)
        self._wetter_attr = {"position": quelle_pos, "ort": self._ort(), "latitude": round(pos[0], 3),
                             "longitude": round(pos[1], 3), "messzeit": j.get("current", {}).get("time")}
        self._bewerten()

    def _auto_wert(self) -> float | None:
        st = self.hass.states.get(konfig.e("aussentemperatur") or "")
        try:
            v = float(st.state)
        except (AttributeError, TypeError, ValueError):
            return None
        return v if -40 <= v <= 55 else None

    @callback
    def _bewerten(self) -> None:
        """Auto-Wert nehmen, wenn vorhanden und plausibel; sonst Wetterdienst. Abweichungen melden."""
        auto, wetter = self._auto_wert(), self._wetter
        attr = {"wetterdienst": wetter, "auto": auto, "auto_entitaet": konfig.e("aussentemperatur") or None,
                "wetter_quelle": "Open-Meteo (open-meteo.com)", **self._wetter_attr}
        if auto is not None and (wetter is None or abs(auto - wetter) <= ABWEICHUNG):
            wert, attr["quelle"] = auto, "Auto"
        elif wetter is not None:
            wert, attr["quelle"] = wetter, "Wetterdienst am Standort des Autos"
            if auto is not None:
                attr["hinweis"] = f"Wert vom Auto ({auto:.1f} °C) weicht {abs(auto - wetter):.1f} °C vom Wetterdienst ab – Wetterdienst verwendet"
                self._melden(auto, wetter)
        else:
            return
        self._attr_native_value = round(wert, 1)
        self._attr_extra_state_attributes = attr
        self.async_write_ha_state()

    def _melden(self, auto: float, wetter: float) -> None:
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        jetzt = dt_util.utcnow()
        if self._gemeldet and jetzt - self._gemeldet < MELDEN_ALLE:
            return
        self._gemeldet = jetzt
        e = konfig.e("aussentemperatur")
        _LOGGER.warning("HA Auto: Außentemperatur vom Auto (%s: %.1f °C) weicht stark vom Wetterdienst ab (%.1f °C) – "
                        "der Wetterdienst wird verwendet", e, auto, wetter)
        self.hass.async_create_task(self.hass.services.async_call("persistent_notification", "create", {
            "notification_id": "ha_auto_temperatur",
            "title": "HA Auto: Außentemperatur vom Auto unplausibel",
            "message": (f"Dein Auto meldet **{auto:.1f} °C** ({e}), der Wetterdienst am Standort des Autos "
                        f"**{wetter:.1f} °C**. HA Auto rechnet deshalb mit dem Wetterdienst.\n\n"
                        "Prüfe in den Einstellungen von HA Auto unter *Fahrzeug & Entitäten → Fahrzeugdaten*, "
                        "ob als Außentemperatur der richtige Sensor gewählt ist (nicht z. B. die Batterie- oder Innentemperatur)."),
        }))
