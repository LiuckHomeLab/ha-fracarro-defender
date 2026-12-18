"""Coordinator polling locale."""
from __future__ import annotations
import asyncio
from datetime import timedelta
import hmac
import logging
import time
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .api import DefenderClient, DefenderError, PanelState
from .const import CONF_ARM_USERS, CONF_CODE, CONF_DISARM_USERS, CONF_HOST, CONF_PORT, DEFAULT_PORT, DOMAIN, is_authorized
_LOGGER = logging.getLogger(__name__)
class DefenderCoordinator(DataUpdateCoordinator[PanelState]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=5))
        self.entry = entry
        self._failed = 0
        self._locked_until = 0.0
        self.client = DefenderClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT), entry.data[CONF_CODE])
    async def _async_update_data(self) -> PanelState:
        try:
            return await self.client.async_get_state()
        except DefenderError as err:
            raise UpdateFailed(str(err)) from err

    @property
    def permissions(self) -> dict:
        options = dict(self.entry.options or {})
        return {
            "arm_users": list(options.get(CONF_ARM_USERS) or []),
            "disarm_users": list(options.get(CONF_DISARM_USERS) or []),
            "default_admins": CONF_ARM_USERS not in options and CONF_DISARM_USERS not in options,
        }

    async def async_command(self, armed: bool, code: str | None, user_id: str | None,
                            partition: int | None = None) -> None:
        """Verifica utente autorizzato + codice allarme, poi comanda la centrale."""
        action = "arm" if armed else "disarm"
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        if not is_authorized(self.entry.options, user_id, bool(user and user.is_admin), action):
            raise HomeAssistantError("Utente non autorizzato a comandare l'allarme")
        if time.monotonic() < self._locked_until:
            raise HomeAssistantError("Troppi tentativi errati: riprova tra qualche minuto")
        if not code or not hmac.compare_digest(str(code), str(self.entry.data[CONF_CODE])):
            self._failed += 1
            if self._failed >= 5:
                self._failed = 0
                self._locked_until = time.monotonic() + 300
            raise HomeAssistantError("Codice allarme errato")
        self._failed = 0
        try:
            await self.client.async_command(armed, partition)
        except DefenderError as err:
            raise HomeAssistantError(f"Comando allarme fallito: {err}") from err
        await self._async_refresh_after_command(armed, partition)

    def _command_reflected(self, armed: bool, partition: int | None) -> bool:
        """Lo stato letto dalla centrale rispecchia già il comando?"""
        data = self.data
        if data is None or not data.partitions:
            return False
        if partition is not None:
            part = next((p for p in data.partitions if p.number == partition), None)
            return part is not None and part.armed is armed
        if armed:
            return data.armed
        return not any(p.armed for p in data.partitions)

    async def _async_refresh_after_command(self, armed: bool,
                                           partition: int | None) -> None:
        """Aggiorna subito dopo il comando, senza attendere il poll.

        async_request_refresh passa dal debouncer del coordinator
        (cooldown di 10 s): dopo un disarmo la card restava sullo stato
        vecchio fino al poll successivo. Qui si usa async_refresh, che
        è immediato, forzando la priorità sullo stato centrale e
        riprovando a breve finché la centrale non rispecchia il comando
        (il MOD-LAN può impiegare un istante ad applicarlo). Se dopo i
        tentativi lo stato non è ancora allineato, resta il poll
        periodico a chiudere il cerchio: il comando è già stato
        accettato dalla centrale, non va segnalato come fallito.
        """
        for delay in (0.0, 0.6, 1.2, 2.0):
            if delay:
                await asyncio.sleep(delay)
            self.client.prefer_panel_state()
            await self.async_refresh()
            if self.last_update_success and self._command_reflected(armed, partition):
                return
        _LOGGER.debug(
            "Stato allarme non ancora allineato al comando (armed=%s, "
            "partition=%s) dopo i refresh immediati; attendo il poll",
            armed, partition)
