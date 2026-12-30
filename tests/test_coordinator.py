"""Test offline coordinator con stub Home Assistant (nessuna centrale)."""
import asyncio
import pathlib
import sys
import types
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "custom_components"))
try:
    import aiohttp  # noqa: F401
except ImportError:
    stub = types.ModuleType("aiohttp")
    stub.ClientTimeout = lambda total=None: total
    stub.ClientError = Exception
    sys.modules["aiohttp"] = stub

# --- stub homeassistant ---------------------------------------------
ha = types.ModuleType("homeassistant")
ha.__path__ = []
sys.modules["homeassistant"] = ha


def module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__path__ = []
    for key, value in attrs.items():
        setattr(mod, key, value)
    sys.modules[name] = mod
    return mod


class HomeAssistantError(Exception):
    pass


class UpdateFailed(Exception):
    pass


class DataUpdateCoordinator:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, logger, name=None, update_interval=None):
        self.hass = hass
        self.data = None
        self.last_update_success = True

    async def async_refresh(self):
        pass

    def async_update_listeners(self):
        pass


class Store:
    saved = None

    def __init__(self, hass, version, key):
        self.key = key

    async def async_load(self):
        return Store.saved

    def async_delay_save(self, data_func, delay):
        Store.saved = data_func()


dt_util = types.SimpleNamespace(
    now=lambda: datetime.now(timezone.utc),
    parse_datetime=lambda value: datetime.fromisoformat(value),
    as_local=lambda value: value,
    DEFAULT_TIME_ZONE=timezone.utc,
)
module("homeassistant.config_entries", ConfigEntry=object)
def _callback(func):
    func._hass_callback = True
    return func


module("homeassistant.core", HomeAssistant=object, callback=_callback)
module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
module("homeassistant.helpers")
class FakeRegistry:
    def async_get_entity_id(self, domain, platform, unique_id):
        assert (domain, platform) == ("alarm_control_panel",
                                      "fracarro_defender")
        assert unique_id == "entry1_allarme", unique_id
        # Entity rinominata dall'utente: l'URI deve seguire il registry.
        return "alarm_control_panel.allarme_casa"


module("homeassistant.helpers.entity_registry",
       async_get=lambda hass: FakeRegistry())
module("homeassistant.helpers.aiohttp_client",
       async_get_clientsession=lambda hass: object())
module("homeassistant.helpers.storage", Store=Store)
module("homeassistant.helpers.update_coordinator",
       DataUpdateCoordinator=DataUpdateCoordinator, UpdateFailed=UpdateFailed)
module("homeassistant.util", dt=dt_util)
module("homeassistant.util.dt", **vars(dt_util))

pkg = types.ModuleType("fracarro_defender")
pkg.__path__ = [str(ROOT / "custom_components/fracarro_defender")]
sys.modules["fracarro_defender"] = pkg

from fracarro_defender.api import DefenderError  # noqa: E402
from fracarro_defender.coordinator import DefenderCoordinator  # noqa: E402


class FakeAuth:
    async def async_get_user(self, user_id):
        return types.SimpleNamespace(is_admin=user_id == "admin")


class FakeServices:
    def __init__(self):
        self.calls = []

    async def async_call(self, *args, **kwargs):
        self.calls.append((args, kwargs))


class FakeHass:
    def __init__(self):
        self.auth = FakeAuth()
        self.services = FakeServices()
        self.data = {}

    def async_create_task(self, coro):
        return asyncio.ensure_future(coro)


class FakeClient:
    def __init__(self):
        self.calls = []
        self.memory_error = False
        self.memory_events = None
        self.invalidated = 0

    async def async_command(self, armed, partition=None):
        self.calls.append(("command", armed, partition))

    async def async_set_line_exclusion(self, number, excluded):
        self.calls.append(("exclude", number, excluded))

    async def async_get_memory_events(self, count=60, known_names=None):
        if self.memory_error:
            raise DefenderError("non supportato")
        if self.memory_events is not None:
            return self.memory_events
        return [{"timestamp": "2026-12-18T09:20:00", "label": "Allarme linea",
                 "source": "panel", "number": 1}]

    def invalidate_session(self):
        self.invalidated += 1

    def prefer_panel_state(self):
        pass

    def prefer_line_state(self):
        pass


def make_coordinator(options):
    entry = types.SimpleNamespace(
        entry_id="entry1", options=options,
        data={"host": "192.0.2.1", "port": 50080, "code": "1234"})
    coordinator = DefenderCoordinator(FakeHass(), entry)
    coordinator.client = FakeClient()
    coordinator.data = types.SimpleNamespace(
        partitions=[types.SimpleNamespace(number=1, armed=False, name="Casa"),
                    types.SimpleNamespace(number=2, armed=True, name="Notte")],
        lines=[types.SimpleNamespace(number=5, excluded=False, name="Garage")],
        outputs=[],
        armed=False)
    return coordinator


async def expect_error(coro, fragment):
    try:
        await coro
    except HomeAssistantError as err:
        assert fragment in str(err), err
        return
    raise AssertionError(f"atteso errore {fragment!r}")


async def main():
    opts = {"arm_users": ["a"], "disarm_users": ["d"],
            "exclude_users": ["e"]}
    coord = make_coordinator(opts)
    # Permessi separati lato server, anche con codice giusto.
    await expect_error(coord.async_set_line_exclusion(5, True, "1234", "d"),
                       "non autorizzato")
    await expect_error(coord.async_command(True, "1234", "e", partition=1),
                       "non autorizzato")
    await expect_error(coord.async_command(True, "1234", None, partition=1),
                       "non autorizzato")
    assert coord.client.calls == []
    # Linea/partizione ignote: nessun comando alla centrale.
    await expect_error(coord.async_set_line_exclusion(99, True, "1234", "e"),
                       "non nota")
    await expect_error(coord.async_command(True, "1234", "a", partition=99),
                       "non nota")
    assert coord.client.calls == []
    # Esclusione/inclusione e parziale autorizzati con codice.
    await coord.async_set_line_exclusion(5, True, "1234", "e")
    await coord.async_set_line_exclusion(5, False, "1234", "e")
    await coord.async_command(True, "1234", "a", partition=1)
    await coord.async_command(False, "1234", "d", partition=2)
    assert coord.client.calls == [("exclude", 5, True), ("exclude", 5, False),
                                  ("command", True, 1),
                                  ("command", False, 2)], coord.client.calls
    # Lockout condiviso: 5 codici errati (misti arm/esclusione) bloccano
    # anche il codice giusto, per ogni azione.
    coord = make_coordinator(opts)
    for _ in range(3):
        await expect_error(coord.async_command(True, "9999", "a"),
                           "Codice allarme errato")
    for _ in range(2):
        await expect_error(
            coord.async_set_line_exclusion(5, True, "9999", "e"),
            "Codice allarme errato")
    await expect_error(coord.async_command(True, "1234", "a"),
                       "Troppi tentativi")
    await expect_error(coord.async_set_line_exclusion(5, True, "1234", "e"),
                       "Troppi tentativi")
    assert coord.client.calls == []
    # Memoria eventi: successo popola panel_events; errore dichiarato
    # e gli osservati restano la sorgente di ripiego.
    coord = make_coordinator(opts)
    coord.events = [{"timestamp": "2026-12-18T08:00:00+00:00",
                     "label": "osservato", "source": "observed"}]
    await coord._async_fetch_panel_events()
    assert coord.panel_events and coord.panel_events_error is None
    assert coord.panel_events[0]["timestamp"].endswith("+00:00")
    coord.client.memory_error = True
    await coord._async_fetch_panel_events()
    assert coord.panel_events_error == "non supportato"
    assert coord.events[0]["label"] == "osservato"
    # Regressione telecomando fisico 26-30/12/2026: memoria eventi con
    # disinserimento totale recente ma stato letto ancora armato ->
    # nuova sessione MOD-LAN e rilettura, una sola volta per evento.
    coord = make_coordinator(opts)
    coord.data = types.SimpleNamespace(
        partitions=[], lines=[], outputs=[], armed=True,
        partially_armed=False, panel_known=True)
    refreshes = []
    async def fake_refresh():
        refreshes.append(True)
    coord.async_refresh = fake_refresh
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    coord.client.memory_events = [{
        "timestamp": now, "label": "Disinserimento totale",
        "code": "EVP_DISINSERITE", "source": "panel", "number": 1}]
    await coord._async_fetch_panel_events()
    assert coord.client.invalidated == 1 and refreshes == [True]
    await coord._async_fetch_panel_events()
    assert coord.client.invalidated == 1 and refreshes == [True]
    # Store: caricamento sanificato e cap applicato.
    Store.saved = {"events": [
        {"timestamp": "2026-12-18T08:00:00+00:00", "label": "ok",
         "code": "mai"},
        {"label": "malformato"}]}
    coord = make_coordinator({**opts, "events_max": 10,
                              "events_retention_days": 0})
    await coord.async_load_events()
    assert len(coord.events) == 1 and "code" not in coord.events[0]
    # Permessi esposti per la card.
    perms = make_coordinator(opts).permissions
    assert perms["exclude_users"] == ["e"]
    assert perms["exclude_fallback_disarm"] is False
    assert make_coordinator({"disarm_users": ["d"]}).permissions[
        "exclude_fallback_disarm"] is True
    # Notifica critica: payload completo inviato al servizio configurato,
    # URI dal percorso opzioni + entity_id dal registry (rinominata).
    # Nessuna chiamata a centrale/uscite: solo transizioni finte.
    coord = make_coordinator({**opts, "notify_service": "notify.famiglia",
                              "notify_open_path": "/dashboard-casa"})
    panel = dict(panel_section_seen=True, panel_known=True,
                 line_section_seen=True, alarm=False, faults={},
                 partitions=[], lines=[])
    coord._process_transitions(types.SimpleNamespace(**panel))  # baseline
    assert coord.hass.services.calls == []
    coord._process_transitions(types.SimpleNamespace(
        **{**panel, "alarm": True,
           "lines": [types.SimpleNamespace(number=4, alarm=True,
                                           name="Ingresso")]}))
    await asyncio.sleep(0)
    assert len(coord.hass.services.calls) == 1, coord.hass.services.calls
    args, kwargs = coord.hass.services.calls[0]
    assert args[:2] == ("notify", "famiglia") and kwargs["blocking"]
    payload = args[2]
    uri = ("/dashboard-casa?jarvis-alarm="
           "alarm_control_panel.allarme_casa")
    assert payload["title"] == "🚨 Allarme scattato", payload
    assert "Linee in allarme: Ingresso." in payload["message"], payload
    assert payload["data"]["channel"] == "Allarme"
    assert payload["data"]["importance"] == "high"
    assert payload["data"]["priority"] == "high"
    assert payload["data"]["ttl"] == 0
    assert payload["data"]["tag"] == "fracarro-allarme-scattato"
    assert payload["data"]["clickAction"] == uri
    assert payload["data"]["actions"] == [
        {"action": "URI", "title": "🔓 APRI ALLARME", "uri": uri}]
    # Toggle spento per il tipo: nessuna notifica.
    coord = make_coordinator({**opts, "notify_service": "famiglia",
                              "notify_tamper": False})
    coord._process_transitions(types.SimpleNamespace(**panel))
    coord._process_transitions(types.SimpleNamespace(
        **{**panel, "faults": {"tamper": True}}))
    await asyncio.sleep(0)
    assert coord.hass.services.calls == []
    # Servizio vuoto: nessuna notifica anche su transizione reale.
    coord = make_coordinator(opts)
    coord._process_transitions(types.SimpleNamespace(**panel))
    coord._process_transitions(types.SimpleNamespace(
        **{**panel, "faults": {"fault": True}}))
    await asyncio.sleep(0)
    assert coord.hass.services.calls == []


    # Impronta Habix Confirm: permessi lato server, esecuzione solo
    # dopo conferma, codice mai nella sfida, monouso.
    coord = make_coordinator(opts)
    await expect_error(coord.async_fingerprint_start(False, "d"),
                       "Habix Confirm non installata")
    challenges = []
    class FakeConfirm:
        def create_challenge(self, **kw):
            challenges.append(kw)
            return {"challenge_id": "ch1"} if kw["user_id"] == "d" else None
    coord.hass.data["habix_confirm"] = FakeConfirm()
    await expect_error(coord.async_fingerprint_start(False, "a"),
                       "non autorizzato")
    started = await coord.async_fingerprint_start(False, "d", partition=2)
    assert started["challenge_id"] == "ch1"
    assert challenges[-1]["action_id"] == "fracarro_defender.disarm"
    assert "1234" not in str(challenges[-1])
    ref = started["ref"]
    assert (await coord.async_fingerprint_result("d", ref))["state"] == "pending"
    event = types.SimpleNamespace(
        event_type="habix_confirm_confirmed",
        data={"action_id": "fracarro_defender.disarm", "user_id": "d",
              "data": {"ref": ref, "entry_id": "entry1", "partition": 2}})
    # Il listener deve essere @callback: senza, HA lo esegue in un
    # thread executor e async_create_task viene rifiutato.
    assert getattr(DefenderCoordinator._on_confirm_event,
                   "_hass_callback", False)
    coord._on_confirm_event(event)
    coord._on_confirm_event(event)  # replay: ignorato
    for _ in range(100):
        if coord._fingerprint_pending.get(ref, {}).get("state") == "done":
            break
        await asyncio.sleep(0.1)
    assert coord.client.calls == [("command", False, 2)], coord.client.calls
    assert (await coord.async_fingerprint_result("d", ref))["state"] == "done"
    # Rifiuto: nessun comando.
    coord.client.calls.clear()
    started = await coord.async_fingerprint_start(False, "d", partition=2)
    coord._on_confirm_event(types.SimpleNamespace(
        event_type="habix_confirm_denied",
        data={"action_id": "fracarro_defender.disarm", "user_id": "d",
              "data": {"ref": started["ref"], "entry_id": "entry1"}}))
    await asyncio.sleep(0.05)
    assert coord.client.calls == []
    assert (await coord.async_fingerprint_result(
        "d", started["ref"]))["state"] == "denied"

    # async_confirmed_command (Habix Shortcuts): codice custodito in
    # HA dopo conferma impronta già verificata dal chiamante, ma
    # permessi arm/disarm riverificati: niente bypass per chi non ha
    # il permesso dell'azione, niente utente = niente comando.
    coord = make_coordinator(opts)
    await coord.async_confirmed_command(False, "d", partition=2)
    await coord.async_confirmed_command(True, "a", partition=1)
    assert coord.client.calls == [("command", False, 2),
                                  ("command", True, 1)], coord.client.calls
    await expect_error(coord.async_confirmed_command(True, "d"),
                       "non autorizzato")
    await expect_error(coord.async_confirmed_command(False, "a"),
                       "non autorizzato")
    await expect_error(coord.async_confirmed_command(False, None),
                       "non autorizzato")
    await expect_error(
        coord.async_confirmed_command(False, "d", partition=99),
        "non nota")
    assert coord.client.calls == [("command", False, 2),
                                  ("command", True, 1)], coord.client.calls


asyncio.run(main())
print("coordinator permissions/lockout/events ok")
