"""Fracarro Defender."""
from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, PLATFORMS
from .coordinator import DefenderCoordinator
from .websocket import async_register_websocket

CONFIG_SCHEMA = vol.Schema({DOMAIN: vol.Schema({})}, extra=vol.ALLOW_EXTRA)

# Servizi comandi: codice allarme obbligatorio a ogni chiamata,
# permessi utente e lockout verificati lato server nel coordinator.
# Nessun servizio di attivazione/esclusione uscite: sola lettura.
_SERVICE_SCHEMA = vol.Schema({
    vol.Optional("entry_id"): cv.string,
    vol.Required("code"): cv.string,
})
_PARTITION_SCHEMA = _SERVICE_SCHEMA.extend({
    vol.Required("partition"): vol.All(vol.Coerce(int), vol.Range(min=1)),
})
_LINE_SCHEMA = _SERVICE_SCHEMA.extend({
    vol.Required("line"): vol.All(vol.Coerce(int), vol.Range(min=1)),
})


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> DefenderCoordinator:
    entries = hass.data.get(DOMAIN) or {}
    entry_id = call.data.get("entry_id")
    if entry_id:
        coordinator = entries.get(entry_id)
        if coordinator is None:
            raise HomeAssistantError("Configurazione allarme non trovata")
        return coordinator
    if len(entries) != 1:
        raise HomeAssistantError(
            "Specifica entry_id: piu configurazioni allarme presenti"
            if entries else "Nessuna configurazione allarme attiva")
    return next(iter(entries.values()))


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    async_register_websocket(hass)
    async def _arm_partition(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_command(
            True, call.data["code"], call.context.user_id,
            call.data["partition"])

    async def _disarm_partition(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_command(
            False, call.data["code"], call.context.user_id,
            call.data["partition"])

    async def _exclude_line(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_set_line_exclusion(
            call.data["line"], True, call.data["code"],
            call.context.user_id)

    async def _include_line(call: ServiceCall) -> None:
        await _coordinator(hass, call).async_set_line_exclusion(
            call.data["line"], False, call.data["code"],
            call.context.user_id)

    hass.services.async_register(
        DOMAIN, "arm_partition", _arm_partition, schema=_PARTITION_SCHEMA)
    hass.services.async_register(
        DOMAIN, "disarm_partition", _disarm_partition,
        schema=_PARTITION_SCHEMA)
    hass.services.async_register(
        DOMAIN, "exclude_line", _exclude_line, schema=_LINE_SCHEMA)
    hass.services.async_register(
        DOMAIN, "include_line", _include_line, schema=_LINE_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = DefenderCoordinator(hass, entry)
    await coordinator.async_load_events()
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    for unsub in coordinator.async_register_fingerprint_listeners():
        entry.async_on_unload(unsub)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(
        entry, [Platform(p) for p in PLATFORMS])
    # Prima lettura memoria eventi centrale in background (sola lettura).
    coordinator._maybe_fetch_panel_events(force=True)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(
        entry, [Platform(p) for p in PLATFORMS])
    if ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return ok


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
