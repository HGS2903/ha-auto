"""HA Auto – ein Schalter je Fahrtart (switch.ha_auto_fahrtart_<key>).

Ist für die Fahrtart ein input_boolean eingetragen, spiegelt der Schalter ihn (Ein/Aus schaltet den input_boolean,
die alten Automationen sehen also dieselbe Wahl). Sonst merkt er sich seinen Zustand selbst; das Fahrtenbuch der
Integration schaltet ihn nach jeder Fahrt wieder aus. Die App „HA Auto“ setzt diese Schalter in Android Auto.
"""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from . import konfig
from .const import DOMAIN


def schalter_id(hass: HomeAssistant, key: str) -> str | None:
    """entity_id des eigenen Schalters einer Fahrtart (über die unique_id, auch wenn umbenannt)."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    return er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"fahrtart_{key}")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([FahrtartSchalter(f) for f in konfig.fahrtarten()])


class FahrtartSchalter(SwitchEntity, RestoreEntity):
    _attr_has_entity_name = False
    _attr_icon = "mdi:car-cog"

    def __init__(self, f: dict) -> None:
        self._key = f["key"]
        self._ib = f.get("schalter") or None
        self._attr_name = f"HA Auto Fahrtart {f.get('name') or f['key']}"
        self._attr_unique_id = f"fahrtart_{f['key']}"
        self.entity_id = f"switch.ha_auto_fahrtart_{f['key']}"
        self._an = False
        self._attr_extra_state_attributes = {"fahrtart": self._key, "input_boolean": self._ib}

    async def async_added_to_hass(self) -> None:
        if self._ib:
            @callback
            def _folgen(_event: Event) -> None:
                self.async_write_ha_state()
            self.async_on_remove(async_track_state_change_event(self.hass, [self._ib], _folgen))
        else:
            alt = await self.async_get_last_state()
            self._an = bool(alt and alt.state == "on")

    @property
    def is_on(self) -> bool:
        if self._ib:
            return self.hass.states.is_state(self._ib, "on")
        return self._an

    async def async_turn_on(self, **kwargs) -> None:
        if self._ib:
            await self.hass.services.async_call("input_boolean", "turn_on", {"entity_id": self._ib}, blocking=True)
        else:
            self._an = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        if self._ib:
            await self.hass.services.async_call("input_boolean", "turn_off", {"entity_id": self._ib}, blocking=True)
        else:
            self._an = False
        self.async_write_ha_state()
