"""Test logica transizioni/notifiche, uscite parser, allineamento versioni."""
import json
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))
sys.modules.setdefault("aiohttp", types.ModuleType("aiohttp"))
pkg = types.ModuleType("fracarro_defender")
pkg.__path__ = [str(ROOT / "custom_components/fracarro_defender")]
sys.modules["fracarro_defender"] = pkg

from fracarro_defender.alerts import (TransitionTracker, build_notification,
                                      build_notification_payload)
from fracarro_defender.api import crypt, parse_state
from fracarro_defender.const import (VERSION, clean_display_name,
                                    normalize_notify_service, notify_open_uri)

# Versione interna allineata al manifest.
manifest = json.loads(
    (ROOT / "custom_components/fracarro_defender/manifest.json").read_text())
assert manifest["version"] == VERSION, (manifest["version"], VERSION)
assert list(manifest)[:2] == ["domain", "name"]
assert list(manifest)[2:] == sorted(list(manifest)[2:])

# Servizio notify: vuoto = spento, prefisso opzionale, invalido = spento.
assert normalize_notify_service("") is None
assert normalize_notify_service(None) is None
assert normalize_notify_service("  ") is None
assert normalize_notify_service("notify.famiglia") == "famiglia"
assert normalize_notify_service(" famiglia ") == "famiglia"
assert normalize_notify_service("mobile_app_telefono") == "mobile_app_telefono"
assert normalize_notify_service("notify.") is None
assert normalize_notify_service("notify.famiglia.extra") is None
assert normalize_notify_service("Famiglia!") is None


def state(**kw):
    base = dict(panel_section_seen=True, panel_known=True, line_section_seen=True,
                alarm=False, faults={}, partitions=[], lines=[])
    base.update(kw)
    return types.SimpleNamespace(**base)


def part(number, armed, name=None):
    return types.SimpleNamespace(number=number, armed=armed,
                                 name=name or f"Partizione {number}", alarm=False)


def line(number, alarm, name=None):
    return types.SimpleNamespace(number=number, alarm=alarm,
                                 name=name or f"Linea {number}")


T = "2026-12-19T06:00:00+01:00"

# Baseline allo startup: guasto e allarme già attivi = nessun evento/notifica.
tracker = TransitionTracker()
events = tracker.process(state(alarm=True, faults={"tamper": True, "no_mains": True},
                               partitions=[part(1, True)], lines=[line(2, True)]), T)
assert events == [], events
# Nessun cambiamento: nessun evento.
events = tracker.process(state(alarm=True, faults={"tamper": True, "no_mains": True},
                               partitions=[part(1, True)], lines=[line(2, True)]), T)
assert events == [], events
# Rientri: eventi senza notifica critica.
events = tracker.process(state(alarm=False, faults={}, partitions=[part(1, False)],
                               lines=[line(2, False)]), T)
types_seen = [e["type"] for e in events]
assert types_seen == ["alarm_cleared", "tamper_off", "no_mains_off",
                      "partition_disarmed", "line_alarm_off"], types_seen
assert all(build_notification(e) is None for e in events)
# Scattato + guasti off->on: eventi con notifica, icone in testa al titolo.
events = tracker.process(
    state(alarm=True, faults={"low_battery": True, "fault": True, "overload": True},
          partitions=[part(1, True)], lines=[line(2, True, "Porta ingresso")]), T)
by_type = {e["type"]: e for e in events}
assert set(by_type) == {"alarm_triggered", "low_battery_on", "fault_on",
                        "overload_on", "partition_armed", "line_alarm_on"}, by_type
toggle, title, message = build_notification(by_type["alarm_triggered"])
assert toggle == "triggered" and title.startswith("🚨"), title
assert message == ("Allarme Fracarro scattato alle 06:00. "
                   "Linee in allarme: Porta ingresso."), message
toggle, title, _ = build_notification(by_type["low_battery_on"])
assert toggle == "low_battery" and title.startswith("🔋"), title
for key in ("fault_on", "overload_on"):
    toggle, title, _ = build_notification(by_type[key])
    assert title.startswith("⚠️"), title
assert build_notification(by_type["partition_armed"]) is None
assert build_notification(by_type["line_alarm_on"]) is None

# Sezione centrale assente (poll parziale/stato ignoto): non valutata,
# e la prima osservazione nota successiva è baseline, non transizione.
tracker = TransitionTracker()
assert tracker.process(state(panel_section_seen=False, panel_known=False,
                             line_section_seen=False, alarm=True,
                             faults={"tamper": True}), T) == []
assert tracker.process(state(alarm=True, faults={"tamper": True}), T) == []
events = tracker.process(state(alarm=False, faults={}), T)
assert [e["type"] for e in events] == ["alarm_cleared", "tamper_off"], events
events = tracker.process(state(alarm=False, faults={"tamper": True}), T)
assert [e["type"] for e in events] == ["tamper_on"], events
toggle, title, _ = build_notification(events[0])
assert toggle == "tamper" and title.startswith("⚠️"), title

# Partizione/linea nuove in un poll successivo: baseline silenziosa.
tracker = TransitionTracker()
tracker.process(state(partitions=[part(1, False)], lines=[]), T)
events = tracker.process(state(partitions=[part(1, False), part(2, True)],
                               lines=[line(5, True)]), T)
assert events == [], events
events = tracker.process(state(partitions=[part(1, True), part(2, True)],
                               lines=[line(5, False)]), T)
assert [e["type"] for e in events] == ["partition_armed", "line_alarm_off"], events
assert events[0]["number"] == 1 and events[0]["timestamp"] == T

# Uscite XML: stato cifrato, nome/tipo/manuale solo se esposti.
auth = bytes(range(16))
time = "20261219060000"
iv = bytes(k ^ x for k, x in zip(auth, time.encode().ljust(16, b"\x00")))
enc = lambda text: crypt(text, iv)  # noqa: E731
xml = f"""<root>
<PANEL_STATUS><TIME>{time}</TIME><AREA>
<PANEL_STATUS>{enc('OFF')}</PANEL_STATUS></AREA></PANEL_STATUS>
<OUTPUT_STATUS><TIME>{time}</TIME>
<OUTPUT><NUMBER>1</NUMBER><NAME>Sirena esterna</NAME><TYPE>MANUAL</TYPE>
<STATUS>{enc('ACTIVATED')}</STATUS></OUTPUT>
<OUTPUT><NUMBER>2</NUMBER><STATUS>{enc('DEACTIVATED')}</STATUS></OUTPUT>
<OUTPUT><NUMBER>2</NUMBER><STATUS>{enc('ACTIVATED')}</STATUS></OUTPUT>
</OUTPUT_STATUS></root>"""
s = parse_state(xml, auth)
assert s.output_section_seen and len(s.outputs) == 2, s.outputs
assert s.outputs[0].number == 1 and s.outputs[0].name == "Sirena esterna"
assert s.outputs[0].active is True and s.outputs[0].manual is True
assert s.outputs[1].active is False and s.outputs[1].manual is None
assert s.outputs[1].name == "" and s.outputs[1].type == ""

# Uscite JSON cloud + stato ignoto = active None (mai falso spento).
js = ('{"PANEL_STATUS":"OFF","OUTPUT":['
      '{"NUMBER":3,"NAME":"Uscita 3","STATUS":"ACTIVATED","MANUAL":"1"},'
      '{"NUMBER":4,"STATUS":"???"}]}')
s = parse_state(js)
assert s.output_section_seen and len(s.outputs) == 2, s.outputs
assert s.outputs[0].active is True and s.outputs[0].manual is True
assert s.outputs[1].active is None and s.outputs[1].manual is None

print("alerts/outputs/version ok")


# Payload critico completo per i 6 tipi: parita vecchia automazione.
OPEN_URI = "/dashboard-casa?jarvis-alarm=alarm_control_panel.allarme_casa"
EXPECTED = {
    "alarm_triggered": ("triggered", "🚨 Allarme scattato",
                        "Allarme Fracarro scattato alle 21:38. "
                        "Linee in allarme: Ingresso.",
                        "fracarro-allarme-scattato"),
    "tamper_on": ("tamper", "⚠️ Allarme: manomissione",
                  "Tamper centrale Fracarro rilevato alle 21:38.",
                  "fracarro-tamper"),
    "low_battery_on": ("low_battery", "🔋 Allarme: batteria scarica",
                       "Batteria centrale Fracarro scarica alle 21:38.",
                       "fracarro-batteria"),
    "no_mains_on": ("no_mains", "⚠️ Allarme: mancanza rete",
                    "Mancanza rete elettrica centrale Fracarro alle 21:38.",
                    "fracarro-rete"),
    "fault_on": ("fault", "⚠️ Allarme: guasto",
                 "Guasto centrale Fracarro rilevato alle 21:38.",
                 "fracarro-guasto"),
    "overload_on": ("overload", "⚠️ Allarme: sovraccarico",
                    "Sovraccarico centrale Fracarro rilevato alle 21:38.",
                    "fracarro-sovraccarico"),
}
for event_type, (toggle, title, message, tag) in EXPECTED.items():
    event = {"type": event_type, "timestamp": "2026-12-20T21:38:12+01:00",
             "detail": "Linee in allarme: Ingresso."
             if event_type == "alarm_triggered" else ""}
    got_toggle, payload = build_notification_payload(event, OPEN_URI)
    assert got_toggle == toggle, payload
    assert payload["title"] == title and payload["message"] == message, payload
    assert payload["data"] == {
        "channel": "Allarme", "importance": "high", "priority": "high",
        "ttl": 0, "tag": tag, "clickAction": OPEN_URI,
        "actions": [{"action": "URI", "title": "🔓 APRI ALLARME",
                     "uri": OPEN_URI}]}, payload
assert build_notification_payload(
    {"type": "alarm_cleared", "timestamp": T}, OPEN_URI) is None
# Dettaglio con nomi non decodificati: mai "????" nel messaggio.
_, payload = build_notification_payload(
    {"type": "alarm_triggered", "timestamp": "2026-12-20T21:38:00+01:00",
     "detail": "Linee in allarme: ????????."}, OPEN_URI)
assert "?" not in payload["message"], payload

# URI apertura: percorso configurabile, entity derivata, default generico.
EID = "alarm_control_panel.fracarro_defender_allarme"
assert notify_open_uri("", EID) == f"/lovelace/0?jarvis-alarm={EID}"
assert notify_open_uri(None, EID) == f"/lovelace/0?jarvis-alarm={EID}"
assert notify_open_uri("/dashboard-casa", EID) == \
    f"/dashboard-casa?jarvis-alarm={EID}"
assert notify_open_uri("/dashboard-casa?tab=1", EID) == \
    f"/dashboard-casa?tab=1&jarvis-alarm={EID}"
assert notify_open_uri("/dashboard-casa?jarvis-alarm=x", EID) == \
    "/dashboard-casa?jarvis-alarm=x"
for bad in ("https://example.com/x", "//example.com", "dashboard-casa",
            "/dash board"):
    assert notify_open_uri(bad, EID) == f"/lovelace/0?jarvis-alarm={EID}", bad

# Nomi display: "????" mai, ripiego numerato, parte leggibile tenuta.
assert clean_display_name("????????", "Linea 4") == "Linea 4"
assert clean_display_name("????", "") == ""
assert clean_display_name("", "Partizione 1") == "Partizione 1"
assert clean_display_name(None, "Partizione 1") == "Partizione 1"
assert clean_display_name("Ingresso") == "Ingresso"
assert clean_display_name("Porta ????") == "Porta"
assert clean_display_name("�" * 6, "Linea 2") == "Linea 2"
# Scattato con linea dal nome illeggibile: ripiego numerato nel dettaglio.
tracker = TransitionTracker()
tracker.process(state(), T)
events = tracker.process(
    state(alarm=True, lines=[line(4, True, "????????")],
          partitions=[part(1, True, "????????")]), T)
triggered = next(e for e in events if e["type"] == "alarm_triggered")
assert triggered["detail"] == "Linee in allarme: Linea 4.", triggered
assert all("?" not in e["detail"] for e in events), events
print("critical payload/open-uri/clean-names ok")
