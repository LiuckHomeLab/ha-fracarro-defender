"""Linee, guasti e uscite (uscite in sola lettura; esclusione linee via servizi con codice)."""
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
    known_lines: set[int] = set()
    known_outputs: set[int] = set()
    def _add_dynamic() -> None:
        # Linee e uscite possono comparire in un poll successivo al primo.
        new = [LineSensor(coordinator, line.number, line.name)
               for line in coordinator.data.lines if line.number not in known_lines]
        known_lines.update(line.number for line in coordinator.data.lines)
        new += [OutputSensor(coordinator, output.number, output.name)
                for output in coordinator.data.outputs
                if output.number is not None and output.number not in known_outputs]
        known_outputs.update(output.number for output in coordinator.data.outputs
                             if output.number is not None)
        if new:
            async_add_entities(new)
    _add_dynamic()
    async_add_entities([FaultSensor(coordinator, key, name, cls) for key, (name, cls) in FAULTS.items()])
    entry.async_on_unload(coordinator.async_add_listener(_add_dynamic))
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
        return {"numero": line.number, "aperta": line.open, "esclusa": line.excluded, "inserita": line.armed, "bypassata": line.bypassed, "allarme": line.alarm}
class FaultSensor(DefenderEntity, BinarySensorEntity):
    def __init__(self, coordinator, key, name, device_class):
        super().__init__(coordinator, key, name)
        self._key = key
        self._attr_device_class = device_class
    @property
    def is_on(self):
        return bool(self.coordinator.data.faults.get(self._key))
class OutputSensor(DefenderEntity, BinarySensorEntity):
    """Uscita centrale in sola lettura: nessun comando di attivazione.

    Serve a identificare le uscite (nome/tipo/manuale se il MOD-LAN li
    espone) senza mai inviare comandi di prova alla centrale.
    """
    _attr_icon = "mdi:electric-switch"
    def __init__(self, coordinator, number, name):
        super().__init__(coordinator, f"uscita_{number}", name or f"Uscita {number}")
        self._number = number
    def _output(self):
        return next((o for o in self.coordinator.data.outputs if o.number == self._number), None)
    @property
    def is_on(self):
        output = self._output()
        # Stato non decodificato/assente: unknown, mai un falso spento.
        return output.active if output else None
    @property
    def extra_state_attributes(self):
        output = self._output()
        if not output:
            return {"numero": self._number, "sola_lettura": True}
        return {"numero": output.number, "nome": output.name or None,
                "tipo": output.type or None, "manuale": output.manual,
                "stato": output.status or None, "sola_lettura": True}
