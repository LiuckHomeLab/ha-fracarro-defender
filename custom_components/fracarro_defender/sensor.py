"""Diagnostica versioni ed eventi (memoria centrale + osservati)."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .entity import DefenderEntity


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        DiagSensor(coordinator, "versione_centrale", "Versione centrale",
                   "panel_version"),
        DiagSensor(coordinator, "versione_mod_lan", "Versione MOD-LAN",
                   "modlan_version"),
        LastEventSensor(coordinator),
    ])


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
    """Ultimo evento; attributo `events` piu recente prima.

    Sorgente primaria: memoria eventi della centrale (s_mem_ev, sola
    lettura), che sopravvive ai riavvii di HA perche sta in centrale.
    Se la lettura non riesce (firmware/formato), `events` ricade sugli
    eventi osservati da HA e persistiti nello Store locale; la
    sorgente e sempre dichiarata in `source` ("panel"/"observed") e
    entrambe le liste restano in `panel_events`/`observed_events`.
    Nessun codice allarme/credenziale negli attributi.
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:history"
    _unrecorded_attributes = frozenset(
        {"events", "panel_events", "observed_events", "last_event"})

    def __init__(self, coordinator):
        super().__init__(coordinator, "ultimo_evento", "Ultimo evento")

    def _primary_events(self):
        if self.coordinator.panel_events:
            return list(self.coordinator.panel_events), "panel"
        return list(reversed(self.coordinator.events)), "observed"

    @property
    def native_value(self):
        events, _source = self._primary_events()
        for event in events:
            timestamp = event.get("timestamp")
            if timestamp:
                parsed = dt_util.parse_datetime(str(timestamp))
                if parsed is not None:
                    return parsed
        return None

    @property
    def extra_state_attributes(self):
        events, source = self._primary_events()
        observed = list(reversed(self.coordinator.events))
        return {
            "events": events,
            "count": len(events),
            "last_event": events[0] if events else None,
            "source": source,
            "panel_events": list(self.coordinator.panel_events),
            "panel_count": len(self.coordinator.panel_events),
            "panel_events_error": self.coordinator.panel_events_error,
            "panel_events_fetched_at":
                self.coordinator.panel_events_fetched_at,
            "observed_events": observed,
            "observed_count": len(observed),
            "events_max": self.coordinator.events_max,
            "events_retention_days":
                self.coordinator.events_retention_days,
        }
