"""Costanti Fracarro Defender."""
DOMAIN = "fracarro_defender"
CONF_HOST = "host"
CONF_PORT = "port"
CONF_CODE = "code"
DEFAULT_PORT = 50080
PLATFORMS = ["alarm_control_panel", "binary_sensor", "sensor"]
# Costanti protocollo iDefender (AES-256-CBC, ZeroPadding), estratte dall'APK.
AES_KEY = bytes.fromhex("3958ef54379ea8d0f4dbc451937c74738a41e1e992c0fa41014cb418bab7eb03")
AES_IV = bytes.fromhex("ce3e9a1c6b861528214784576ae2439e")
