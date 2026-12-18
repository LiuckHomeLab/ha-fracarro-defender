"""Pannello allarme: stato + inserimento/disinserimento con codice e permessi utenti."""
from __future__ import annotations
from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity, AlarmControlPanelEntityFeature, AlarmControlPanelState, CodeFormat)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .const import DOMAIN
from .entity import DefenderEntity

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [DefenderPanel(coordinator, None, "Allarme")]
    for part in coordinator.data.partitions:
        entities.append(DefenderPanel(coordinator, part.number, part.name))
    async_add_entities(entities)

class DefenderPanel(DefenderEntity, AlarmControlPanelEntity):
    _attr_supported_features = AlarmControlPanelEntityFeature.ARM_AWAY
    _attr_code_format = CodeFormat.NUMBER
    _attr_code_arm_required = True

    def __init__(self, coordinator, number, name):
        key = "allarme" if number is None else f"partizione_{number}"
        super().__init__(coordinator, key, name)
        self._number = number

    @property
    def alarm_state(self):
        data = self.coordinator.data
        if not data.panel_known:
            # Stato centrale non ancora letto: unknown, mai un falso
            # "disarmato" che al poll completo sembra un'attivazione.
            return None
        if data.alarm:
            return AlarmControlPanelState.TRIGGERED
        if self._number is not None:
            part = next((p for p in data.partitions if p.number == self._number), None)
            return AlarmControlPanelState.ARMED_AWAY if part and part.armed else AlarmControlPanelState.DISARMED
        if data.armed:
            return AlarmControlPanelState.ARMED_AWAY
        if data.partially_armed:
            return AlarmControlPanelState.ARMED_HOME
        return AlarmControlPanelState.DISARMED

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        attrs = dict(self.coordinator.permissions)
        if self._number is None:
            attrs["partitions"] = [
                {"number": p.number, "name": p.name, "armed": p.armed} for p in data.partitions]
            attrs["lines_total"] = len(data.lines)
            attrs["lines_open"] = sum(1 for line in data.lines if line.open)
        return attrs

    def _user_id(self):
        # HA imposta il contesto della service call su _context
        # (async_set_context), non esiste un attributo pubblico context.
        context = getattr(self, "_context", None)
        return context.user_id if context else None

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self.coordinator.async_command(True, code, self._user_id(), self._number)

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        await self.coordinator.async_command(False, code, self._user_id(), self._number)
