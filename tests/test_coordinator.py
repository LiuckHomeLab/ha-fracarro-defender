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
module("homeassistant.core", HomeAssistant=object)
module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
module("homeassistant.helpers")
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
    async def async_call(self, *args, **kwargs):
        pass


class FakeHass:
    auth = FakeAuth()
    services = FakeServices()

    def async_create_task(self, coro):
        return asyncio.ensure_future(coro)


class FakeClient:
    def __init__(self):
        self.calls = []
        self.memory_error = False

    async def async_command(self, armed, partition=None):
        self.calls.append(("command", armed, partition))

    async def async_set_line_exclusion(self, number, excluded):
        self.calls.append(("exclude", number, excluded))

    async def async_get_memory_events(self, count=60):
        if self.memory_error:
            raise DefenderError("non supportato")
        return [{"timestamp": "2026-12-18T09:20:00", "label": "Allarme linea",
                 "source": "panel", "number": 1}]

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
        partitions=[types.SimpleNamespace(number=1, armed=False),
                    types.SimpleNamespace(number=2, armed=True)],
        lines=[types.SimpleNamespace(number=5, excluded=False)],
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


asyncio.run(main())
print("coordinator permissions/lockout/events ok")
