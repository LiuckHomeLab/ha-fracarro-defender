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

Gli eventi sono quelli osservati da Home Assistant mentre gira: la
memoria eventi della centrale (s_mem_ev nell'app iDefender) non è
usata perché il formato della risposta non è verificato sul campo.
"""
from __future__ import annotations

FAULT_TYPES = ("tamper", "low_battery", "no_mains", "fault", "overload")

_FAULT_LABELS = {
    "tamper": "Tamper",
    "low_battery": "Batteria scarica",
    "no_mains": "Mancanza rete",
    "fault": "Guasto",
    "overload": "Sovraccarico",
}

# tipo evento -> (toggle opzioni, titolo notifica, messaggio)
_NOTIFICATIONS = {
    "alarm_triggered": ("triggered", "🚨 Allarme scattato", "L'allarme è scattato."),
    "tamper_on": ("tamper", "⚠️ Tamper allarme", "Segnalato tamper sulla centrale."),
    "low_battery_on": ("low_battery", "🔋 Batteria allarme scarica",
                       "La batteria della centrale è scarica."),
    "no_mains_on": ("no_mains", "⚠️ Mancanza rete allarme",
                    "Manca l'alimentazione di rete alla centrale."),
    "fault_on": ("fault", "⚠️ Guasto allarme", "La centrale segnala un guasto."),
    "overload_on": ("overload", "⚠️ Sovraccarico allarme",
                    "La centrale segnala un sovraccarico."),
}


def build_notification(event):
    """(toggle, titolo, messaggio) per un evento critico, altrimenti None."""
    spec = _NOTIFICATIONS.get(event.get("type"))
    if spec is None:
        return None
    toggle, title, message = spec
    detail = (event.get("detail") or "").strip()
    if detail:
        message = f"{message} {detail}"
    return toggle, title, message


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
        alarm_lines = [line.name for line in state.lines if line.alarm]
        if alarm_lines:
            return "Linee in allarme: " + ", ".join(alarm_lines) + "."
        armed = [part.name for part in state.partitions if part.armed]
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
        events.append({
            "timestamp": timestamp,
            "type": on_type if value else off_type,
            "label": on_label if value else off_label,
            "detail": name,
            "number": number,
        })
