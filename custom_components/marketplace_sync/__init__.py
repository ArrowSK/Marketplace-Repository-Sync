"""Native Home Assistant lifecycle for Marketplace Repository Sync."""
from datetime import timedelta


from .const import DOMAIN, PLATFORMS
from .discovery import GitHub, AiohttpTransport
from .journal import StoreJournal
from .registration import Blocked
from .runtime import Runtime
from .settings import parse_settings

# Pure modules are also imported by the standalone offline probe.
try:
    from homeassistant.helpers import config_validation as cv
except ModuleNotFoundError as exc:
    if exc.name != "homeassistant":
        raise
    cv = None

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN) if cv else None


async def async_setup(hass, config):
    """Register admin-only actions, including explicit user-context enforcement."""
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.core import SupportsResponse
    from homeassistant.helpers.service import async_register_admin_service
    from .schema import schema as vol
    from .ha_backend import admin
    async def handle(call):
        user_id = call.context.user_id
        if not user_id or call.context.parent_id or not await admin(hass, user_id):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="admin_required")
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if len(entries) != 1:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="not_configured")
        runtime = entries[0].runtime_data
        try:
            if call.service == "authorize":
                if call.data.get("confirm") is not True:
                    raise Blocked("explicit_confirmation_required")
                await runtime.authorize(user_id)
            elif call.service == "revoke":
                await runtime.revoke(user_id)
            elif call.service == "export_catalogue":
                return await runtime.export(user_id)
            elif call.service == "sync":
                status = await runtime.run(write=True, user_id=user_id)
                if status.state != "complete":
                    raise Blocked(status.error or status.state)
        except Blocked as exc:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="action_blocked",
                                     translation_placeholders={"reason": str(exc)}) from exc

    for service in ("authorize", "revoke", "sync", "export_catalogue"):
        schema = vol.Schema({vol.Required("confirm"): bool}) if service == "authorize" else vol.Schema({})
        async_register_admin_service(hass, DOMAIN, service, handle, schema=schema,
                                     supports_response=SupportsResponse.ONLY if service == "export_catalogue" else SupportsResponse.NONE)
    return True


async def async_setup_entry(hass, entry):
    from homeassistant.core import callback
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from homeassistant.helpers.dispatcher import async_dispatcher_send
    from homeassistant.helpers.event import async_track_time_interval
    from homeassistant.helpers.storage import Store
    from .ha_backend import admin, build_backend
    from .verified_store import VerifiedStore
    if len(hass.config_entries.async_entries(DOMAIN)) != 1:
        return False
    settings = parse_settings(dict(entry.data) | dict(entry.options))
    session = async_get_clientsession(hass)
    from .request_cache import RequestCache
    request_store = VerifiedStore(hass, Store(hass, 1, DOMAIN + ".requests", private=True, atomic_writes=True))
    github = GitHub(AiohttpTransport(session), settings.token or None,
                    request_cache=RequestCache(request_store, bool(settings.token)))
    # Global keys retain the history even if the integration is removed/re-added.
    journal = StoreJournal(VerifiedStore(hass, Store(hass, 1, DOMAIN + ".journal", private=True, atomic_writes=True)))
    consent = VerifiedStore(hass, Store(hass, 1, DOMAIN + ".consent", private=True, atomic_writes=True))
    discovery_store = VerifiedStore(hass, Store(hass, 1, DOMAIN + ".discovery", private=True, atomic_writes=True))

    async def check_admin(user_id):
        return await admin(hass, user_id)

    def current_settings():
        return parse_settings(dict(entry.data) | dict(entry.options))

    async def factory(user_id, candidates, settings):
        return await build_backend(hass, session, github, runtime, user_id, candidates, settings, current_settings)

    @callback
    def changed():
        async_dispatcher_send(hass, DOMAIN + "_" + entry.entry_id)

    @callback
    def registered(names, backend):
        hass.bus.async_fire(DOMAIN + "_registered", {"repositories": list(names),
                            "count": len(names), "backend": backend})

    runtime = Runtime(settings, github, journal, consent, factory, check_admin, changed,
                      entry_id=entry.entry_id, discovery_store=discovery_store, registered=registered)
    await runtime.load()
    await journal.load()
    entry.runtime_data = runtime

    async def update_listener(hass, entry):
        # Every options change invalidates authorization, including token changes.
        await runtime.revoke()
        await hass.config_entries.async_reload(entry.entry_id)

    async def scheduled(_now):
        if not runtime.lock.locked():
            await runtime.run(write=runtime.armed)

    async def retry(_now):
        if not runtime.lock.locked() and runtime.retry_due:
            await runtime.run(write=runtime.armed)

    entry.async_on_unload(entry.add_update_listener(update_listener))
    entry.async_on_unload(async_track_time_interval(hass, retry, timedelta(minutes=1)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_track_time_interval(hass, scheduled,
                                                   timedelta(hours=settings.interval_hours)))
    # First scan is deliberately manual or scheduled, not during HA startup.
    return True


async def async_unload_entry(hass, entry):
    await entry.runtime_data.close()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass, entry):
    from homeassistant.helpers.storage import Store
    from .verified_store import VerifiedStore
    from .journal import StoreJournal
    # Retain the journal, revoke its authorization nonce and keep the initialization marker.
    # Never touch any native-store repositories.
    await VerifiedStore(hass, Store(hass, 1, DOMAIN + ".requests", private=True, atomic_writes=True)).async_save({})
    await VerifiedStore(hass, Store(hass, 1, DOMAIN + ".discovery", private=True, atomic_writes=True)).async_save({})
    journal = StoreJournal(VerifiedStore(hass, Store(hass, 1, DOMAIN + ".journal", private=True, atomic_writes=True)))
    consent = VerifiedStore(hass, Store(hass, 1, DOMAIN + ".consent", private=True, atomic_writes=True))
    old = await consent.async_load()
    journal.require_existing = bool(old and old.get("journal_initialized") is True)
    try:
        await journal.set_authorization_nonce(None)
    finally:
        await consent.async_save({"journal_initialized": True})
