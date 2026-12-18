"""Linee e guasti."""
from __future__ import annotations
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .const import DOMAIN
from .entity import DefenderEntity
FAULTS = {"no_mains": ("Mancanza rete", BinarySensorDeviceClass.PROBLEM), "low_battery": ("Batteria scarica", BinarySensorDeviceClass.BATTERY), "tamper": ("Tamper", BinarySensorDeviceClass.TAMPER), "fault": ("Guasto", BinarySensorDeviceClass.PROBLEM), "overload": ("Sovraccarico", BinarySensorDeviceClass.PROBLEM)}
async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[int] = set()
    def _add_lines() -> None:
        new = [LineSensor(coordinator, line.number, line.name)
               for line in coordinator.data.lines if line.number not in known]
        known.update(line.number for line in coordinator.data.lines)
        if new:
            async_add_entities(new)
    _add_lines()
    async_add_entities([FaultSensor(coordinator, key, name, cls) for key, (name, cls) in FAULTS.items()])
    # Le linee possono comparire in un poll successivo al primo.
    entry.async_on_unload(coordinator.async_add_listener(_add_lines))
class LineSensor(DefenderEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.OPENING
    def __init__(self, coordinator, number, name):
        super().__init__(coordinator, f"linea_{number}", name)
        self._number = number
    def _line(self):
        return next((l for l in self.coordinator.data.lines if l.number == self._number), None)
    @property
    def is_on(self):
        line = self._line()
        return bool(line and (line.open or line.alarm))
    @property
    def extra_state_attributes(self):
        line = self._line()
        if not line:
            return {}
        return {"aperta": line.open, "esclusa": line.excluded, "inserita": line.armed, "bypassata": line.bypassed, "allarme": line.alarm}
class FaultSensor(DefenderEntity, BinarySensorEntity):
    def __init__(self, coordinator, key, name, device_class):
        super().__init__(coordinator, key, name)
        self._key = key
        self._attr_device_class = device_class
    @property
    def is_on(self):
        return bool(self.coordinator.data.faults.get(self._key))
