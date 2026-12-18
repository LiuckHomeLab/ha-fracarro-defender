"""Config flow: host, porta, codice utente (mai in chat)."""
from __future__ import annotations
from typing import Any
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, TextSelector, TextSelectorConfig, TextSelectorType
from .api import DefenderAuthError, DefenderClient, DefenderError
from .const import CONF_CODE, CONF_HOST, CONF_PORT, DEFAULT_PORT, DOMAIN
class DefenderConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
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
