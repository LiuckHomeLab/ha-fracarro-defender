"""Costanti Fracarro Defender."""
import re

DOMAIN = "fracarro_defender"
# Allineata a manifest.json (verificato dai test): è la versione
# dell'integrazione esposta nel device registry e negli attributi.
VERSION = "0.5.1"
CONF_HOST = "host"
CONF_PORT = "port"
CONF_CODE = "code"
CONF_ARM_USERS = "arm_users"
CONF_DISARM_USERS = "disarm_users"
# Chi puo escludere/includere linee (stesso modello permessi arm/disarm).
CONF_EXCLUDE_USERS = "exclude_users"
# Eventi: cap e retention (giorni, 0 = nessuna scadenza) configurabili.
CONF_EVENTS_MAX = "events_max"
CONF_EVENTS_RETENTION_DAYS = "events_retention_days"
DEFAULT_EVENTS_MAX = 100
DEFAULT_EVENTS_RETENTION_DAYS = 90
# Come l'app iDefender: 60 eventi alla volta da s_mem_ev.
PANEL_EVENTS_DOWNLOAD = 60
# Servizio notify per le notifiche critiche: vuoto = nessuna notifica.
# Nessun default personale nel codice.
CONF_NOTIFY_SERVICE = "notify_service"
# Percorso dashboard da aprire al tocco/pulsante notifica critica
# (es. "/dashboard-casa"): vuoto = dashboard predefinita HA. Il
# parametro ?jarvis-alarm=<entity_id> viene aggiunto dall'integrazione
# con l'entity_id reale del pannello totale (derivato dal registry,
# nessun default personale nel codice).
CONF_NOTIFY_OPEN_PATH = "notify_open_path"
DEFAULT_NOTIFY_OPEN_PATH = "/lovelace/0"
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

    Accetta "notify.telefono" e "telefono"; vuoto = notifiche spente.
    """
    name = str(value or "").strip()
    if name.startswith("notify."):
        name = name[len("notify."):]
    if not name or not re.fullmatch(r"[a-z0-9_]+", name):
        return None
    return name


_UNREADABLE_RUN = re.compile(r"\?{2,}|\uFFFD+")


def clean_display_name(value, fallback=""):
    """Nome leggibile o fallback: mai sequenze di "?" non decodificate.

    La centrale puo restituire nomi come "????????" (campo nome non
    decodificato dal MOD-LAN): un nome senza caratteri alfanumerici,
    o con sole sequenze di "?" / caratteri di sostituzione, non e un
    nome e va sostituito dal fallback (es. "Linea 4") o omesso. Se
    resta una parte leggibile, si tiene quella senza i "????".
    Nessun nome viene inventato.
    """
    name = str(value or "").strip()
    if not name:
        return fallback
    cleaned = _UNREADABLE_RUN.sub(" ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -·|,;:")
    if not any(ch.isalnum() for ch in cleaned):
        return fallback
    return cleaned


def notify_open_uri(path, entity_id):
    """URI di apertura notifica: percorso + ?jarvis-alarm=<entity_id>.

    Percorso configurabile (vuoto/non valido = dashboard predefinita);
    se contiene gia jarvis-alarm= viene usato com'e. Solo percorsi
    interni HA (niente URL esterni o schemi).
    """
    uri = str(path or "").strip()
    if not uri.startswith("/") or uri.startswith("//") or " " in uri:
        uri = DEFAULT_NOTIFY_OPEN_PATH
    if "jarvis-alarm=" in uri:
        return uri
    separator = "&" if "?" in uri else "?"
    return f"{uri}{separator}jarvis-alarm={entity_id}"


_ACTION_KEYS = {
    "arm": CONF_ARM_USERS,
    "disarm": CONF_DISARM_USERS,
    "exclude": CONF_EXCLUDE_USERS,
}


def is_authorized(options, user_id, is_admin, action):
    """Permesso comando lato server (arm/disarm/esclusione linee).

    Liste esplicite nelle opzioni; se mai configurate, solo
    amministratori. Nessun utente (automazioni/API senza contesto) =
    no. Migrazione: opzioni salvate prima della 0.4.1 non hanno la
    lista esclusione: finche non vengono risalvate vale la lista
    disinserimento (escludere una linea indebolisce la protezione
    come disinserire), o gli amministratori se nemmeno quella esiste.
    """
    options = options or {}
    if not user_id:
        return False
    if action == "exclude" and CONF_EXCLUDE_USERS not in options:
        if CONF_DISARM_USERS in options:
            return user_id in (options.get(CONF_DISARM_USERS) or [])
        return bool(is_admin)
    if not any(key in options for key in _ACTION_KEYS.values()):
        return bool(is_admin)
    key = _ACTION_KEYS[action]
    return user_id in (options.get(key) or [])


def events_settings(options):
    """(cap, retention giorni) eventi dalle opzioni, con limiti sani."""
    options = options or {}
    try:
        max_count = int(options.get(CONF_EVENTS_MAX, DEFAULT_EVENTS_MAX))
    except (TypeError, ValueError):
        max_count = DEFAULT_EVENTS_MAX
    try:
        retention = int(options.get(
            CONF_EVENTS_RETENTION_DAYS, DEFAULT_EVENTS_RETENTION_DAYS))
    except (TypeError, ValueError):
        retention = DEFAULT_EVENTS_RETENTION_DAYS
    return max(10, min(max_count, 500)), max(0, min(retention, 3650))
