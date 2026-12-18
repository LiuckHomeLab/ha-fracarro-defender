"""Config flow: host, porta, codice utente (mai in chat)."""
from __future__ import annotations
from typing import Any
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (NumberSelector, NumberSelectorConfig, SelectOptionDict,
    SelectSelector, SelectSelectorConfig, SelectSelectorMode, TextSelector, TextSelectorConfig, TextSelectorType)
from .api import DefenderAuthError, DefenderClient, DefenderError
from .const import CONF_ARM_USERS, CONF_CODE, CONF_DISARM_USERS, CONF_HOST, CONF_PORT, DEFAULT_PORT, DOMAIN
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
    """Chi puo armare/disarmare: selezione utenti HA, separata per azione."""

    def __init__(self, config_entry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data={
                CONF_ARM_USERS: list(user_input.get(CONF_ARM_USERS) or []),
                CONF_DISARM_USERS: list(user_input.get(CONF_DISARM_USERS) or []),
            })
        users = await self.hass.auth.async_get_users()
        options = [SelectOptionDict(value=user.id, label=user.name or user.id)
                   for user in users if user.is_active and not user.system_generated]
        selector = SelectSelector(SelectSelectorConfig(
            options=options, multiple=True, mode=SelectSelectorMode.LIST))
        current = self._entry.options or {}
        # Mai configurato: preseleziona gli amministratori (default attuale).
        admins = [user.id for user in users if user.is_active and user.is_admin
                  and not user.system_generated]
        schema = vol.Schema({
            vol.Optional(CONF_ARM_USERS, default=list(current.get(CONF_ARM_USERS, admins))): selector,
            vol.Optional(CONF_DISARM_USERS, default=list(current.get(CONF_DISARM_USERS, admins))): selector,
        })
        return self.async_show_form(step_id="init", data_schema=schema)
