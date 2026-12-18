"""Diagnostica versioni/stato grezzo."""
from __future__ import annotations
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .const import DOMAIN
from .entity import DefenderEntity
async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DiagSensor(coordinator, "versione_centrale", "Versione centrale", "panel_version"), DiagSensor(coordinator, "versione_mod_lan", "Versione MOD-LAN", "modlan_version"), DiagSensor(coordinator, "stato_grezzo", "Stato grezzo", "raw_status")])
class DiagSensor(DefenderEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    def __init__(self, coordinator, key, name, attr):
        super().__init__(coordinator, key, name)
        self._attr_name = name
        self._field = attr
    @property
    def native_value(self):
        return getattr(self.coordinator.data, self._field) or None
