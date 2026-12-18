"""Costanti Fracarro Defender."""
DOMAIN = "fracarro_defender"
CONF_HOST = "host"
CONF_PORT = "port"
CONF_CODE = "code"
CONF_ARM_USERS = "arm_users"
CONF_DISARM_USERS = "disarm_users"
DEFAULT_PORT = 50080
PLATFORMS = ["alarm_control_panel", "binary_sensor", "sensor"]
# Costanti protocollo iDefender (AES-256-CBC, ZeroPadding), estratte dall'APK.
AES_KEY = bytes.fromhex("3958ef54379ea8d0f4dbc451937c74738a41e1e992c0fa41014cb418bab7eb03")
AES_IV = bytes.fromhex("ce3e9a1c6b861528214784576ae2439e")

def is_authorized(options, user_id, is_admin, action):
    """Permesso comando: liste esplicite nelle opzioni; se mai configurate,
    solo amministratori. Nessun utente (automazioni/API senza contesto) = no."""
    options = options or {}
    if CONF_ARM_USERS not in options and CONF_DISARM_USERS not in options:
        return bool(user_id and is_admin)
    key = CONF_ARM_USERS if action == "arm" else CONF_DISARM_USERS
    return bool(user_id) and user_id in (options.get(key) or [])
