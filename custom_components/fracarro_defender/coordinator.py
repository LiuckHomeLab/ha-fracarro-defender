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
from homeassistant.util import dt as dt_util
from .alerts import TransitionTracker, build_notification
from .api import DefenderClient, DefenderError, PanelState
from .const import (CONF_ARM_USERS, CONF_CODE, CONF_DISARM_USERS, CONF_HOST,
                    CONF_NOTIFY_SERVICE, CONF_PORT, DEFAULT_PORT, DOMAIN,
                    is_authorized, normalize_notify_service, notify_toggle_key)
_LOGGER = logging.getLogger(__name__)
MAX_EVENTS = 50
class DefenderCoordinator(DataUpdateCoordinator[PanelState]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=5))
        self.entry = entry
        self._failed = 0
        self._locked_until = 0.0
        self._tracker = TransitionTracker()
        # Eventi osservati da HA (cronologici, max MAX_EVENTS). Non
        # persistono al riavvio: la memoria eventi centrale (s_mem_ev)
        # non è usata, formato risposta non verificato sul campo.
        self.events: list[dict] = []
        self.client = DefenderClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT), entry.data[CONF_CODE])
    async def _async_update_data(self) -> PanelState:
        try:
            state = await self.client.async_get_state()
        except DefenderError as err:
            raise UpdateFailed(str(err)) from err
        self._process_transitions(state)
        return state

    def _process_transitions(self, state: PanelState) -> None:
        """Eventi + notifiche critiche solo su transizioni reali.

        La prima osservazione nota è baseline silenziosa (vedi
        alerts.TransitionTracker): niente falsi allo startup.
        """
        timestamp = dt_util.now().isoformat(timespec="seconds")
        new_events = self._tracker.process(state, timestamp)
        if not new_events:
            return
        self.events = (self.events + new_events)[-MAX_EVENTS:]
        options = dict(self.entry.options or {})
        service = normalize_notify_service(options.get(CONF_NOTIFY_SERVICE))
        if service is None:
            return  # servizio vuoto/non valido: nessuna notifica
        for event in new_events:
            notification = build_notification(event)
            if notification is None:
                continue
            toggle, title, message = notification
            if not options.get(notify_toggle_key(toggle), True):
                continue
            self.hass.async_create_task(
                self._async_notify(service, title, message))

    async def _async_notify(self, service: str, title: str, message: str) -> None:
        try:
            await self.hass.services.async_call(
                "notify", service, {"title": title, "message": message},
                blocking=True)
        except Exception:  # noqa: BLE001 - notifica mai bloccante per il poll
            _LOGGER.warning(
                "Notifica allarme non inviata: servizio notify.%s "
                "non disponibile", service)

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
