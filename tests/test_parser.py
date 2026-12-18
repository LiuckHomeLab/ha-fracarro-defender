import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]/"custom_components"))
# api imports aiohttp/cryptography only
import types
sys.modules.setdefault("aiohttp", types.ModuleType("aiohttp"))
pkg=types.ModuleType("fracarro_defender"); pkg.__path__=[str(pathlib.Path(__file__).parents[1]/"custom_components/fracarro_defender")]; sys.modules["fracarro_defender"]=pkg
from fracarro_defender.api import parse_state
xml="""<root><PANEL_STATUS>NO MAINS</PANEL_STATUS><PARTITION NUMBER="1" name="Casa" STATUS="ARMED"/><LINE NUMBER="1" NAME="Porta" LINE_STATUS="OPEN"/></root>"""
s=parse_state(xml)
assert s.partitions[0].armed and s.lines[0].open and s.faults["no_mains"]
js='{"O_STATO_CENTRALE":"ALARM CONDITION","PARTITION":[{"NUMBER":1,"NAME":"Casa","STATUS":"ARMED"}],"LINE":[{"NUMBER":2,"NAME":"Finestra","LINE_STATUS":"EXCLUDED"}]}'
s=parse_state(js)
assert s.lines[0].excluded
print("ok")
