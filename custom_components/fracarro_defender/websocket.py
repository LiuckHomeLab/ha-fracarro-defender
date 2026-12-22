"""Comandi websocket per la conferma con impronta (Habix Confirm).

La card chiede l'avvio della sfida per l'entita allarme mostrata:
coordinatore e partizione sono derivati lato server dal registry
(unique_id), mai fidandosi di valori passati dal browser. Permessi
arm/disarm e codice restano verificati nel coordinator; il codice
allarme non lascia mai Home Assistant.
"""

from __future__ import annotations

import re

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN


def _resolve(hass: HomeAssistant, entity_id: str | None):
    """(coordinator, partition|None) dall'entity_id, lato server."""
    entries = hass.data.get(DOMAIN) or {}
    if entity_id:
        entry = er.async_get(hass).async_get(entity_id)
        if entry is None or entry.platform != DOMAIN:
            raise HomeAssistantError("Entita allarme non riconosciuta")
        coordinator = entries.get(entry.config_entry_id)
        if coordinator is None:
            raise HomeAssistantError("Configurazione allarme non attiva")
        match = re.search(r"_partizione_(\d+)$", entry.unique_id or "")
        return coordinator, int(match.group(1)) if match else None
    if len(entries) != 1:
        raise HomeAssistantError("Specifica l'entita allarme")
    return next(iter(entries.values())), None


def _handler(method: str):
    async def _run(hass, connection, msg):
        user = connection.user
        if not user:
            connection.send_error(msg["id"], "not_allowed",
                                  "Utente non autenticato")
            return
        try:
            coordinator, partition = _resolve(
                hass, msg.get("entity_id"))
            if method == "fingerprint_start":
                result = await coordinator.async_fingerprint_start(
                    msg.get("action") == "arm", user.id, partition)
            else:
                result = await coordinator.async_fingerprint_result(
                    user.id, msg.get("ref") or "")
        except HomeAssistantError as err:
            connection.send_error(msg["id"], "alarm_error", str(err))
            return
        connection.send_result(msg["id"], result)

    # async_response obbligatorio: senza, HA non esegue mai la
    # coroutine e la card resta in attesa (bug noto suite Habix).
    return websocket_api.async_response(_run)


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    for name in ("fingerprint_start", "fingerprint_result"):
        websocket_api.async_register_command(
            hass, f"{DOMAIN}/{name}", _handler(name),
            websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({
                vol.Required("type"): f"{DOMAIN}/{name}",
                vol.Optional("entity_id"): str,
                vol.Optional("action"): vol.In(["arm", "disarm"]),
                vol.Optional("ref"): str,
            }))
