"""Diagnostica versioni ed eventi recenti osservati."""
from __future__ import annotations
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util
from .const import DOMAIN
from .entity import DefenderEntity
async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DiagSensor(coordinator, "versione_centrale", "Versione centrale", "panel_version"), DiagSensor(coordinator, "versione_mod_lan", "Versione MOD-LAN", "modlan_version"), LastEventSensor(coordinator)])
class DiagSensor(DefenderEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    def __init__(self, coordinator, key, name, attr):
        super().__init__(coordinator, key, name)
        self._attr_name = name
        self._field = attr
    @property
    def native_value(self):
        return getattr(self.coordinator.data, self._field) or None
class LastEventSensor(DefenderEntity, SensorEntity):
    """Ultimo evento osservato da HA; attributo `events` con gli ultimi 50.

    Solo transizioni reali viste mentre HA gira (baseline allo startup
    silenziosa, niente memoria eventi centrale s_mem_ev: formato non
    verificato). Nessun codice/credenziale negli attributi.
    """
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:history"
    _unrecorded_attributes = frozenset({"events"})
    def __init__(self, coordinator):
        super().__init__(coordinator, "ultimo_evento", "Ultimo evento")
    @property
    def native_value(self):
        events = self.coordinator.events
        if not events:
            return None
        return dt_util.parse_datetime(events[-1]["timestamp"])
    @property
    def extra_state_attributes(self):
        events = list(reversed(self.coordinator.events))  # più recente prima
        return {"events": events, "count": len(events),
                "last_event": events[0] if events else None}
