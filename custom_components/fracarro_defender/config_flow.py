"""Config flow: host, porta, codice utente (mai in chat)."""
from __future__ import annotations
from typing import Any
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (BooleanSelector, NumberSelector, NumberSelectorConfig,
    SelectOptionDict, SelectSelector, SelectSelectorConfig, SelectSelectorMode,
    TextSelector, TextSelectorConfig, TextSelectorType)
from .api import DefenderAuthError, DefenderClient, DefenderError
from .const import (CONF_ARM_USERS, CONF_CODE, CONF_DISARM_USERS,
                    CONF_EVENTS_MAX, CONF_EVENTS_RETENTION_DAYS,
                    CONF_EXCLUDE_USERS, CONF_HOST, CONF_NOTIFY_OPEN_PATH,
                    CONF_NOTIFY_SERVICE,
                    CONF_PORT, DEFAULT_PORT, DOMAIN,
                    NOTIFY_TYPES, events_settings, notify_toggle_key)
class DefenderConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry):
        return DefenderOptionsFlow(config_entry)
    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            client = DefenderClient(async_get_clientsession(self.hass), user_input[CONF_HOST], int(user_input[CONF_PORT]), user_input[CONF_CODE])
            try:
                await client.async_test()
            except DefenderAuthError:
                errors["base"] = "invalid_auth"
            except DefenderError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(user_input[CONF_HOST])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=f"Fracarro Defender ({user_input[CONF_HOST]})", data={**user_input, CONF_PORT: int(user_input[CONF_PORT])})
        schema = vol.Schema({
            vol.Required(CONF_HOST): TextSelector(),
            vol.Required(CONF_PORT, default=DEFAULT_PORT): NumberSelector(NumberSelectorConfig(min=1, max=65535, mode="box")),
            vol.Required(CONF_CODE): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


class DefenderOptionsFlow(config_entries.OptionsFlow):
    """Permessi comandi (utenti HA per azione) e notifiche critiche.

    Servizio notify vuoto = nessuna notifica (nessun default nel
    codice); cancellarlo nelle opzioni lo disattiva davvero, perché
    le opzioni salvate sostituiscono per intero le precedenti.
    """

    def __init__(self, config_entry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            max_count, retention = events_settings(user_input)
            data = {
                CONF_ARM_USERS: list(user_input.get(CONF_ARM_USERS) or []),
                CONF_DISARM_USERS: list(user_input.get(CONF_DISARM_USERS) or []),
                CONF_EXCLUDE_USERS: list(user_input.get(CONF_EXCLUDE_USERS) or []),
                CONF_NOTIFY_SERVICE: str(user_input.get(CONF_NOTIFY_SERVICE) or "").strip(),
                # Vuoto = dashboard predefinita: cancellarlo lo ripristina.
                CONF_NOTIFY_OPEN_PATH: str(
                    user_input.get(CONF_NOTIFY_OPEN_PATH) or "").strip(),
                CONF_EVENTS_MAX: max_count,
                CONF_EVENTS_RETENTION_DAYS: retention,
            }
            for notify_type in NOTIFY_TYPES:
                key = notify_toggle_key(notify_type)
                data[key] = bool(user_input.get(key, True))
            return self.async_create_entry(title="", data=data)
        users = await self.hass.auth.async_get_users()
        options = [SelectOptionDict(value=user.id, label=user.name or user.id)
                   for user in users if user.is_active and not user.system_generated]
        selector = SelectSelector(SelectSelectorConfig(
            options=options, multiple=True, mode=SelectSelectorMode.LIST))
        current = self._entry.options or {}
        # Mai configurato: preseleziona gli amministratori (default attuale).
        admins = [user.id for user in users if user.is_active and user.is_admin
                  and not user.system_generated]
        # Esclusione linee mai configurata: preseleziona chi puo
        # disinserire (fallback attuale), o gli amministratori.
        exclude_default = list(current.get(
            CONF_EXCLUDE_USERS, current.get(CONF_DISARM_USERS, admins)))
        max_count, retention = events_settings(current)
        fields = {
            vol.Optional(CONF_ARM_USERS, default=list(current.get(CONF_ARM_USERS, admins))): selector,
            vol.Optional(CONF_DISARM_USERS, default=list(current.get(CONF_DISARM_USERS, admins))): selector,
            vol.Optional(CONF_EXCLUDE_USERS, default=exclude_default): selector,
            vol.Optional(CONF_EVENTS_MAX, default=max_count): NumberSelector(
                NumberSelectorConfig(min=10, max=500, step=10, mode="box")),
            vol.Optional(CONF_EVENTS_RETENTION_DAYS, default=retention): NumberSelector(
                NumberSelectorConfig(min=0, max=3650, step=1, mode="box")),
            vol.Optional(CONF_NOTIFY_SERVICE,
                         default=str(current.get(CONF_NOTIFY_SERVICE) or "")): TextSelector(),
            vol.Optional(CONF_NOTIFY_OPEN_PATH,
                         default=str(current.get(CONF_NOTIFY_OPEN_PATH) or "")): TextSelector(),
        }
        for notify_type in NOTIFY_TYPES:
            key = notify_toggle_key(notify_type)
            fields[vol.Optional(key, default=bool(current.get(key, True)))] = BooleanSelector()
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
