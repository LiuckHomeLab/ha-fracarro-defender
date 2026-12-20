"""Transizioni reali, eventi recenti e notifiche critiche.

Logica pura (nessuna dipendenza da Home Assistant) così è testabile
fuori da HA. Regole:

- La prima osservazione nota di ogni segnale è solo la baseline:
  allo startup un guasto già presente o un allarme già scattato non
  generano eventi né notifiche (niente falsi al riavvio).
- Eventi e notifiche solo su transizioni tra stati noti: una sezione
  assente dalla risposta del MOD-LAN (poll parziale) non viene
  valutata, e lo stato centrale ignoto non diventa mai "disarmato".
- Le notifiche critiche partono solo su off -> on (scattato, tamper,
  batteria scarica, mancanza rete, guasto, sovraccarico).

Questi sono gli eventi osservati da Home Assistant (persistiti nello
Store locale dal coordinator); la memoria eventi della centrale
(s_mem_ev) e letta a parte, vedi events.py.
"""
from __future__ import annotations

import re

from .const import clean_display_name

FAULT_TYPES = ("tamper", "low_battery", "no_mains", "fault", "overload")

_FAULT_LABELS = {
    "tamper": "Tamper",
    "low_battery": "Batteria scarica",
    "no_mains": "Mancanza rete",
    "fault": "Guasto",
    "overload": "Sovraccarico",
}

# tipo evento -> (toggle opzioni, titolo, messaggio, tag notifica).
# Titoli/messaggi identici alla vecchia automazione di parita
# ("Allarme - Notifiche scattato e guasti"): {ora} = HH:MM
# dell'evento; per lo scattato segue il dettaglio linee/partizioni.
_NOTIFICATIONS = {
    "alarm_triggered": (
        "triggered", "🚨 Allarme scattato",
        "Allarme Fracarro scattato{ora}.", "fracarro-allarme-scattato"),
    "tamper_on": (
        "tamper", "⚠️ Allarme: manomissione",
        "Tamper centrale Fracarro rilevato{ora}.", "fracarro-tamper"),
    "low_battery_on": (
        "low_battery", "🔋 Allarme: batteria scarica",
        "Batteria centrale Fracarro scarica{ora}.", "fracarro-batteria"),
    "no_mains_on": (
        "no_mains", "⚠️ Allarme: mancanza rete",
        "Mancanza rete elettrica centrale Fracarro{ora}.", "fracarro-rete"),
    "fault_on": (
        "fault", "⚠️ Allarme: guasto",
        "Guasto centrale Fracarro rilevato{ora}.", "fracarro-guasto"),
    "overload_on": (
        "overload", "⚠️ Allarme: sovraccarico",
        "Sovraccarico centrale Fracarro rilevato{ora}.",
        "fracarro-sovraccarico"),
}


def _event_time(event):
    """HH:MM dal timestamp ISO dell'evento, o "" se non interpretabile."""
    match = re.search(r"T(\d{2}):(\d{2})", str(event.get("timestamp") or ""))
    if not match:
        match = re.search(r"\b(\d{1,2}):(\d{2})\b",
                          str(event.get("time") or ""))
    if not match:
        return ""
    return f" alle {int(match.group(1)):02d}:{match.group(2)}"


def build_notification(event):
    """(toggle, titolo, messaggio) per un evento critico, altrimenti None."""
    spec = _NOTIFICATIONS.get(event.get("type"))
    if spec is None:
        return None
    toggle, title, template, _tag = spec
    message = template.format(ora=_event_time(event))
    detail = clean_display_name(event.get("detail"))
    if detail:
        message = f"{message} {detail}"
    return toggle, title, message


def build_notification_payload(event, open_uri):
    """(toggle, payload servizio notify) critico completo, o None.

    Parita vecchia automazione: canale dedicato "Allarme",
    importance/priority high, ttl 0, tag per tipo, pulsante
    "🔓 APRI ALLARME" (azione URI) e clickAction sulla stessa URI
    (dashboard con modale codice, ?jarvis-alarm=<entity_id>).
    """
    notification = build_notification(event)
    if notification is None:
        return None
    toggle, title, message = notification
    tag = _NOTIFICATIONS[event["type"]][3]
    payload = {
        "title": title,
        "message": message,
        "data": {
            "channel": "Allarme",
            "importance": "high",
            "priority": "high",
            "ttl": 0,
            "tag": tag,
            "clickAction": open_uri,
            "actions": [{
                "action": "URI",
                "title": "🔓 APRI ALLARME",
                "uri": open_uri,
            }],
        },
    }
    return toggle, payload


class TransitionTracker:
    """Confronta poll successivi e produce eventi solo su transizioni reali."""

    def __init__(self) -> None:
        self._signals: dict[str, bool] = {}
        self._partitions: dict[int, bool] = {}
        self._line_alarms: dict[int, bool] = {}

    def process(self, state, timestamp: str) -> list[dict]:
        """Eventi nuovi rispetto al poll precedente (baseline silenziosa)."""
        events: list[dict] = []
        if state.panel_section_seen:
            self._signal(events, timestamp, "triggered", bool(state.alarm),
                         "alarm_triggered", "Allarme scattato",
                         self._trigger_detail(state),
                         "alarm_cleared", "Allarme rientrato", "")
            for key in FAULT_TYPES:
                label = _FAULT_LABELS[key]
                self._signal(events, timestamp, key, bool(state.faults.get(key)),
                             f"{key}_on", label, "",
                             f"{key}_off", f"{label} rientrato", "")
            if state.panel_known:
                for part in state.partitions:
                    self._tracked(events, timestamp, self._partitions,
                                  part.number, bool(part.armed),
                                  "partition_armed", "Partizione inserita",
                                  "partition_disarmed", "Partizione disinserita",
                                  part.name)
        if state.line_section_seen:
            for line in state.lines:
                self._tracked(events, timestamp, self._line_alarms,
                              line.number, bool(line.alarm),
                              "line_alarm_on", "Linea in allarme",
                              "line_alarm_off", "Linea rientrata dall'allarme",
                              line.name)
        return events

    @staticmethod
    def _trigger_detail(state) -> str:
        alarm_lines = [clean_display_name(line.name, f"Linea {line.number}")
                       for line in state.lines if line.alarm]
        if alarm_lines:
            return "Linee in allarme: " + ", ".join(alarm_lines) + "."
        armed = [clean_display_name(part.name, f"Partizione {part.number}")
                 for part in state.partitions if part.armed]
        if armed:
            return "Partizioni inserite: " + ", ".join(armed) + "."
        return ""

    def _signal(self, events, timestamp, key, value,
                on_type, on_label, on_detail, off_type, off_label, off_detail):
        previous = self._signals.get(key)
        self._signals[key] = value
        if previous is None or previous == value:
            return  # baseline o nessuna transizione
        if value:
            events.append({"timestamp": timestamp, "type": on_type,
                           "label": on_label, "detail": on_detail})
        else:
            events.append({"timestamp": timestamp, "type": off_type,
                           "label": off_label, "detail": off_detail})

    @staticmethod
    def _tracked(events, timestamp, store, number, value,
                 on_type, on_label, off_type, off_label, name):
        previous = store.get(number)
        store[number] = value
        if previous is None or previous == value:
            return  # prima osservazione: baseline silenziosa
        kind = "Partizione" if on_type.startswith("partition") else "Linea"
        events.append({
            "timestamp": timestamp,
            "type": on_type if value else off_type,
            "label": on_label if value else off_label,
            "detail": clean_display_name(name, f"{kind} {number}"),
            "number": number,
        })
