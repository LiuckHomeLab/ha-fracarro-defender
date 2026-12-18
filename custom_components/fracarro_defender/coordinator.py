"""Coordinator polling locale."""
from __future__ import annotations
from datetime import timedelta
import logging
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .api import DefenderClient, DefenderError, PanelState
from .const import CONF_CODE, CONF_HOST, CONF_PORT, DEFAULT_PORT, DOMAIN
_LOGGER = logging.getLogger(__name__)
class DefenderCoordinator(DataUpdateCoordinator[PanelState]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=5))
        self.entry = entry
        self.client = DefenderClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT), entry.data[CONF_CODE])
    async def _async_update_data(self) -> PanelState:
        try:
            return await self.client.async_get_state()
        except DefenderError as err:
            raise UpdateFailed(str(err)) from err
