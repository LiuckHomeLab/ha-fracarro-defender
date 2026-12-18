"""Client locale MOD-LAN (protocollo iDefender, sola lettura).

Trasporto: GET http://<host>:50080/mlweb.php/<api>
Crypto: AES-256-CBC ZeroPadding, chiave/IV fissi dell'app.
Nessun comando di inserimento/disinserimento in questa versione.
"""
from __future__ import annotations

import base64
import json
import secrets
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

import aiohttp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import AES_IV, AES_KEY


class DefenderError(Exception):
    """Errore generico."""


class DefenderAuthError(DefenderError):
    """Codice utente rifiutato."""


def _pad(data: bytes) -> bytes:
    rem = len(data) % 16
    return data if rem == 0 else data + b"\x00" * (16 - rem)


def crypt(text: str, iv: bytes | None = None) -> str:
    """Functions.Crypt: AES-256-CBC ZeroPadding, output Base64."""
    cipher = Cipher(algorithms.AES(AES_KEY), modes.CBC(iv or AES_IV))
    enc = cipher.encryptor()
    out = enc.update(_pad(text.encode())) + enc.finalize()
    return base64.b64encode(out).decode()


def decrypt_b64(data: str, iv: bytes | None = None) -> str:
    raw = base64.b64decode(data)
    cipher = Cipher(algorithms.AES(AES_KEY), modes.CBC(iv or AES_IV))
    dec = cipher.decryptor()
    out = dec.update(raw) + dec.finalize()
    return out.rstrip(b"\x00").decode("latin1", "replace")


def prepare_usercode(code: str, rnd: str) -> str:
    """Base64(Crypt(rnd) || Crypt(code, rnd))."""
    a = base64.b64decode(crypt(rnd))
    b = base64.b64decode(crypt(code, rnd.encode()[:16].ljust(16, b"\x00")))
    return base64.b64encode(a + b).decode()


def mlweb_data() -> str:
    """Token locale: uid vuoto come l'app in connessione diretta."""
    rnd = secrets.token_hex(8)
    return crypt(json.dumps({"uid": "", "rnd": rnd}, separators=(",", ":")))


def decode_field(data: str, auth_key: str, time: str) -> str:
    """DecodeField: IV = auth_key XOR UTF8(time)."""
    key = auth_key.encode()
    t = time.encode()
    iv = bytes(key[i % len(key)] ^ t[i % len(t)] for i in range(16)) if key and t else AES_IV
    try:
        return decrypt_b64(data, iv)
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
class PanelState:
    panel_type: str = ""
    panel_version: str = ""
    modlan_version: str = ""
    partitions: list[Partition] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    outputs: list[dict[str, Any]] = field(default_factory=list)
    faults: dict[str, bool] = field(default_factory=dict)
    raw_status: str = ""

    @property
    def armed(self) -> bool:
        return bool(self.partitions) and all(p.armed for p in self.partitions)

    @property
    def partially_armed(self) -> bool:
        return any(p.armed for p in self.partitions) and not self.armed

    @property
    def alarm(self) -> bool:
        return any(p.alarm for p in self.partitions) or any(l.alarm for l in self.lines)


FAULT_KEYS = {
    "no_mains": ("NO MAINS", "NO_MAINS", "MAINS"),
    "low_battery": ("LOW BATTERY", "DISCHARGED", "BATTERY"),
    "tamper": ("TAMPER",),
    "fault": ("FAULT",),
    "overload": ("OVERLOAD",),
}


def _truthy(value: Any) -> bool:
    return str(value).strip().upper() in {"1", "ON", "TRUE", "YES", "ARMED", "OPEN", "ALARM"}


def parse_state(text: str, auth_key: str = "") -> PanelState:
    """Parse tollerante XML locale / JSON cloud di s_get_all."""
    state = PanelState()
    text = text.strip()
    if text.startswith("{"):
        data = json.loads(text)
        _parse_json(data, state)
        return state
    root = ET.fromstring(text)
    time_el = root.find(".//TIME")
    time = time_el.text if time_el is not None and time_el.text else ""
    for el in root.iter():
        tag = el.tag.upper()
        val = (el.text or "").strip()
        if auth_key and val and len(val) >= 24:
            decoded = decode_field(val, auth_key, time)
            if decoded and all(32 <= ord(c) < 127 for c in decoded):
                val = decoded
        if tag in {"PANEL_TYPE", "O_PANEL_TYPE"}:
            state.panel_type = val
        elif tag in {"PANEL_VERSION", "O_PANEL_VERSION"}:
            state.panel_version = val
        elif tag in {"MOD_LAN_VERSION", "MLAN_VERSION"}:
            state.modlan_version = val
        elif tag in {"PANEL_STATUS", "O_STATO_CENTRALE", "STATUS"}:
            state.raw_status = val
            _apply_status_text(state, val)
    # Partizioni/linee da elementi ripetuti con attributi o figli.
    for el in root.iter():
        tag = el.tag.upper()
        if tag in {"PARTITION", "PART", "AREA"}:
            num = int(el.get("NUMBER") or el.get("ID") or len(state.partitions) + 1)
            name = el.get("name") or el.get("NAME") or f"Partizione {num}"
            st = (el.get("STATUS") or el.text or "").upper()
            state.partitions.append(Partition(num, name, "ARM" in st and "UNARM" not in st, "ALARM" in st))
        elif tag in {"LINE", "INPUT", "ZONE"}:
            num = int(el.get("NUMBER") or el.get("ID") or len(state.lines) + 1)
            name = el.get("NAME") or el.get("name") or f"Linea {num}"
            st = (el.get("LINE_STATUS") or el.get("STATUS") or el.text or "").upper()
            state.lines.append(Line(num, name, "OPEN" in st, "EXCLUDED" in st,
                                    "ARMED" in st and "UNARMED" not in st,
                                    "BYPASS" in st, "ALARM" in st))
    return state


def _apply_status_text(state: PanelState, val: str) -> None:
    up = val.upper()
    for key, needles in FAULT_KEYS.items():
        if any(n in up for n in needles):
            state.faults[key] = True


def _parse_json(data: dict[str, Any], state: PanelState) -> None:
    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            keys = {k.upper(): v for k, v in obj.items()}
            if "PARTITION" in keys and isinstance(keys["PARTITION"], list):
                for p in keys["PARTITION"]:
                    if isinstance(p, dict):
                        num = int(p.get("NUMBER", len(state.partitions) + 1))
                        st = str(p.get("STATUS", "")).upper()
                        state.partitions.append(Partition(
                            num, str(p.get("NAME", f"Partizione {num}")),
                            _truthy(p.get("ARMED")) or ("ARM" in st and "UNARM" not in st),
                            "ALARM" in st))
            if "LINE" in keys and isinstance(keys["LINE"], list):
                for ln in keys["LINE"]:
                    if isinstance(ln, dict):
                        num = int(ln.get("NUMBER", len(state.lines) + 1))
                        st = str(ln.get("LINE_STATUS", ln.get("STATUS", ""))).upper()
                        state.lines.append(Line(
                            num, str(ln.get("NAME", f"Linea {num}")),
                            "OPEN" in st, "EXCLUDED" in st,
                            "ARMED" in st and "UNARMED" not in st,
                            "BYPASS" in st, "ALARM" in st))
            for k, v in obj.items():
                if k.upper() in {"PANEL_STATUS", "O_STATO_CENTRALE"}:
                    state.raw_status = str(v)
                    _apply_status_text(state, str(v))
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)
    walk(data)


class DefenderClient:
    """Sessione locale read-only: s_connect + s_get_all."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int, code: str) -> None:
        self._session = session
        self._base = f"http://{host}:{port}/mlweb.php"
        self._code = code
        self._session_id: str | None = None
        self._auth_key: str = ""
        self.info: dict[str, str] = {}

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
        rnd = secrets.token_hex(8)  # 16 caratteri
        text = await self._get("s_connect", {"code": prepare_usercode(self._code, rnd)})
        root = ET.fromstring(text)
        values = {el.tag.upper(): (el.text or "").strip() for el in root.iter() if el.text}
        if values.get("ST_CODE", "0") not in {"0", ""}:
            raise DefenderAuthError(f"ST_CODE={values.get('ST_CODE')}")
        raw_session = values.get("SESSION_ID", "")
        self._auth_key = rnd
        try:
            self._session_id = decrypt_b64(raw_session, rnd.encode()[:16]) if raw_session else ""
        except Exception:  # noqa: BLE001
            self._session_id = raw_session
        self.info = values
        # Partizioni dichiarate in s_connect (PART_ARM/PART_UNARM).
        parts = []
        for el in root.iter():
            if el.tag.upper() in {"PART_ARM", "PART_UNARM"}:
                for child in el:
                    if child.tag.upper() == "PART_ID":
                        parts.append(child.get("name") or (child.text or "").strip())
        if parts:
            self.info["_partitions"] = "|".join(parts)
        return values

    async def async_get_state(self) -> PanelState:
        if self._session_id is None:
            await self.connect()
        text = await self._get("s_get_all", {
            "session_id": crypt(self._session_id or "", self._auth_key.encode()[:16].ljust(16, b"\x00")),
            "auth_code": crypt(self._auth_key),
            "getall_pty": "all",
        })
        state = parse_state(text, self._auth_key)
        state.panel_type = state.panel_type or self.info.get("PANEL_TYPE", "")
        state.panel_version = state.panel_version or self.info.get("PANEL_VERSION", "")
        state.modlan_version = state.modlan_version or self.info.get("MOD_LAN_VERSION", "")
        if not state.partitions and self.info.get("_partitions"):
            state.partitions = [Partition(i + 1, n) for i, n in enumerate(self.info["_partitions"].split("|"))]
        return state

    async def async_test(self) -> dict[str, str]:
        """Valida host+codice con s_connect (sola lettura)."""
        return await self.connect()
