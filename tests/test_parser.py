import asyncio, sys, pathlib, types
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]/"custom_components"))
sys.modules.setdefault("aiohttp", types.ModuleType("aiohttp"))
pkg=types.ModuleType("fracarro_defender")
pkg.__path__=[str(pathlib.Path(__file__).parents[1]/"custom_components/fracarro_defender")]
sys.modules["fracarro_defender"]=pkg
from fracarro_defender.api import DefenderClient, PanelState, Partition, crypt, merge_partial_state, parse_state
from fracarro_defender.const import is_authorized

# Formato XML locale reale (app iDefender): campi cifrati con
# IV = auth_key XOR TIME (zero-padded), PARTITION presente = inserita.
auth = bytes(range(16))
time = "20261218091700"  # 14 caratteri: regressione XOR non ciclico
iv = bytes(k ^ x for k, x in zip(auth, time.encode().ljust(16, b"\x00")))
enc = lambda text: crypt(text, iv)
xml = f"""<root>
<PANEL_STATUS><TIME>{time}</TIME><AREA>
<PANEL_STATUS>{enc('ON')}</PANEL_STATUS>
<STATUS>{enc('NO MAINS')}</STATUS>
<PARTITION><NUMBER>1</NUMBER></PARTITION>
<PARTITION><NUMBER>3</NUMBER></PARTITION>
</AREA></PANEL_STATUS>
<LINE_STATUS><TIME>{time}</TIME>
<LINE><NUMBER>2</NUMBER><NAME>Porta</NAME><LINE_STATUS>{enc('OPEN')}</LINE_STATUS></LINE>
</LINE_STATUS>
</root>"""
s = parse_state(xml, auth)
assert s.raw_status == "ON" and s.panel_on is True, s
assert [p.number for p in s.partitions] == [1, 3]
assert all(p.armed for p in s.partitions) and s.armed
assert s.lines[0].number == 2 and s.lines[0].name == "Porta" and s.lines[0].open
assert s.faults["no_mains"]

# OFF senza partizioni inserite.
xml_off = f"""<root><PANEL_STATUS><TIME>{time}</TIME><AREA>
<PANEL_STATUS>{enc('OFF')}</PANEL_STATUS></AREA></PANEL_STATUS></root>"""
s = parse_state(xml_off, auth)
assert s.panel_on is False and not s.armed and not s.partitions

# JSON cloud: presenza PARTITION = inserita.
js = '{"tag":"O_STATO_CENTRALE","PANEL_STATUS":"ON","STATUS":["ALARM CONDITION"],"PARTITION":[{"NUMBER":1}]}'
s = parse_state(js)
assert s.partitions[0].armed and s.alarm
print("ok")

# Regressione reale 0.1.0: PANEL_STATUS/LINE_STATUS riassuntivi prima della
# sezione vera e TIME/AREA annidati: stato grezzo restava cifrato e le
# partizioni risultavano disinserite con allarme ON in app.
xml_real = f"""<root>
<PANEL_STATUS>{enc('ON')}</PANEL_STATUS>
<LINE_STATUS>{enc('OPEN')}</LINE_STATUS>
<STATUS_ALL>
<PANEL_STATUS><AREA><TIME>{time}</TIME>
<PANEL_STATUS>{enc('ON')}</PANEL_STATUS>
<PARTITIONS><PARTITION><NUMBER>1</NUMBER></PARTITION>
<PARTITION><NUMBER>2</NUMBER></PARTITION></PARTITIONS>
</AREA></PANEL_STATUS>
<LINE_STATUS><LINES><TIME>{time}</TIME>
<LINE><NUMBER>5</NUMBER><NAME>Ingresso</NAME><LINE_STATUS>{enc('OPEN')}</LINE_STATUS><STATUS>{enc('ARMED')}</STATUS></LINE>
</LINES></LINE_STATUS>
</STATUS_ALL></root>"""
s = parse_state(xml_real, auth)
assert s.raw_status == "ON" and s.panel_on is True, s
assert [p.number for p in s.partitions] == [1, 2] and s.armed, s
assert s.lines[0].number == 5 and s.lines[0].open and s.lines[0].armed, s
print("regression ok")

# Permessi comandi: default amministratori, poi liste esplicite separate.
assert is_authorized({}, "u1", True, "arm")
assert not is_authorized({}, "u2", False, "arm")
assert not is_authorized({}, None, True, "disarm")
opts = {"arm_users": ["u1", "u2"], "disarm_users": ["u1"]}
assert is_authorized(opts, "u2", False, "arm")
assert not is_authorized(opts, "u2", False, "disarm")
assert not is_authorized(opts, "u3", True, "arm")
assert not is_authorized({"arm_users": [], "disarm_users": []}, "u1", True, "arm")

# Regressione riavvio 18/12/2026: prima risposta senza sezione centrale
# non è "disarmato" noto; pubblicarla generava falsa notifica attivo al
# poll completo successivo.
xml_partial = f"""<root><LINE_STATUS><TIME>{time}</TIME>
<LINE><NUMBER>2</NUMBER><NAME>Porta</NAME><LINE_STATUS>{enc('CLOSED')}</LINE_STATUS></LINE>
</LINE_STATUS></root>"""
s = parse_state(xml_partial, auth)
assert not s.panel_section_seen and s.panel_on is None and not s.panel_known, s
assert parse_state(xml_off, auth).panel_known
assert parse_state(xml, auth).panel_known
print("panel known ok")


# Regressione 20/12/2026: sezione centrale presente ma ambigua dopo uno
# stato noto non deve diventare unknown (perdeva la notifica di armamento).
last = PanelState(panel_section_seen=True, panel_on=False,
                  partitions=[Partition(1, "Casa", armed=False)])
ambiguous = PanelState(panel_section_seen=True, panel_on=None,
                       faults={"tamper": True})
merged = merge_partial_state(ambiguous, last)
assert merged.panel_known and merged.panel_on is False
assert merged.partitions[0].armed is False and merged.faults["tamper"]
assert merged.panel_state_stale
# EXIT TIME e uno stato noto anche senza partizioni gia inserite.
assert PanelState(panel_section_seen=True, exit_time=True).panel_known
print("ambiguous poll ok")

# Regressione 30/12/2026: disarmo reale da shortcut, HA restava armato.
# AREA arrivata senza PARTITION = disinserito noto anche se ON/OFF
# cifrato non si decodifica; non va fuso col precedente "armato".
xml_area_off_unreadable = f"""<root><PANEL_STATUS><TIME>{time}</TIME><AREA>
<PANEL_STATUS>{enc('???')}</PANEL_STATUS></AREA></PANEL_STATUS></root>"""
s = parse_state(xml_area_off_unreadable, auth)
assert s.panel_area_seen and s.panel_on is None and s.panel_known, s
assert not s.armed and not s.partitions
last_armed = PanelState(panel_section_seen=True, panel_area_seen=True,
                        panel_on=True,
                        partitions=[Partition(1, "Casa", armed=True),
                                    Partition(2, "Garage", armed=True)])
merged = merge_partial_state(s, last_armed)
assert merged.panel_known and not merged.armed and not merged.partitions
assert not merged.panel_state_stale
# OFF esplicito vince su PARTITION elencate (partizioni configurate).
xml_off_with_parts = f"""<root><PANEL_STATUS><TIME>{time}</TIME><AREA>
<PANEL_STATUS>{enc('OFF')}</PANEL_STATUS>
<PARTITION><NUMBER>1</NUMBER></PARTITION>
<PARTITION><NUMBER>2</NUMBER></PARTITION>
</AREA></PANEL_STATUS></root>"""
s = parse_state(xml_off_with_parts, auth)
assert s.panel_on is False and not s.armed and not s.partially_armed, s
assert [p.armed for p in s.partitions] == [False, False]
print("disarm regression ok")

# Tre poll centrali ambigui consecutivi: prima conserva l'ultimo noto,
# poi unknown onesto invece di "armato" congelato; OFF fresco chiude.
async def _ambiguous_sequence():
    client = DefenderClient(None, "host", 50080, "code")
    client._session_id = "session"
    client.info = {"_partitions": "1:Casa|2:Garage"}
    client._last_state = PanelState(
        panel_section_seen=True, panel_area_seen=True, panel_on=True,
        partitions=[Partition(1, "Casa", armed=True),
                    Partition(2, "Garage", armed=True)])
    responses = [xml_partial, xml_partial, xml_partial, xml_off]
    async def fake_get(api, params):
        return responses.pop(0)
    client._get = fake_get
    states = []
    for _ in range(4):
        client.prefer_panel_state()
        states.append(await client.async_get_state())
    return states

seq = asyncio.run(_ambiguous_sequence())
assert seq[0].armed and seq[0].panel_state_stale
assert seq[1].armed and seq[1].panel_state_stale
assert not seq[2].panel_known and seq[2].panel_state_stale
assert [p.armed for p in seq[2].partitions] == [False, False]
assert seq[3].panel_known and not seq[3].armed
assert not seq[3].panel_state_stale
print("ambiguous client ok")
