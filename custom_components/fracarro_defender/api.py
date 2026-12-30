"""Client locale MOD-LAN (protocollo iDefender).

Trasporto: GET http://<host>:50080/mlweb.php/<api>
Crypto: AES-256-CBC ZeroPadding, chiave/IV fissi dell'app.
"""
from __future__ import annotations

import asyncio
import base64
import json
import secrets
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

import aiohttp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import (AES_IV, AES_KEY, PANEL_EVENTS_DOWNLOAD,
                    clean_display_name)
from .events import parse_memory_events


class DefenderError(Exception):
    """Errore generico."""


class DefenderAuthError(DefenderError):
    """Codice utente rifiutato."""


def _pad(data: bytes) -> bytes:
    rem = len(data) % 16
    return data if rem == 0 else data + b"\x00" * (16 - rem)


def crypt(text: str | bytes, iv: bytes | None = None) -> str:
    """Functions.Crypt: AES-256-CBC ZeroPadding, output Base64."""
    data = text if isinstance(text, bytes) else text.encode()
    cipher = Cipher(algorithms.AES(AES_KEY), modes.CBC(iv or AES_IV))
    enc = cipher.encryptor()
    out = enc.update(_pad(data)) + enc.finalize()
    return base64.b64encode(out).decode()


def decrypt_b64(data: str, iv: bytes | None = None) -> str:
    raw = base64.b64decode(data)
    cipher = Cipher(algorithms.AES(AES_KEY), modes.CBC(iv or AES_IV))
    dec = cipher.decryptor()
    out = dec.update(raw) + dec.finalize()
    return out.rstrip(b"\x00").decode("latin1", "replace")


def prepare_usercode(code: str, rnd: str | bytes) -> str:
    """Base64(Crypt(rnd) || Crypt(code, rnd)); rnd = 16 byte casuali."""
    rnd_bytes = rnd if isinstance(rnd, bytes) else rnd.encode()
    rnd_bytes = rnd_bytes[:16].ljust(16, b"\x00")
    a = base64.b64decode(crypt(rnd_bytes))
    b = base64.b64decode(crypt(code, rnd_bytes))
    return base64.b64encode(a + b).decode()


def mlweb_data() -> str:
    """Token locale: uid vuoto come l'app in connessione diretta."""
    rnd = secrets.token_hex(8)
    return crypt(json.dumps({"uid": "", "rnd": rnd}, separators=(",", ":")))


def decode_field(data: str, auth_key: str | bytes, time: str) -> str:
    """DecodeField app: IV = auth_key XOR UTF8(time), time troncato/zero-padded.

    PrepareStatusIV XORa le 4 word dell'auth_key con quelle del time:
    oltre la lunghezza del time l'XOR è con 0, non ciclico.
    """
    if not auth_key:
        return data
    key = auth_key if isinstance(auth_key, bytes) else auth_key.encode()
    key = key[:16].ljust(16, b"\x00")
    if time:
        t = time.encode()[:16].ljust(16, b"\x00")
        iv = bytes(k ^ x for k, x in zip(key, t))
    else:
        iv = key
    try:
        return decrypt_b64(data, iv).strip("\x00").strip()
    except Exception:  # noqa: BLE001 - campo non cifrato/ignoto
        return data


@dataclass
class Partition:
    number: int
    name: str
    armed: bool = False
    alarm: bool = False


@dataclass
class Line:
    number: int
    name: str
    open: bool = False
    excluded: bool = False
    armed: bool = False
    bypassed: bool = False
    alarm: bool = False


@dataclass
class Output:
    """Uscita centrale, sola lettura: nessun comando di attivazione.

    Nome/tipo/manuale sono valorizzati solo se il MOD-LAN li espone in
    OUTPUT_STATUS; altrimenti restano vuoti/None (ignoti, non inventati).
    """

    number: int | None = None
    name: str = ""
    status: str = ""
    active: bool | None = None
    type: str = ""
    manual: bool | None = None


@dataclass
class PanelState:
    panel_type: str = ""
    panel_version: str = ""
    modlan_version: str = ""
    partitions: list[Partition] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    outputs: list[Output] = field(default_factory=list)
    faults: dict[str, bool] = field(default_factory=dict)
    raw_status: str = ""
    panel_on: bool | None = None
    alarm_condition: bool = False
    entry_time: bool = False
    exit_time: bool = False
    panel_section_seen: bool = False
    panel_area_seen: bool = False
    panel_state_stale: bool = False
    line_section_seen: bool = False
    output_section_seen: bool = False

    @property
    def panel_known(self) -> bool:
        """Lo stato centrale è davvero noto, non solo assente dalla risposta.

        Al riavvio il primo s_get_all può tornare senza la sezione
        centrale (o con uno stato non decodificato): senza questa
        distinzione l'assenza veniva pubblicata come "disarmato" e il
        poll successivo, completo, generava una falsa transizione
        disarmato -> armato (con notifica). È noto solo se la sezione
        centrale è arrivata e dice ON/OFF, oppure elenca partizioni
        inserite.
        """
        # AREA è la sezione vera: se è arrivata, l'assenza di PARTITION
        # significa partizioni disinserite (presenza = inserita), anche
        # se il campo ON/OFF cifrato non si è lasciato decodificare.
        # Senza AREA, invece, una sezione riassuntiva/ambigua non basta.
        return self.panel_section_seen and (
            self.panel_on is not None
            or self.panel_area_seen
            or any(p.armed for p in self.partitions)
            or self.alarm_condition or self.entry_time or self.exit_time)

    @property
    def armed(self) -> bool:
        # OFF esplicito vince su eventuali PARTITION elencate: alcune
        # risposte possono elencare le partizioni configurate anche a
        # impianto disinserito, e la sola presenza non deve riarmarlo.
        if self.panel_on is False:
            return False
        if self.partitions:
            return all(p.armed for p in self.partitions)
        return self.panel_on is True

    @property
    def partially_armed(self) -> bool:
        if self.panel_on is False:
            return False
        return any(p.armed for p in self.partitions) and not self.armed

    @property
    def alarm(self) -> bool:
        return self.alarm_condition or any(p.alarm for p in self.partitions) or any(l.alarm for l in self.lines)


def merge_partial_state(state: PanelState, last: PanelState | None) -> PanelState:
    """Merge a partial/ambiguous poll into the last known panel state.

    A panel section can be present yet ambiguous (no ON/OFF, no armed
    partition and no recognised transient): publishing it would flip a
    known disarmed/armed panel to unknown, and the next valid poll would
    look like a transition that notification guards may discard. Keep
    the last known panel fields in that case, while retaining fresh
    lines/outputs and any newly reported fault/alarm flags.
    """
    if last is None:
        return state
    if not state.panel_known and last.panel_known:
        new_faults = dict(state.faults)
        state.partitions = list(last.partitions)
        state.raw_status = last.raw_status
        state.panel_on = last.panel_on
        state.alarm_condition = last.alarm_condition or state.alarm_condition
        state.entry_time = last.entry_time
        state.exit_time = last.exit_time
        state.faults = {**last.faults, **{k: True for k, v in new_faults.items() if v}}
        state.panel_section_seen = True
        state.panel_area_seen = last.panel_area_seen
        # Stato centrale ripreso dall'ultimo poll noto, non letto ora:
        # non deve diventare il nuovo "ultimo noto" né restare armato
        # per sempre se la centrale smette di dare uno stato leggibile.
        state.panel_state_stale = True
    if not state.line_section_seen:
        state.lines = list(last.lines)
    if not state.output_section_seen:
        state.outputs = list(last.outputs)
    return state


FAULT_KEYS = {
    "no_mains": ("NO MAINS", "NO_MAINS", "MAINS"),
    "low_battery": ("LOW BATTERY", "DISCHARGED", "BATTERY"),
    "tamper": ("TAMPER",),
    "fault": ("FAULT",),
    "overload": ("OVERLOAD",),
}


def _truthy(value: Any) -> bool:
    return str(value).strip().upper() in {"1", "ON", "TRUE", "YES", "ARMED", "OPEN", "ALARM"}


def _child_text(el: ET.Element, tag: str) -> str:
    child = el.find(tag)
    return (child.text or "").strip() if child is not None and child.text else ""


def _output_active(status: str) -> bool | None:
    up = status.strip().upper()
    if up in {"ACTIVATED", "ON", "TRUE", "1", "OPEN"}:
        return True
    if up in {"DEACTIVATED", "OFF", "FALSE", "0", "CLOSED"}:
        return False
    return None


def _output_manual(type_text: str, manual_text: str) -> bool | None:
    """Manuale solo se il protocollo lo dice; altrimenti ignoto (None)."""
    manual_up = str(manual_text or "").strip().upper()
    if manual_up in {"1", "ON", "TRUE", "YES", "MANUAL", "MANUALE"}:
        return True
    if manual_up in {"0", "OFF", "FALSE", "NO", "AUTO", "AUTOMATIC", "AUTOMATICA"}:
        return False
    type_up = str(type_text or "").strip().upper()
    if "MANUAL" in type_up:
        return True
    if "AUTO" in type_up:
        return False
    return None


_KNOWN_STATUS = {
    "ON", "OFF", "ARMED", "UNARMED", "OPEN", "CLOSED", "EXCLUDED",
    "BYPASSED", "ACTIVATED", "DEACTIVATED", "ALARM CONDITION",
    "ENTRY TIME", "EXIT TIME", "OVERLOAD CONDITION", "DISCHARGED BATTERY",
    "LOW BATTERY", "TAMPER ALARM", "L24H ALARM", "NO MAINS",
    "FAULT CONDITION", "FALSE KEY ALARM",
}


def _decoded(val: str, auth_key: str | bytes, time: str) -> str:
    raw = val or ""
    val = raw.strip()
    if not val or not auth_key:
        return val
    # Primario: logica app (IV = auth_key XOR TIME). Varianti difensive per
    # TIME con whitespace / sezioni con timestamp in formato diverso:
    # si accetta solo un valore del vocabolario noto, mai testo casuale.
    candidates = [decode_field(val, auth_key, time)]
    if time and time != time.strip():
        candidates.append(decode_field(val, auth_key, time.strip()))
    if time:
        key = auth_key if isinstance(auth_key, bytes) else auth_key.encode()
        key = key[:16].ljust(16, b"\x00")
        t = time.strip().encode()
        if t:
            cyclic = bytes(k ^ t[i % len(t)] for i, k in enumerate(key))
            try:
                candidates.append(decrypt_b64(val, cyclic).strip("\x00").strip())
            except Exception:  # noqa: BLE001
                pass
        candidates.append(decode_field(val, auth_key, ""))
    for decoded in candidates:
        clean = decoded.strip("\x00").strip()
        if clean.upper() in _KNOWN_STATUS:
            return clean
    decoded = candidates[0].strip("\x00").strip()
    if decoded and all(32 <= ord(c) < 127 for c in decoded):
        return decoded
    return val


def _find_section(root: ET.Element, tag: str, child_tag: str) -> ET.Element | None:
    """Sezione omonima giusta: quella che contiene child_tag discendente.

    La risposta reale può contenere un PANEL_STATUS/LINE_STATUS riassuntivo
    prima della sezione vera; prendere il primo omonimo perde AREA/LINE e
    il TIME per DecodeField (stato grezzo cifrato, tutto disinserito).
    """
    candidates = [root] if root.tag.upper() == tag else []
    candidates += [el for el in root.iter() if el.tag.upper() == tag and el is not root]
    for el in candidates:
        if any(c.tag.upper() == child_tag for c in el.iter() if c is not el):
            return el
    return candidates[0] if candidates else None


def _desc_text(el: ET.Element, tag: str) -> str:
    for c in el.iter():
        if c is not el and c.tag.upper() == tag and c.text and c.text.strip():
            return c.text.strip()
    return ""


def _desc_time(el: ET.Element) -> str:
    # TIME esatto come textContent app, senza strip preventivo.
    for c in el.iter():
        if c is not el and c.tag.upper() == "TIME" and c.text and c.text.strip():
            return c.text
    return ""


def _apply_status_text(state: PanelState, val: str) -> None:
    up = val.strip().upper()
    if up in {"ON", "ARMED", "TOTAL", "TOTALE"}:
        state.panel_on = True
    elif up in {"OFF", "DISARMED", "UNARMED"}:
        state.panel_on = False
    if up == "ALARM CONDITION":
        state.alarm_condition = True
    elif up == "ENTRY TIME":
        state.entry_time = True
    elif up == "EXIT TIME":
        state.exit_time = True
    for key, needles in FAULT_KEYS.items():
        if any(n in up for n in needles):
            # "LOW BATTERY"/"DISCHARGED BATTERY" non devono accendere tamper ecc.
            state.faults[key] = True
    if up in {"OVERLOAD CONDITION", "OVERLOAD"}:
        state.faults["overload"] = True


def _normalize_panel_off(state: PanelState) -> PanelState:
    """OFF esplicito: nessuna partizione può risultare inserita."""
    if state.panel_on is False:
        for part in state.partitions:
            part.armed = False
    return state


def parse_state(text: str, auth_key: str | bytes = "") -> PanelState:
    """Parse XML locale reale / JSON cloud di s_get_all.

    Formato locale (da app iDefender):
      PANEL_STATUS > TIME, AREA > PANEL_STATUS(cifrato ON/OFF),
        STATUS(cifrato, ripetuto), PARTITION > NUMBER
        (la sola presenza di PARTITION = partizione inserita)
      LINE_STATUS > TIME, LINE > NUMBER, NAME, LINE_STATUS(cifrato)
      OUTPUT_STATUS > TIME, OUTPUT > NUMBER, STATUS(cifrato)
    Ogni sezione usa il proprio TIME per DecodeField.
    """
    state = PanelState()
    text = text.strip()
    if text.startswith("{") or text.startswith("["):
        data = json.loads(text)
        _parse_json(data, state)
        return _normalize_panel_off(state)
    root = ET.fromstring(text)

    # Metadati eventuali.
    for el in root.iter():
        tag = el.tag.upper()
        val = (el.text or "").strip()
        if tag in {"PANEL_TYPE", "O_PANEL_TYPE"} and val:
            state.panel_type = val
        elif tag in {"PANEL_VERSION", "O_PANEL_VERSION"} and val:
            state.panel_version = val
        elif tag in {"MOD_LAN_VERSION", "MLAN_VERSION"} and val:
            state.modlan_version = val

    panel_section = _find_section(root, "PANEL_STATUS", "AREA")
    if panel_section is not None:
        state.panel_section_seen = True
        time = _desc_time(panel_section)
        area = next((c for c in panel_section.iter()
                     if c is not panel_section and c.tag.upper() == "AREA"), None)
        if area is not None:
            state.panel_area_seen = True
            status_el = next((c for c in area.iter()
                              if c is not area and c.tag.upper() == "PANEL_STATUS"), None)
            if status_el is not None and status_el.text:
                state.raw_status = _decoded(status_el.text, auth_key, time)
                _apply_status_text(state, state.raw_status)
            for status_el in area.iter():
                if status_el.tag.upper() == "STATUS" and status_el.text:
                    _apply_status_text(state, _decoded(status_el.text, auth_key, time))
            seen_parts: set[int] = set()
            for part_el in area.iter():
                if part_el.tag.upper() != "PARTITION":
                    continue
                num_text = _child_text(part_el, "NUMBER") or _desc_text(part_el, "NUMBER") or part_el.get("NUMBER") or part_el.get("ID")
                if not num_text:
                    continue
                num = int(num_text)
                if num in seen_parts:
                    continue
                seen_parts.add(num)
                name = clean_display_name(
                    part_el.get("name") or part_el.get("NAME")
                    or _child_text(part_el, "NAME"), f"Partizione {num}")
                # Presenza nella lista = inserita (logica app).
                state.partitions.append(Partition(num, name, armed=True))
        elif panel_section.text and panel_section.text.strip():
            # Fallback formato piatto.
            state.raw_status = _decoded(panel_section.text, auth_key, time)
            _apply_status_text(state, state.raw_status)

    line_section = _find_section(root, "LINE_STATUS", "LINE")
    if line_section is not None:
        state.line_section_seen = True
        time = _desc_time(line_section)
        seen_lines: set[int] = set()
        for line_el in [c for c in line_section.iter() if c.tag.upper() == "LINE"]:
            num_text = _child_text(line_el, "NUMBER") or line_el.get("NUMBER") or line_el.get("ID")
            if not num_text:
                continue
            num = int(num_text)
            if num in seen_lines:
                continue
            seen_lines.add(num)
            name = clean_display_name(
                _child_text(line_el, "NAME") or line_el.get("NAME")
                or line_el.get("name"), f"Linea {num}")
            statuses = [
                _decoded(child.text or "", auth_key, time).upper()
                for child in line_el.iter()
                if child.tag.upper() in {"LINE_STATUS", "STATUS"} and child.text
            ]
            if not statuses and (line_el.get("LINE_STATUS") or line_el.get("STATUS")):
                statuses = [(line_el.get("LINE_STATUS") or line_el.get("STATUS") or "").upper()]
            joined = " | ".join(statuses)
            state.lines.append(Line(
                num, name,
                open="OPEN" in joined,
                excluded="EXCLUDED" in joined or "BYPASS" in joined,
                armed="ARMED" in joined and "UNARMED" not in joined,
                bypassed="BYPASS" in joined,
                alarm="ALARM" in joined,
            ))

    output_section = _find_section(root, "OUTPUT_STATUS", "OUTPUT")
    if output_section is not None:
        state.output_section_seen = True
        time = _desc_time(output_section)
        seen_outputs: set[int] = set()
        for out_el in [c for c in output_section.iter() if c.tag.upper() == "OUTPUT"]:
            num_text = _child_text(out_el, "NUMBER") or out_el.get("NUMBER")
            number = int(num_text) if num_text and num_text.lstrip("-").isdigit() else None
            if number is not None:
                if number in seen_outputs:
                    continue
                seen_outputs.add(number)
            status_el = next((c for c in out_el.iter()
                              if c is not out_el and c.tag.upper() == "STATUS"), None)
            status = _decoded(status_el.text or "", auth_key, time).upper() if status_el is not None else ""
            # Nome/tipo/manuale: solo se esposti (figli o attributi),
            # mai dedotti dal numero. Sola lettura: nessun comando.
            name = clean_display_name(
                _child_text(out_el, "NAME") or out_el.get("NAME")
                or out_el.get("name"))
            out_type = (_child_text(out_el, "TYPE") or _child_text(out_el, "MODE")
                        or out_el.get("TYPE") or out_el.get("MODE") or "")
            manual_text = _child_text(out_el, "MANUAL") or out_el.get("MANUAL") or ""
            state.outputs.append(Output(
                number=number, name=name, status=status,
                active=_output_active(status), type=out_type,
                manual=_output_manual(out_type, manual_text)))

    # Fallback vecchio formato a attributi (test/sintetico), solo se vuoto.
    if not state.partitions and not state.lines:
        for el in root.iter():
            tag = el.tag.upper()
            if tag in {"PARTITION", "PART", "AREA"} and (el.get("STATUS") or el.get("NUMBER")):
                num = int(el.get("NUMBER") or el.get("ID") or len(state.partitions) + 1)
                name = clean_display_name(
                    el.get("name") or el.get("NAME"), f"Partizione {num}")
                st = (el.get("STATUS") or el.text or "").upper()
                state.partitions.append(Partition(num, name, "ARM" in st and "UNARM" not in st, "ALARM" in st))
            elif tag in {"LINE", "INPUT", "ZONE"} and (el.get("LINE_STATUS") or el.get("STATUS") or el.get("NUMBER")):
                num = int(el.get("NUMBER") or el.get("ID") or len(state.lines) + 1)
                name = clean_display_name(
                    el.get("NAME") or el.get("name"), f"Linea {num}")
                st = (el.get("LINE_STATUS") or el.get("STATUS") or el.text or "").upper()
                state.lines.append(Line(num, name, "OPEN" in st, "EXCLUDED" in st,
                                        "ARMED" in st and "UNARMED" not in st,
                                        "BYPASS" in st, "ALARM" in st))
    return _normalize_panel_off(state)


def _parse_json(data: Any, state: PanelState) -> None:
    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            keys = {k.upper(): v for k, v in obj.items()}
            if "PANEL_STATUS" in keys and isinstance(keys["PANEL_STATUS"], str):
                state.raw_status = keys["PANEL_STATUS"]
                _apply_status_text(state, state.raw_status)
            if isinstance(keys.get("STATUS"), list):
                for item in keys["STATUS"]:
                    if isinstance(item, str):
                        _apply_status_text(state, item)
            if "PANEL_STATUS" in keys or isinstance(keys.get("PARTITION"), list):
                state.panel_section_seen = True
            if isinstance(keys.get("PARTITION"), list):
                for part in keys["PARTITION"]:
                    if isinstance(part, dict) and part.get("NUMBER") is not None:
                        num = int(part["NUMBER"])
                        # Come XML: presenza in lista = inserita, salvo stato esplicito contrario.
                        st = str(part.get("STATUS", "")).upper()
                        armed = not ("UNARM" in st or st in {"OFF", "DISARMED"})
                        if "ARMED" in part:
                            armed = _truthy(part.get("ARMED"))
                        state.partitions.append(Partition(
                            num, clean_display_name(
                                part.get("NAME"), f"Partizione {num}"),
                            armed, "ALARM" in st))
            if isinstance(keys.get("LINE"), list):
                state.line_section_seen = True
                for ln in keys["LINE"]:
                    if isinstance(ln, dict) and ln.get("NUMBER") is not None:
                        num = int(ln["NUMBER"])
                        raw = ln.get("LINE_STATUS", ln.get("STATUS", ""))
                        st = " | ".join(raw) if isinstance(raw, list) else str(raw)
                        st = st.upper()
                        state.lines.append(Line(
                            num, clean_display_name(
                                ln.get("NAME"), f"Linea {num}"),
                            "OPEN" in st, "EXCLUDED" in st or "BYPASS" in st,
                            "ARMED" in st and "UNARMED" not in st,
                            "BYPASS" in st, "ALARM" in st))
            if isinstance(keys.get("OUTPUT"), list):
                state.output_section_seen = True
                for out in keys["OUTPUT"]:
                    if not isinstance(out, dict):
                        continue
                    item = {str(k).upper(): v for k, v in out.items()}
                    raw = item.get("STATUS", "")
                    status = (" | ".join(str(s) for s in raw)
                              if isinstance(raw, list) else str(raw)).upper()
                    out_type = str(item.get("TYPE", item.get("MODE", "")) or "")
                    number = item.get("NUMBER")
                    state.outputs.append(Output(
                        number=int(number) if number is not None else None,
                        name=clean_display_name(item.get("NAME")),
                        status=status, active=_output_active(status),
                        type=out_type,
                        manual=_output_manual(out_type, str(item.get("MANUAL", "") or ""))))
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)
    walk(data)


class DefenderClient:
    """Sessione locale: s_connect + s_get_all + s_command_part."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int, code: str) -> None:
        self._session = session
        self._base = f"http://{host}:{port}/mlweb.php"
        self._code = code
        self._session_id: str | None = None
        self._auth_key: bytes = b""
        self.info: dict[str, str] = {}
        self._last_state: PanelState | None = None
        self._priority_idx = 0
        self._ambiguous_panel_polls = 0

    async def _get(self, api: str, params: dict[str, str]) -> str:
        params = {**params, "mlweb_data": mlweb_data()}
        try:
            async with self._session.get(
                f"{self._base}/{api}", params=params,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                resp.raise_for_status()
                return await resp.text()
        except aiohttp.ClientError as err:
            raise DefenderError(str(err)) from err

    async def connect(self) -> dict[str, str]:
        rnd = secrets.token_bytes(16)
        text = await self._get("s_connect", {"code": prepare_usercode(self._code, rnd)})
        root = ET.fromstring(text)
        values = {el.tag.upper(): (el.text or "").strip() for el in root.iter() if el.text}
        if values.get("ST_CODE", "0") not in {"0", ""}:
            raise DefenderAuthError(f"ST_CODE={values.get('ST_CODE')}")
        raw_session = values.get("SESSION_ID", "")
        self._auth_key = rnd
        try:
            self._session_id = decrypt_b64(raw_session, rnd) if raw_session else ""
        except Exception:  # noqa: BLE001
            self._session_id = raw_session
        self.info = values
        # Partizioni dichiarate in s_connect: solo PART_ARM (PART_UNARM è
        # la stessa lista con permesso di disinserimento, non duplicare).
        parts = []
        part_arm = root.find(".//PART_ARM")
        if part_arm is not None:
            for child in part_arm.iter():
                if child.tag.upper() == "PART_ID" and (child.text or "").strip():
                    num = (child.text or "").strip()
                    name = clean_display_name(
                        child.get("name"), f"Partizione {num}")
                    parts.append(f"{num}:{name}")
        if parts:
            self.info["_partitions"] = "|".join(parts)
        return values

    def invalidate_session(self) -> None:
        """Forza un nuovo s_connect al prossimo poll.

        Dopo comandi da telecomando fisico (MOD-WL16) la sessione
        MOD-LAN può continuare a servire uno stato centrale vecchio
        mentre la memoria eventi è aggiornata: una sessione nuova
        rilegge lo stato reale senza riavviare Home Assistant.
        """
        self._session_id = None

    def prefer_line_state(self) -> None:
        """Il prossimo s_get_all chiede con priorita lo stato linee
        (dopo un'esclusione/inclusione linea)."""
        self._priority_idx = 1

    def prefer_panel_state(self) -> None:
        """Il prossimo s_get_all chiede con priorità lo stato centrale.

        Dopo un comando arma/disarma la sezione che conta è
        O_STATO_CENTRALE: senza questo, la rotazione delle priorità
        potrebbe servire prima linee/uscite e ritardare l'aggiornamento
        visibile in Home Assistant di diversi poll.
        """
        self._priority_idx = 0

    async def async_get_state(self) -> PanelState:
        # Senza un ultimo stato noto (avvio/riavvio) una risposta priva
        # della sezione centrale non va pubblicata: sembrerebbe
        # "disarmato" e il poll completo successivo una falsa
        # attivazione. Si riprova qualche volta forzando la priorità
        # sullo stato centrale; se resta ignoto si solleva un errore,
        # così le entità restano non disponibili invece di mentire.
        for attempt in range(4):
            state = await self._async_fetch_state()
            if state.panel_known and not state.panel_state_stale:
                self._last_state = state
            if self._last_state is not None:
                return state
            if attempt < 3:
                self.prefer_panel_state()
                await asyncio.sleep(1.0)
        raise DefenderError("Stato centrale non ancora disponibile dal MOD-LAN")

    async def _async_fetch_state(self) -> PanelState:
        if self._session_id is None:
            await self.connect()
        # Come l'app: auth_key casuale nuovo a ogni s_get_all.
        auth_key = secrets.token_bytes(16)
        self._auth_key = auth_key
        # Come l'app: priorità a rotazione per sezione (stato/linee/uscite);
        # "all" non è un valore usato dall'app e può non aggiornare le linee.
        priorities = ("O_STATO_CENTRALE", "O_COM_LIN_ALL", "O_COM_USC_ALL", "")
        priority = priorities[self._priority_idx % len(priorities)]
        self._priority_idx += 1
        text = await self._get("s_get_all", {
            "session_id": crypt(self._session_id or "", auth_key),
            "auth_code": crypt(auth_key),
            "getall_pty": priority,
        })
        state = parse_state(text, auth_key)
        if state.panel_known:
            self._ambiguous_panel_polls = 0
        elif priority == "O_STATO_CENTRALE":
            # Solo i poll con priorità centrale contano: linee/uscite
            # possono omettere legittimamente la sezione centrale.
            self._ambiguous_panel_polls += 1
        # Poll parziali/ambigui: conserva l'ultimo stato centrale noto.
        state = merge_partial_state(state, self._last_state)
        if state.panel_state_stale and self._ambiguous_panel_polls >= 3:
            # Tre letture centrali consecutive senza stato leggibile:
            # meglio unknown onesto che un "armato" congelato per
            # sempre dopo un disarmo reale (regressione 30/12/2026).
            state.partitions = []
            state.raw_status = ""
            state.panel_on = None
            state.panel_area_seen = False
            state.alarm_condition = False
            state.entry_time = False
            state.exit_time = False
        state.panel_type = state.panel_type or self.info.get("PANEL_TYPE", "")
        state.panel_version = state.panel_version or self.info.get("PANEL_VERSION", "")
        state.modlan_version = state.modlan_version or self.info.get("MOD_LAN_VERSION", "")
        if self.info.get("_partitions"):
            # s_get_all elenca solo le partizioni inserite: completa con le
            # note da s_connect marcando le assenti come disinserite.
            armed = {part.number: part for part in state.partitions
                     if part.armed}
            merged = []
            for item in self.info["_partitions"].split("|"):
                num_text, _, name = item.partition(":")
                num = int(num_text)
                part = armed.get(num)
                merged.append(Partition(
                num, clean_display_name(name, f"Partizione {num}"),
                armed=part is not None,
                                        alarm=part.alarm if part else False))
            # Partizioni inserite non dichiarate in s_connect: tienile.
            merged.extend(part for num, part in armed.items() if num not in {p.number for p in merged})
            state.partitions = merged
        return state

    @staticmethod
    def _check_st_code(text: str) -> None:
        try:
            root = ET.fromstring(text)
            values = {el.tag.upper(): (el.text or "").strip()
                      for el in root.iter() if el.text}
        except ET.ParseError:
            values = {}
        if values.get("ST_CODE", "0") not in {"0", ""}:
            raise DefenderAuthError(f"ST_CODE={values.get('ST_CODE')}")

    async def async_command(self, armed: bool, partition: int | None = None) -> None:
        """s_command_part come l'app: code/session/set[/part] cifrati con rnd.

        Senza part = totale; con part = singola partizione (parziale).
        """
        if self._session_id is None:
            await self.connect()
        rnd = secrets.token_bytes(16)
        params = {
            "code": prepare_usercode(self._code, rnd),
            "session_id": crypt(self._session_id or "", rnd),
            "set": crypt("ON" if armed else "OFF", rnd),
        }
        if partition is not None:
            params["part"] = crypt(str(partition), rnd)
        text = await self._get("s_command_part", params)
        self._check_st_code(text)

    async def async_set_line_exclusion(self, number: int, excluded: bool) -> None:
        """s_line_exclusion come l'app (LineBypass): set ON=bypass in chiaro.

        Solo linee: nessuna attivazione/esclusione uscite in questo
        client, per scelta (uscite in sola lettura).
        """
        if self._session_id is None:
            await self.connect()
        rnd = secrets.token_bytes(16)
        text = await self._get("s_line_exclusion", {
            "code": prepare_usercode(self._code, rnd),
            "session_id": crypt(self._session_id or "", rnd),
            "set": "ON" if excluded else "OFF",
            "number": str(number),
        })
        self._check_st_code(text)

    async def async_get_memory_events(
            self, count: int = PANEL_EVENTS_DOWNLOAD,
            known_names=None) -> list[dict]:
        """s_mem_ev come l'app (LoadEvent): ultimi eventi, 1 = piu recente.

        Sola lettura. Parametri: code/session cifrati con rnd,
        auth_code=Crypt(rnd), event_start=1, event_num=count.
        """
        if self._session_id is None:
            await self.connect()
        rnd = secrets.token_bytes(16)
        text = await self._get("s_mem_ev", {
            "code": prepare_usercode(self._code, rnd),
            "session_id": crypt(self._session_id or "", rnd),
            "auth_code": crypt(rnd),
            "event_start": "1",
            "event_num": str(count),
        })
        try:
            return parse_memory_events(text, known_names)
        except ET.ParseError as err:
            raise DefenderError(f"s_mem_ev: risposta non XML ({err})") from err

    async def async_test(self) -> dict[str, str]:
        """Valida host+codice con s_connect (sola lettura)."""
        return await self.connect()
