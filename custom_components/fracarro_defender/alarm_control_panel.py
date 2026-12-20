"""Pannello allarme: stato + inserimento/disinserimento con codice e permessi utenti."""
from __future__ import annotations
from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity, AlarmControlPanelEntityFeature, AlarmControlPanelState, CodeFormat)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .alerts import FAULT_TYPES
from .const import DOMAIN, VERSION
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
    # Liste di dettaglio per la card: fuori dal recorder (cambiano spesso).
    _unrecorded_attributes = frozenset({"partitions", "lines", "outputs"})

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
        if self._number is None and data.entry_time:
            return AlarmControlPanelState.PENDING
        if self._number is None and data.exit_time and not data.armed:
            return AlarmControlPanelState.ARMING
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
        """Dettaglio per card/automazioni: partizioni, linee, guasti, uscite.

        Solo dati di stato: mai codice allarme o credenziali. Le uscite
        sono in sola lettura (active True/False/None=ignoto, manual
        True/False/None=non esposto dal MOD-LAN).
        """
        data = self.coordinator.data
        attrs = dict(self.coordinator.permissions)
        if self._number is not None:
            part = next((p for p in data.partitions if p.number == self._number), None)
            attrs["partition"] = ({"number": part.number, "name": part.name,
                                   "armed": part.armed, "alarm": part.alarm}
                                  if part else None)
            # Parziale esplicito: questa entita comanda solo la sua
            # partizione (arm_away/disarm con codice, permessi server).
            attrs["partial"] = True
            attrs["arm_service"] = "fracarro_defender.arm_partition"
            attrs["disarm_service"] = "fracarro_defender.disarm_partition"
            return attrs
        attrs["integration_version"] = VERSION
        attrs["panel_known"] = data.panel_known
        # Parziale/totale in chiaro per card e automazioni: lo stato
        # armed_home del pannello totale significa "alcune partizioni
        # inserite", il dettaglio e in partitions/partitions_armed.
        armed_count = sum(1 for p in data.partitions if p.armed)
        attrs["partially_armed"] = bool(data.partially_armed)
        attrs["partitions_armed"] = armed_count
        attrs["partitions_total"] = len(data.partitions)
        if not data.panel_known:
            attrs["arm_mode"] = "unknown"
        elif data.alarm:
            attrs["arm_mode"] = "triggered"
        elif data.partitions and armed_count == len(data.partitions):
            attrs["arm_mode"] = "total"
        elif armed_count:
            attrs["arm_mode"] = "partial"
        else:
            attrs["arm_mode"] = "disarmed"
        attrs["line_exclusion_services"] = {
            "exclude": "fracarro_defender.exclude_line",
            "include": "fracarro_defender.include_line",
        }
        attrs["entry_time"] = data.entry_time
        attrs["exit_time"] = data.exit_time
        attrs["partitions"] = [
            {"number": p.number, "name": p.name, "armed": p.armed, "alarm": p.alarm}
            for p in data.partitions]
        attrs["lines"] = [
            {"number": line.number, "name": line.name, "open": line.open,
             "excluded": line.excluded, "armed": line.armed,
             "bypassed": line.bypassed, "alarm": line.alarm}
            for line in data.lines]
        attrs["lines_total"] = len(data.lines)
        attrs["lines_open"] = sum(1 for line in data.lines if line.open)
        attrs["lines_excluded"] = sum(1 for line in data.lines if line.excluded)
        attrs["faults"] = {key: bool(data.faults.get(key)) for key in FAULT_TYPES}
        attrs["outputs"] = [
            {"number": o.number, "name": o.name or None, "type": o.type or None,
             "manual": o.manual, "active": o.active, "status": o.status or None,
             "read_only": True}
            for o in data.outputs]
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
