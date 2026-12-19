"""Costanti Fracarro Defender."""
import re

DOMAIN = "fracarro_defender"
# Allineata a manifest.json (verificato dai test): è la versione
# dell'integrazione esposta nel device registry e negli attributi.
VERSION = "0.3.0"
CONF_HOST = "host"
CONF_PORT = "port"
CONF_CODE = "code"
CONF_ARM_USERS = "arm_users"
CONF_DISARM_USERS = "disarm_users"
# Servizio notify per le notifiche critiche: vuoto = nessuna notifica.
# Nessun default personale nel codice.
CONF_NOTIFY_SERVICE = "notify_service"
# Tipi di notifica critica attivabili singolarmente nelle opzioni.
NOTIFY_TYPES = ("triggered", "tamper", "low_battery", "no_mains", "fault", "overload")
DEFAULT_PORT = 50080
PLATFORMS = ["alarm_control_panel", "binary_sensor", "sensor"]
# Costanti protocollo iDefender (AES-256-CBC, ZeroPadding), estratte dall'APK.
AES_KEY = bytes.fromhex("3958ef54379ea8d0f4dbc451937c74738a41e1e992c0fa41014cb418bab7eb03")
AES_IV = bytes.fromhex("ce3e9a1c6b861528214784576ae2439e")


def notify_toggle_key(notify_type):
    """Chiave opzione del toggle per un tipo di notifica."""
    return f"notify_{notify_type}"


def normalize_notify_service(value):
    """Nome servizio notify senza dominio, o None se vuoto/non valido.

    Accetta "notify.famiglia" e "famiglia"; vuoto = notifiche spente.
    """
    name = str(value or "").strip()
    if name.startswith("notify."):
        name = name[len("notify."):]
    if not name or not re.fullmatch(r"[a-z0-9_]+", name):
        return None
    return name


def is_authorized(options, user_id, is_admin, action):
    """Permesso comando: liste esplicite nelle opzioni; se mai configurate,
    solo amministratori. Nessun utente (automazioni/API senza contesto) = no."""
    options = options or {}
    if CONF_ARM_USERS not in options and CONF_DISARM_USERS not in options:
        return bool(user_id and is_admin)
    key = CONF_ARM_USERS if action == "arm" else CONF_DISARM_USERS
    return bool(user_id) and user_id in (options.get(key) or [])
