"""Coordinator polling locale."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import hmac
import logging
import secrets
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .alerts import TransitionTracker, build_notification_payload
from .api import DefenderClient, DefenderError, PanelState
from .const import (
    CONF_ARM_USERS, CONF_CODE, CONF_DISARM_USERS, CONF_EXCLUDE_USERS,
    CONF_HOST, CONF_NOTIFY_OPEN_PATH, CONF_NOTIFY_SERVICE, CONF_PORT,
    DEFAULT_PORT, DOMAIN, events_settings, is_authorized,
    normalize_notify_service, notify_open_uri, notify_toggle_key,
)
from .events import prune_events, sanitize_events

_LOGGER = logging.getLogger(__name__)
# Ogni quanto rileggere la memoria eventi centrale (sola lettura).
PANEL_EVENTS_INTERVAL = 300.0
STORE_VERSION = 1


class DefenderCoordinator(DataUpdateCoordinator[PanelState]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN,
                         update_interval=timedelta(seconds=5))
        self.entry = entry
        self._failed = 0
        self._locked_until = 0.0
        self._fingerprint_pending: dict = {}
        self._tracker = TransitionTracker()
        # Eventi osservati da HA (cronologici), persistiti nello Store
        # locale: sopravvivono al riavvio, cap/retention da opzioni.
        self.events: list[dict] = []
        # Eventi memoria centrale s_mem_ev (piu recente prima). Vuoti
        # finche la prima lettura non riesce: in quel caso il sensore
        # mostra gli osservati e dichiara la sorgente.
        self.panel_events: list[dict] = []
        self.panel_events_error: str | None = None
        self.panel_events_fetched_at: str | None = None
        self._panel_events_due = 0.0
        self._panel_events_task: asyncio.Task | None = None
        self._reconnect_event_key: str | None = None
        self._store = Store(hass, STORE_VERSION,
                            f"{DOMAIN}.{entry.entry_id}.events")
        self.client = DefenderClient(
            async_get_clientsession(hass), entry.data[CONF_HOST],
            entry.data.get(CONF_PORT, DEFAULT_PORT), entry.data[CONF_CODE])

    @property
    def events_max(self) -> int:
        return events_settings(self.entry.options)[0]

    @property
    def events_retention_days(self) -> int:
        return events_settings(self.entry.options)[1]

    async def async_load_events(self) -> None:
        """Carica gli eventi osservati persistiti (prima del primo poll)."""
        try:
            stored = await self._store.async_load()
        except Exception:  # noqa: BLE001 - Store corrotto: si riparte vuoti
            _LOGGER.warning("Eventi allarme persistiti non leggibili, "
                            "riparto da lista vuota")
            stored = None
        events = sanitize_events((stored or {}).get("events"))
        self.events = prune_events(events, self.events_max,
                                   self.events_retention_days, dt_util.now())

    def _schedule_store_save(self) -> None:
        self._store.async_delay_save(
            lambda: {"events": list(self.events)}, 10)

    async def _async_update_data(self) -> PanelState:
        try:
            state = await self.client.async_get_state()
        except DefenderError as err:
            raise UpdateFailed(str(err)) from err
        self._process_transitions(state)
        self._maybe_fetch_panel_events()
        return state

    # --- memoria eventi centrale -------------------------------------

    def _maybe_fetch_panel_events(self, force: bool = False) -> None:
        if self._panel_events_task and not self._panel_events_task.done():
            return
        if not force and time.monotonic() < self._panel_events_due:
            return
        self._panel_events_due = time.monotonic() + PANEL_EVENTS_INTERVAL
        self._panel_events_task = self.hass.async_create_task(
            self._async_fetch_panel_events())

    async def _async_fetch_panel_events(self) -> None:
        """Lettura s_mem_ev in background: mai bloccante per il poll.

        Se fallisce (firmware senza supporto, formato diverso) restano
        gli eventi osservati persistiti e l'errore e dichiarato negli
        attributi del sensore, senza falsi eventi.
        """
        try:
            events = await self.client.async_get_memory_events(
                known_names=self._known_names())
        except DefenderError as err:
            if self.panel_events_error is None:
                _LOGGER.warning(
                    "Memoria eventi centrale non letta (%s): uso gli "
                    "eventi osservati da Home Assistant", err)
            self.panel_events_error = str(err)
            return
        for event in events:
            event["timestamp"] = self._localize(event.get("timestamp"))
        self.panel_events = events[: self.events_max]
        self.panel_events_error = None
        self.panel_events_fetched_at = dt_util.now().isoformat(
            timespec="seconds")
        self.async_update_listeners()
        await self._async_reconnect_on_event_mismatch()

    async def _async_reconnect_on_event_mismatch(self) -> None:
        """Memoria eventi e stato letto in disaccordo: nuova sessione.

        Regressione 26-30/12/2026: inserimenti/disinserimenti da
        telecomando fisico (MOD-WL16) registrati in memoria eventi,
        ma s_get_all continuava a servire lo stato del 26/12. Se
        l'ultimo inserimento/disinserimento totale recente contraddice
        lo stato corrente, invalida la sessione MOD-LAN e rilegge
        subito con priorità centrale. Una sola volta per evento.
        """
        data = self.data
        if data is None or not getattr(data, "panel_known", False):
            return
        for event in self.panel_events:
            label = str(event.get("label") or "")
            if label.startswith("Disinserimento totale"):
                event_armed = False
            elif label.startswith("Inserimento totale"):
                event_armed = True
            else:
                continue
            timestamp = dt_util.parse_datetime(
                str(event.get("timestamp") or ""))
            if timestamp is None:
                return
            age = (dt_util.now() - timestamp).total_seconds()
            if age < -120 or age > 900:
                return
            current_armed = bool(data.armed or data.partially_armed)
            if event_armed == current_armed:
                return
            key = f"{event.get('timestamp')}|{event.get('code')}"
            if key == self._reconnect_event_key:
                return
            self._reconnect_event_key = key
            _LOGGER.warning(
                "Stato allarme in disaccordo con la memoria eventi "
                "(%s, stato letto armato=%s): nuova sessione MOD-LAN",
                label, current_armed)
            self.client.invalidate_session()
            self.client.prefer_panel_state()
            await self.async_refresh()
            return

    def _known_names(self) -> dict:
        """Nomi reali correnti per mappare i nomi evento "????"."""
        data = self.data
        if data is None:
            return {}
        return {
            "partition": {p.number: p.name for p in data.partitions},
            "line": {line.number: line.name for line in data.lines},
            "output": {o.number: o.name for o in data.outputs
                       if o.number is not None},
        }

    @staticmethod
    def _localize(timestamp):
        """Timestamp centrale naive -> fuso HA; None resta None."""
        if not timestamp:
            return None
        parsed = dt_util.parse_datetime(str(timestamp))
        if parsed is None:
            return None
        if parsed.tzinfo is None:
            parsed = dt_util.as_local(parsed.replace(
                tzinfo=dt_util.DEFAULT_TIME_ZONE))
        return parsed.isoformat(timespec="seconds")

    # --- transizioni osservate + notifiche ----------------------------

    def _process_transitions(self, state: PanelState) -> None:
        """Eventi + notifiche critiche solo su transizioni reali.

        La prima osservazione nota e baseline silenziosa (vedi
        alerts.TransitionTracker): niente falsi allo startup.
        """
        timestamp = dt_util.now().isoformat(timespec="seconds")
        new_events = self._tracker.process(state, timestamp)
        if not new_events:
            return
        for event in new_events:
            event.setdefault("source", "observed")
        self.events = prune_events(self.events + new_events,
                                   self.events_max,
                                   self.events_retention_days, dt_util.now())
        self._schedule_store_save()
        # La centrale ha registrato l'evento: rileggi la sua memoria
        # a breve (in background, senza bloccare il poll).
        self._panel_events_due = min(self._panel_events_due,
                                     time.monotonic() + 15)
        options = dict(self.entry.options or {})
        service = normalize_notify_service(options.get(CONF_NOTIFY_SERVICE))
        if service is None:
            return  # servizio vuoto/non valido: nessuna notifica
        open_uri = notify_open_uri(
            options.get(CONF_NOTIFY_OPEN_PATH), self._panel_entity_id())
        for event in new_events:
            notification = build_notification_payload(event, open_uri)
            if notification is None:
                continue
            toggle, payload = notification
            if not options.get(notify_toggle_key(toggle), True):
                continue
            self.hass.async_create_task(
                self._async_notify(service, payload))

    def _panel_entity_id(self) -> str:
        """Entity_id reale del pannello totale, dal registry.

        Derivato dall'unique_id dell'integrazione: segue eventuali
        rinomine dell'utente. Ripiego: suggested_object_id.
        """
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id(
            "alarm_control_panel", DOMAIN,
            f"{self.entry.entry_id}_allarme")
        return entity_id or "alarm_control_panel.fracarro_defender_allarme"

    async def _async_notify(self, service: str, payload: dict) -> None:
        try:
            await self.hass.services.async_call(
                "notify", service, payload, blocking=True)
        except Exception:  # noqa: BLE001 - notifica mai bloccante per il poll
            _LOGGER.warning(
                "Notifica allarme non inviata: servizio notify.%s "
                "non disponibile", service)

    # --- permessi e comandi -------------------------------------------

    @property
    def permissions(self) -> dict:
        options = dict(self.entry.options or {})
        return {
            "arm_users": list(options.get(CONF_ARM_USERS) or []),
            "disarm_users": list(options.get(CONF_DISARM_USERS) or []),
            "exclude_users": list(options.get(CONF_EXCLUDE_USERS) or []),
            "default_admins": not any(
                key in options for key in
                (CONF_ARM_USERS, CONF_DISARM_USERS, CONF_EXCLUDE_USERS)),
            # Opzioni pre-0.4.0 senza lista esclusione: vale disarm.
            "exclude_fallback_disarm": CONF_EXCLUDE_USERS not in options,
        }

    async def _async_authorize(self, action: str, code: str | None,
                               user_id: str | None) -> None:
        """Utente autorizzato + codice + lockout, lato server.

        Stesso contatore tentativi per arm/disarm/esclusione linee:
        5 codici errati = comandi bloccati 5 minuti.
        """
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        if not is_authorized(self.entry.options, user_id,
                             bool(user and user.is_admin), action):
            raise HomeAssistantError(
                "Utente non autorizzato a comandare l'allarme")
        if time.monotonic() < self._locked_until:
            raise HomeAssistantError(
                "Troppi tentativi errati: riprova tra qualche minuto")
        if not code or not hmac.compare_digest(
                str(code), str(self.entry.data[CONF_CODE])):
            self._failed += 1
            if self._failed >= 5:
                self._failed = 0
                self._locked_until = time.monotonic() + 300
            raise HomeAssistantError("Codice allarme errato")
        self._failed = 0

    async def async_command(self, armed: bool, code: str | None,
                            user_id: str | None,
                            partition: int | None = None) -> None:
        """Inserimento/disinserimento totale o singola partizione."""
        if partition is not None and self.data is not None \
                and self.data.partitions and not any(
                    p.number == partition for p in self.data.partitions):
            raise HomeAssistantError(f"Partizione {partition} non nota")
        await self._async_authorize("arm" if armed else "disarm",
                                    code, user_id)
        try:
            await self.client.async_command(armed, partition)
        except DefenderError as err:
            raise HomeAssistantError(f"Comando allarme fallito: {err}") from err
        await self._async_refresh_after_command(armed, partition)
        self._maybe_fetch_panel_events(force=True)

    async def async_confirmed_command(self, armed: bool,
                                      user_id: str | None,
                                      partition: int | None = None) -> None:
        """Comando con codice custodito, dopo conferma impronta.

        Solo per chiamanti interni che hanno GIÀ verificato una
        conferma con impronta valida e monouso per questo utente e
        questa azione (firma Habix Confirm su sfida non scaduta,
        consumata una sola volta: es. Habix Shortcuts). Il chiamante
        è responsabile di quella verifica: qui non arriva nessuna
        prova dell'impronta e il metodo NON è esposto come servizio
        Home Assistant, così automazioni e API non possono usarlo
        come bypass del codice.

        Il codice allarme è quello custodito nella configurazione e
        non lascia mai Home Assistant (mai sul telefono). I permessi
        arm/disarm dell'utente vengono comunque riverificati da
        ``async_command`` (con lockout condiviso): un utente senza
        permesso per l'azione richiesta viene rifiutato anche dopo
        una conferma impronta valida.
        """
        await self.async_command(
            armed, self.entry.data[CONF_CODE], user_id, partition)

    # --- conferma con impronta (Habix Confirm, opzionale) -----------
    # Il codice allarme resta solo in HA: la sfida firmata con
    # l'impronta autorizza il comando, che viene eseguito lato server
    # con il codice custodito nella configurazione. Permessi arm/
    # disarm verificati sia alla richiesta sia all'esecuzione.
    def async_register_fingerprint_listeners(self):
        return [
            self.hass.bus.async_listen(
                "habix_confirm_confirmed", self._on_confirm_event),
            self.hass.bus.async_listen(
                "habix_confirm_denied", self._on_confirm_event),
        ]

    async def async_fingerprint_start(self, armed: bool,
                                      user_id: str | None,
                                      partition: int | None = None) -> dict:
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        if not is_authorized(self.entry.options, user_id,
                             bool(user and user.is_admin),
                             "arm" if armed else "disarm"):
            raise HomeAssistantError(
                "Utente non autorizzato a comandare l'allarme")
        if partition is not None and self.data is not None \
                and self.data.partitions and not any(
                    p.number == partition for p in self.data.partitions):
            raise HomeAssistantError(f"Partizione {partition} non nota")
        manager = self.hass.data.get("habix_confirm")
        if manager is None:
            raise HomeAssistantError(
                "Habix Confirm non installata: usa il codice")
        ref = secrets.token_hex(16)
        challenge = manager.create_challenge(
            action_id="fracarro_defender.arm" if armed
            else "fracarro_defender.disarm",
            title="Arma l'allarme" if armed else "Disarma l'allarme",
            description=("Conferma con l'impronta per armare l'allarme."
                         if armed else
                         "Conferma con l'impronta per disarmare l'allarme."),
            data={"ref": ref, "entry_id": self.entry.entry_id,
                  "partition": partition},
            user_id=user_id)
        if challenge is None:
            raise HomeAssistantError(
                "Nessun telefono Habix Confirm abbinato al tuo utente: "
                "usa il codice o abbina il telefono in Habix Confirm")
        self._fingerprint_pending = {
            k: v for k, v in self._fingerprint_pending.items()
            if v["expires"] > time.time()}
        self._fingerprint_pending[ref] = {
            "user_id": user_id, "armed": armed, "partition": partition,
            "state": "pending", "error": None,
            "expires": time.time() + 90}
        return {"ok": True, "ref": ref,
                "challenge_id": challenge["challenge_id"]}

    @callback
    def _on_confirm_event(self, event) -> None:
        # @callback obbligatorio: senza, HA esegue il listener in un
        # thread executor e async_create_task viene rifiutato
        # (thread-safety), quindi il comando non parte mai.
        data = event.data or {}
        if data.get("action_id") not in (
                "fracarro_defender.arm", "fracarro_defender.disarm"):
            return
        payload = data.get("data") or {}
        if payload.get("entry_id") != self.entry.entry_id:
            return
        ref = payload.get("ref") or ""
        pending = self._fingerprint_pending.get(ref)
        if not pending or pending["user_id"] != data.get("user_id"):
            return
        if pending["state"] != "pending":
            return  # monouso: gia in esecuzione/chiusa
        if event.event_type != "habix_confirm_confirmed":
            pending["state"] = "denied"
            pending["expires"] = time.time() + 60
            return
        pending["state"] = "executing"
        pending["expires"] = time.time() + 120
        self.hass.async_create_task(
            self._async_fingerprint_execute(ref, pending))

    async def _async_fingerprint_execute(self, ref, pending) -> None:
        try:
            # Codice custodito in HA, mai sul telefono; permessi e
            # codice riverificati da async_command.
            await self.async_confirmed_command(
                pending["armed"], pending["user_id"],
                pending["partition"])
        except HomeAssistantError as err:
            pending["state"] = "error"
            pending["error"] = str(err)
        else:
            pending["state"] = "done"
        pending["expires"] = time.time() + 60

    async def async_fingerprint_result(self, user_id, ref) -> dict:
        pending = self._fingerprint_pending.get(ref or "")
        if (not pending or pending["user_id"] != user_id
                or pending["expires"] < time.time()):
            self._fingerprint_pending.pop(ref or "", None)
            return {"state": "expired"}
        state = pending["state"]
        if state in ("denied", "done", "error"):
            self._fingerprint_pending.pop(ref, None)
        return {"state": state, "error": pending.get("error")}

    async def async_set_line_exclusion(self, number: int, excluded: bool,
                                       code: str | None,
                                       user_id: str | None) -> None:
        """Escludi/includi una linea (s_line_exclusion), mai uscite."""
        if self.data is not None and self.data.lines and not any(
                line.number == number for line in self.data.lines):
            raise HomeAssistantError(f"Linea {number} non nota")
        await self._async_authorize("exclude", code, user_id)
        try:
            await self.client.async_set_line_exclusion(number, excluded)
        except DefenderError as err:
            raise HomeAssistantError(
                f"Esclusione linea fallita: {err}") from err
        await self._async_refresh_after_exclusion(number, excluded)
        self._maybe_fetch_panel_events(force=True)

    def _command_reflected(self, armed: bool, partition: int | None) -> bool:
        """Lo stato letto dalla centrale rispecchia gia il comando?"""
        data = self.data
        if data is None or not data.partitions:
            return False
        if partition is not None:
            part = next((p for p in data.partitions
                         if p.number == partition), None)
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
        e immediato, forzando la priorita sullo stato centrale e
        riprovando a breve finche la centrale non rispecchia il comando
        (il MOD-LAN puo impiegare un istante ad applicarlo). Se dopo i
        tentativi lo stato non e ancora allineato, resta il poll
        periodico a chiudere il cerchio: il comando e gia stato
        accettato dalla centrale, non va segnalato come fallito.
        """
        for delay in (0.0, 0.6, 1.2, 2.0):
            if delay:
                await asyncio.sleep(delay)
            self.client.prefer_panel_state()
            await self.async_refresh()
            if self.last_update_success and self._command_reflected(
                    armed, partition):
                return
        _LOGGER.debug(
            "Stato allarme non ancora allineato al comando (armed=%s, "
            "partition=%s) dopo i refresh immediati; attendo il poll",
            armed, partition)

    async def _async_refresh_after_exclusion(self, number: int,
                                             excluded: bool) -> None:
        """Refresh immediato dopo esclusione/inclusione linea."""
        for delay in (0.0, 0.6, 1.2, 2.0):
            if delay:
                await asyncio.sleep(delay)
            self.client.prefer_line_state()
            await self.async_refresh()
            if not self.last_update_success or self.data is None:
                continue
            line = next((item for item in self.data.lines
                         if item.number == number), None)
            if line is not None and bool(line.excluded) is excluded:
                return
        _LOGGER.debug(
            "Esclusione linea %s non ancora riflessa nello stato letto; "
            "attendo il poll", number)
