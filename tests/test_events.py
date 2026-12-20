"""Test offline 0.4.0: memoria eventi, persistenza, permessi, client.

Nessuna chiamata alla centrale: il client e provato con una sessione
finta che cattura i parametri (come l'app iDefender li costruisce).
"""
import asyncio
import pathlib
import sys
import types
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))
try:
    import aiohttp  # noqa: F401 - vero se disponibile (client offline)
except ImportError:
    stub = types.ModuleType("aiohttp")
    stub.ClientTimeout = lambda total=None: total
    stub.ClientError = Exception
    sys.modules["aiohttp"] = stub
pkg = types.ModuleType("fracarro_defender")
pkg.__path__ = [str(ROOT / "custom_components/fracarro_defender")]
sys.modules["fracarro_defender"] = pkg

from fracarro_defender.api import DefenderClient  # noqa: E402
from fracarro_defender.const import events_settings, is_authorized  # noqa: E402
from fracarro_defender.events import (  # noqa: E402
    parse_memory_events, prune_events, sanitize_events)

# Fixture s_mem_ev dal formato app: MEMORY_EVENT/NUMBER/DATE/TIME/TYPE
# (CODE/SUBCODE/DATA/MODULE/USER/SOURCE), 1 = piu recente.
XML = """<root>
<MEMORY_EVENT><NUMBER>2</NUMBER><DATE>2026-12-18</DATE><TIME>09:17:05</TIME>
<TYPE><CODE>EVC_INSERITA</CODE><SUBCODE>0</SUBCODE><DATA>01 10 00 00</DATA>
<USER><TYPE>2</TYPE><PARTITION><NAME>Casa</NAME></PARTITION></USER>
<SOURCE>KEYPAD</SOURCE></TYPE></MEMORY_EVENT>
<MEMORY_EVENT><NUMBER>1</NUMBER><DATE>2026-12-18</DATE><TIME>09:20:00</TIME>
<TYPE><CODE>EVL_ALLARME_INIZIO</CODE><SUBCODE>0</SUBCODE><DATA>00 00</DATA>
<LINE><NAME>Porta ingresso</NAME></LINE></TYPE></MEMORY_EVENT>
<MEMORY_EVENT><NUMBER>3</NUMBER><DATE>18/12/2026</DATE><TIME>08:00</TIME>
<TYPE><CODE>EVL_ESCLUSE</CODE><SUBCODE>0</SUBCODE><DATA>00 00</DATA>
<USER><LINE><NAME>Garage</NAME></LINE></USER></TYPE></MEMORY_EVENT>
<MEMORY_EVENT><NUMBER>4</NUMBER><DATE>2026-12-17</DATE><TIME>22:00:00</TIME>
<TYPE><CODE>EVX_IGNOTO</CODE><SUBCODE>7</SUBCODE><DATA></DATA></TYPE>
</MEMORY_EVENT>
</root>"""
events = parse_memory_events(XML)
assert [e["number"] for e in events] == [1, 2, 3, 4], events
assert events[0]["label"] == "Allarme linea" and events[0]["is_alarm"]
assert events[0]["detail"] == "Porta ingresso"
assert events[0]["timestamp"] == "2026-12-18T09:20:00"
assert events[0]["source"] == "panel" and events[0]["code"] == "EVL_ALLARME_INIZIO"
# DATA secondo byte nibble alto = inserimento totale (logica app).
assert events[1]["label"] == "Inserimento totale", events[1]
assert events[1]["detail"] == "Casa - da tastiera", events[1]
assert events[2]["label"] == "Linea esclusa" and events[2]["detail"] == "Garage"
assert events[2]["timestamp"] == "2026-12-18T08:00:00"
# Codice ignoto: etichetta generica, codice conservato, mai inventato.
assert events[3]["label"] == "Evento sconosciuto" and events[3]["subcode"] == "7"
assert parse_memory_events("<root></root>") == []
try:
    parse_memory_events("non xml")
    raise AssertionError("XML malformato deve sollevare")
except Exception:
    pass

# Persistenza osservati: sanitize scarta malformati e campi extra.
raw = [
    {"timestamp": "2026-12-18T09:00:00+01:00", "type": "partition_armed",
     "label": "Partizione inserita", "detail": "Casa", "number": 1,
     "code": "NON-DEVE-RESTARE", "password": "x"},
    {"label": "senza timestamp"},
    "spazzatura",
    {"timestamp": "2026-12-18T10:00:00+01:00", "label": "Allarme scattato"},
]
clean = sanitize_events(raw)
assert len(clean) == 2 and "password" not in clean[0], clean
assert "code" not in clean[0]  # nessun codice persistito, mai
assert sanitize_events(None) == [] and sanitize_events({}) == []

now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
old = {"timestamp": (now - timedelta(days=100)).isoformat(), "label": "vecchio"}
recent = {"timestamp": (now - timedelta(days=1)).isoformat(), "label": "nuovo"}
assert prune_events([old, recent], 100, 90, now) == [recent]
assert prune_events([old, recent], 100, 0, now) == [old, recent]  # 0=illimitata
many = [{"timestamp": now.isoformat(), "label": str(i)} for i in range(20)]
assert [e["label"] for e in prune_events(many, 5, 0, now)] == \
    ["15", "16", "17", "18", "19"]
assert events_settings({}) == (100, 90)
assert events_settings({"events_max": 5, "events_retention_days": -1}) == (10, 0)
assert events_settings({"events_max": 9999, "events_retention_days": 99999}) == (500, 3650)
assert events_settings({"events_max": "x"}) == (100, 90)

# Permessi esclusione: lista dedicata, fallback disarm pre-0.4.0, admin.
assert is_authorized({}, "admin", True, "exclude")
assert not is_authorized({}, "user", False, "exclude")
legacy = {"arm_users": ["a"], "disarm_users": ["d"]}
assert is_authorized(legacy, "d", False, "exclude")
assert not is_authorized(legacy, "a", False, "exclude")
assert not is_authorized(legacy, "admin", True, "exclude")
opts = {"arm_users": ["a"], "disarm_users": ["d"], "exclude_users": ["e"]}
assert is_authorized(opts, "e", False, "exclude")
assert not is_authorized(opts, "d", False, "exclude")
assert not is_authorized({"exclude_users": []}, "admin", True, "exclude")
assert not is_authorized(opts, None, True, "exclude")

# Client offline: parametri esatti app per s_mem_ev e s_line_exclusion,
# nessuna API di attivazione/esclusione uscite.
captured = []


class FakeResponse:
    def __init__(self, text):
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def raise_for_status(self):
        pass

    async def text(self):
        return self._text


class FakeSession:
    def get(self, url, params=None, timeout=None):
        captured.append((url, dict(params or {})))
        if url.endswith("/s_mem_ev"):
            return FakeResponse(XML)
        return FakeResponse("<root><ST_CODE>0</ST_CODE></root>")


async def run_client():
    client = DefenderClient(FakeSession(), "192.0.2.1", 50080, "0000")
    client._session_id = "sessione-finta"
    panel_events = await client.async_get_memory_events()
    assert panel_events[0]["number"] == 1
    await client.async_set_line_exclusion(5, True)
    await client.async_set_line_exclusion(5, False)
    await client.async_command(True, partition=2)


asyncio.run(run_client())
urls = [url for url, _ in captured]
assert urls == ["http://192.0.2.1:50080/mlweb.php/s_mem_ev",
                "http://192.0.2.1:50080/mlweb.php/s_line_exclusion",
                "http://192.0.2.1:50080/mlweb.php/s_line_exclusion",
                "http://192.0.2.1:50080/mlweb.php/s_command_part"], urls
mem_params = captured[0][1]
assert mem_params["event_start"] == "1" and mem_params["event_num"] == "60"
assert {"code", "session_id", "auth_code", "mlweb_data"} <= set(mem_params)
assert captured[1][1]["set"] == "ON" and captured[1][1]["number"] == "5"
assert captured[2][1]["set"] == "OFF" and captured[2][1]["number"] == "5"
assert "part" in captured[3][1]  # parziale per partizione
# Il codice allarme in chiaro non viaggia mai nei parametri.
assert all("0000" not in str(params.values()) for _, params in captured)

# Nessuna attivazione uscite nel codice pubblicato.
source = "\n".join(
    path.read_text() for path in
    (ROOT / "custom_components/fracarro_defender").glob("*.py"))
for forbidden in ("s_out_activate", "s_out_exclusion", "async_set_output"):
    assert forbidden not in source, forbidden
services = (ROOT / "custom_components/fracarro_defender/services.yaml").read_text()
for name in ("arm_partition", "disarm_partition", "exclude_line", "include_line"):
    assert name in services
assert "output" not in services and "siren" not in services

print("events/persistence/permissions/client ok")


# Nomi evento non decodificati ("????"): mappa su nome noto per numero,
# ripiego numerato, omissione senza numero. Mai "????", mai inventati.
XML_Q = """<root>
<MEMORY_EVENT><NUMBER>1</NUMBER><DATE>2026-12-20</DATE><TIME>08:13:00</TIME>
<TYPE><CODE>EVC_DISINSERITA</CODE><SUBCODE>0</SUBCODE><DATA>01 10 00 00</DATA>
<USER><TYPE>2</TYPE><PARTITION><NUMBER>1</NUMBER><NAME>????????</NAME></PARTITION></USER>
<SOURCE>KEYPAD</SOURCE></TYPE></MEMORY_EVENT>
<MEMORY_EVENT><NUMBER>2</NUMBER><DATE>2026-12-20</DATE><TIME>07:41:00</TIME>
<TYPE><CODE>EVL_ALLARME_INIZIO</CODE><SUBCODE>0</SUBCODE><DATA>00 00</DATA>
<LINE><NUMBER>4</NUMBER><NAME>????????</NAME></LINE></TYPE></MEMORY_EVENT>
<MEMORY_EVENT><NUMBER>3</NUMBER><DATE>2026-12-20</DATE><TIME>07:40:00</TIME>
<TYPE><CODE>EVL_ESCLUSE</CODE><SUBCODE>0</SUBCODE><DATA>00 00</DATA>
<USER><LINE><NUMBER>5</NUMBER><NAME>????????</NAME></LINE></USER>
</TYPE></MEMORY_EVENT>
<MEMORY_EVENT><NUMBER>4</NUMBER><DATE>2026-12-20</DATE><TIME>07:12:00</TIME>
<TYPE><CODE>EVC_INSERITA</CODE><SUBCODE>0</SUBCODE><DATA>01 10 00 00</DATA>
<USER><PARTITION><NAME>????????</NAME></PARTITION></USER>
<SOURCE>KEYPAD</SOURCE></TYPE></MEMORY_EVENT>
<MEMORY_EVENT><NUMBER>5</NUMBER><DATE>2026-12-20</DATE><TIME>06:55:00</TIME>
<TYPE><CODE>EVM_MEMORIA_EVENTI_MPE</CODE><SUBCODE>0</SUBCODE><DATA>01 02</DATA>
<MODULE><NUMBER>7</NUMBER><NAME>????????</NAME></MODULE>
</TYPE></MEMORY_EVENT>
</root>"""
known = {"partition": {1: "Casa"}, "line": {4: "Ingresso"}}
qevents = parse_memory_events(XML_Q, known)
assert all("?" not in e["label"] and "?" not in e["detail"]
           for e in qevents), qevents
# Numero noto + nome noto -> nome reale.
assert qevents[0]["label"] == "Disinserimento totale"
assert qevents[0]["detail"] == "Casa - da tastiera", qevents[0]
assert qevents[1]["detail"] == "Ingresso", qevents[1]
# Numero noto senza nome noto -> ripiego numerato.
assert qevents[2]["detail"] == "Linea 5", qevents[2]
# Senza numero -> dettaglio omesso, resta la sorgente.
assert qevents[3]["detail"] == "da tastiera", qevents[3]
# Nome modulo illeggibile -> etichetta generica, nessun dettaglio "????".
assert qevents[4]["label"] == "Evento modulo esterno", qevents[4]
assert qevents[4]["detail"] == "", qevents[4]
# Senza known_names: ripieghi numerati ovunque ci sia il numero.
qevents = parse_memory_events(XML_Q)
assert qevents[0]["detail"] == "Partizione 1 - da tastiera", qevents[0]
assert qevents[1]["detail"] == "Linea 4", qevents[1]
# Store gia persistito con "????": ripulito in lettura.
clean = sanitize_events([
    {"timestamp": "2026-12-20T08:13:00+01:00", "type": "partition_disarmed",
     "label": "Partizione disinserita", "detail": "????????", "number": 1},
    {"timestamp": "2026-12-20T07:41:00+01:00", "type": "line_alarm_on",
     "label": "????????", "detail": "Linee in allarme: ????????.",
     "number": 4}])
assert clean[0]["detail"] == "Partizione 1", clean
assert clean[1]["label"] == "Evento sconosciuto", clean
assert "?" not in clean[1]["detail"], clean
print("event clean-names ok")
