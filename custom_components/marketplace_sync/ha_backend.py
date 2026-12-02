"""Home Assistant bindings for the capability-checked registration adapters."""
from pathlib import Path
import time

from homeassistant import components
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.loader import async_get_custom_components, async_get_integration
from homeassistant.core import CoreState

from .backends import NativeBackend, supported_backend, check_contract
from .discovery import GitHub, AiohttpTransport
from .safety_feed import fetch_safety_names
from .publishers import publisher_pins
from .catalogue import current_membership
from .registration import Blocked
from .settings import authorized


def select_manager(hass):
    entries = hass.config_entries.async_entries("marketplace")
    if entries or "marketplace" in hass.config.components:
        loaded = hass.config_entries.async_loaded_entries("marketplace")
        if len(loaded) != 1:
            raise Blocked("marketplace_not_ready")
        return "marketplace", loaded[0].runtime_data
    # Core versions with built-in Marketplace must not silently fall back.
    if tuple(int(x) for x in HA_VERSION.split(".")[:2]) >= (2026, 11):
        raise Blocked("marketplace_not_ready")
    manager = hass.data.get("hacs")
    if manager is None or len(hass.config_entries.async_loaded_entries("hacs")) != 1:
        raise Blocked("hacs_not_ready")
    return "hacs", manager


async def admin(hass, user_id):
    user = await hass.auth.async_get_user(user_id)
    return bool(user and user.is_active and user.is_admin and not user.system_generated)


def local_domains(core_dir, custom_dir):
    result = set()
    for base in (core_dir, custom_dir):
        if not base.exists():
            if base == core_dir:
                raise Blocked("core_inventory_unavailable")
            continue
        for child in base.iterdir():
            if child.is_dir() and (child / "manifest.json").is_file():
                result.add(child.name)
    return result


async def safety_names(kind, manager, session):
    # Shared canonical feed, independently fetched, without native filtering.
    return await fetch_safety_names(AiohttpTransport(session))


async def build_backend(hass, session, github, runtime, user_id, candidates, settings, current_settings):
    if hass.state != CoreState.running:
        raise Blocked("home_assistant_not_ready")
    kind, manager = select_manager(hass)
    version = HA_VERSION if kind == "marketplace" else str((await async_get_integration(hass, "hacs")).version)
    if not supported_backend(kind, version):
        raise Blocked("backend_below_minimum")
    check_contract(manager, kind)
    if not await admin(hass, user_id):
        raise Blocked("admin_required")
    if kind == "marketplace" and (not manager.warning_accepted(user_id) or not manager.github_connected):
        raise Blocked("marketplace_authorization_required")
    try:
        names = await safety_names(kind, manager, session)
    except (ImportError, AttributeError, TypeError) as exc:
        raise Blocked("backend_incompatible") from exc
    pins = await publisher_pins(GitHub(github.transport, settings.token or None, cache_entries=0, request_cache=github.request_cache), settings)
    fetched = time.monotonic()
    approved = frozenset(candidates)

    def resolve():
        if hass.state != CoreState.running:
            return None
        selected_kind, selected = select_manager(hass)
        return selected if selected_kind == kind and selected is manager else None

    async def domains():
        result = await hass.async_add_executor_job(
            local_domains, Path(components.__file__).parent, Path(hass.config.path("custom_components")))
        result.update(await async_get_custom_components(hass))
        result.update(e.domain for e in hass.config_entries.async_entries())
        result.update(c.split(".")[0] for c in hass.config.components)
        return result

    async def critical():
        if time.monotonic() - fetched > 600:
            raise Blocked("safety_feed_expired")
        return names

    async def consent(principal, candidate):
        return (not runtime.closed and candidate in approved and runtime.armed
                and authorized(runtime.record, settings)
                and current_settings() == settings
                and runtime.record["user_id"] == principal
                and runtime.record["backend_scope"] == backend.authorization_scope
                and runtime.record.get("publishers") == pins
                and await runtime.authorization_current())

    async def identity(candidate):
        # Uncached public metadata and manifests; compare the complete candidate.
        fresh = GitHub(github.transport, settings.token or None, cache_entries=0, request_cache=github.request_cache)
        if await publisher_pins(fresh, settings) != pins:
            raise Blocked("publisher_identity_changed")
        if runtime.catalogue_loader is not None:
            runtime.catalogue_loader.clear_cache()
        row = await fresh.get("/repos/" + candidate.full_name)
        if not isinstance(row, dict) or row.get("id") != candidate.repository_id:
            return False
        owner = candidate.full_name.split("/")[0].casefold()
        account_ids = {pins[f"{s.kind}:{owner}"] for s in settings.subscriptions
                       if s.owner.casefold() == owner}
        if account_ids and (not isinstance(row.get("owner"), dict)
                            or str(row["owner"].get("id")) not in account_ids):
            return False
        return await current_membership(fresh, runtime.catalogue_loader, settings, candidate, row)

    async def check_admin(principal):
        return await admin(hass, principal)

    backend = NativeBackend(kind=kind, version=version, manager=resolve, admin=check_admin,
                            user_id=user_id, consent=consent, domains=domains,
                            critical=critical, identity=identity)
    # Bind consent to store identity and adapter contract, not release numbers.
    entries = hass.config_entries.async_loaded_entries(kind)
    if len(entries) != 1:
        raise Blocked("backend_not_ready")
    backend.authorization_scope = f"{kind}:contract-v2:{entries[0].entry_id}"
    backend.publisher_pins = pins
    return backend
