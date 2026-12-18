"""Pannello allarme sola lettura: nessun arm/disarm in v0.1.1."""
from __future__ import annotations
from homeassistant.components.alarm_control_panel import AlarmControlPanelEntity, AlarmControlPanelEntityFeature, AlarmControlPanelState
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
    _attr_supported_features = AlarmControlPanelEntityFeature(0)
    _attr_code_arm_required = False
    def __init__(self, coordinator, number, name):
        key = "allarme" if number is None else f"partizione_{number}"
        super().__init__(coordinator, key, name)
        self._number = number
    @property
    def alarm_state(self):
        data = self.coordinator.data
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
