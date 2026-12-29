"""Capability-checked native manager adapters; dependency-injected for offline tests.

The future HA integration must supply authenticated administrator lookup, a
current manager resolver, a complete domain inventory and a critical-feed
reader. No additional administrator token or direct storage access is used.
"""
from __future__ import annotations

import inspect
import re
import time

from .safety_feed import SafetyFeeds
from .registration import Blocked, CATEGORIES, Entry, Snapshot, valid_name
# Marketplace's native catalogue explicitly allows hyphens in integration
# domains. Keep discovery's stricter new-candidate validation separate.
NATIVE_DOMAIN = re.compile(r"[a-z0-9_-]+")

# Minimum baselines, not upper bounds or release allowlists.
def supported_backend(kind, version):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[a-zA-Z0-9.+-]*)", str(version))
    if not match:
        return False
    baseline = {"marketplace": (2026, 11, 0), "hacs": (2, 0, 5)}.get(kind)
    return baseline is not None and tuple(map(int, match.groups())) >= baseline


def require_method(obj, name, *args, asynchronous=True, explicit=(), **kwargs):
    method = getattr(obj, name, None)
    if not callable(method) or inspect.iscoroutinefunction(method) != asynchronous:
        raise Blocked("backend_incompatible")
    try:
        signature = inspect.signature(method)
        signature.bind(*args, **kwargs)
        for name in explicit:
            parameter = signature.parameters.get(name)
            if parameter is None or parameter.kind not in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY
            ):
                raise TypeError("Required explicit keyword parameter missing")
    except (TypeError, ValueError) as exc:
        raise Blocked("backend_incompatible") from exc


def check_contract(manager, kind):
    """Read-only structural preflight; never probe by performing a write."""
    try:
        require_method(manager, "async_register_repository", repository_full_name="Owner/Repo",
                       category="integration", check=True,
                       explicit=("repository_full_name", "category", "check"))
        require_method(manager.data, "async_write")
        if type(manager.status.startup) is not bool or type(manager.system.disabled) is not bool:
            raise Blocked("backend_incompatible")
        for value in (manager.common.skip, manager.common.archived_repositories,
                      manager.common.ignored_repositories, manager.common.categories,
                      manager.repositories.list_all, manager.repositories.list_removed):
            if not isinstance(value, (list, tuple, set, frozenset)):
                raise Blocked("backend_incompatible")
        if not isinstance(manager.common.renamed_repositories, dict):
            raise Blocked("backend_incompatible")
        if kind == "marketplace":
            require_method(manager, "warning_accepted", "fixture", asynchronous=False)
            require_method(manager, "async_detect_categories", "Owner/Repo")
            if type(manager.github_connected) is not bool:
                raise Blocked("backend_incompatible")
            if not all(isinstance(v, (list, tuple, set, frozenset, dict))
                       for v in (manager.unreachable_feeds, manager.unreachable_categories)):
                raise Blocked("backend_incompatible")
        elif not hasattr(manager.configuration, "token") or not hasattr(manager, "githubapi"):
            raise Blocked("backend_incompatible")
    except (AttributeError, TypeError, ValueError) as exc:
        raise Blocked("backend_incompatible") from exc


class NativeBackend:
    def __init__(self, *, kind, version, manager, admin, user_id, consent,
                 domains, critical, identity):
        if kind not in {"marketplace", "hacs"}:
            raise ValueError("Unknown backend")
        self.kind = kind
        self.version = version
        self.manager = manager
        self.admin = admin
        self.user_id = user_id
        self.consent = consent
        self.domains = domains
        self.critical = critical
        self.identity = identity
        self._bound_manager = None
        self._proof = None
        self.authorization_scope = f"{kind}:contract-v1"

    async def _checked(self):
        if not supported_backend(self.kind, self.version):
            raise Blocked("backend_below_minimum")
        if not self.user_id or await self.admin(self.user_id) is not True:
            raise Blocked("admin_required")
        m = self.manager()
        if m is None:
            raise Blocked("backend_not_ready")
        check_contract(m, self.kind)
        if str(getattr(m, "stage", "")) != "running" or m.status.startup is not False:
            raise Blocked("backend_not_ready")
        if self._bound_manager is not None and m is not self._bound_manager:
            raise Blocked("backend_changed")
        if m.system.disabled is not False:
            raise Blocked("backend_disabled")
        if self.kind == "marketplace":
            if m.warning_accepted(self.user_id) is not True:
                raise Blocked("warning_not_accepted")
            if m.github_connected is not True:
                raise Blocked("github_not_connected")
            if "critical" in m.unreachable_feeds:
                raise Blocked("native_critical_feed_unavailable")
            if m.unreachable_categories or set(m.unreachable_feeds) - {"removed"}:
                raise Blocked("native_catalogue_unavailable")
            if "removed" in m.unreachable_feeds:
                # Core can flag a normal HTTP 304 as an outage. Require a fresh
                # independent inventory and corroborate every removal in Core.
                feeds = await self.critical()
                if not isinstance(feeds, SafetyFeeds) or not feeds.removed:
                    raise Blocked("native_removed_feed_unavailable")
                native = {r.repository.casefold() for r in m.repositories.list_removed
                          if valid_name(r.repository)}
                if not feeds.removed.issubset(native):
                    raise Blocked("native_removed_feed_unavailable")
        elif not m.configuration.token or m.githubapi is None:
            raise Blocked("github_not_connected")
        self._bound_manager = m
        return m

    async def _snapshot(self, m):
        feeds = await self.critical()
        critical = feeds.names if isinstance(feeds, SafetyFeeds) else feeds
        domain_inventory = await self.domains()
        if not isinstance(critical, (set, frozenset, list, tuple)) or not isinstance(domain_inventory, (set, frozenset, list, tuple)):
            raise Blocked("invalid_safety_inventory")
        if self.manager() is not m:
            raise Blocked("backend_changed")
        blocked = set(m.common.skip) | set(m.common.archived_repositories) | set(m.common.ignored_repositories)
        blocked.update(m.common.renamed_repositories)
        blocked.update(m.common.renamed_repositories.values())
        blocked.update(r.repository for r in m.repositories.list_removed)
        # Caller must return the complete current critical names or raise.
        blocked.update(critical)
        domains = frozenset(domain_inventory)
        if any(not isinstance(d, str) or not NATIVE_DOMAIN.fullmatch(d) for d in domains):
            raise Blocked("invalid_domain_inventory")
        if any(not valid_name(n) for n in blocked):
            raise Blocked("invalid_native_blocklist")
        rows = []
        for repo in m.repositories.list_all:
            d = repo.data
            if (not valid_name(d.full_name) or type(d.installed) is not bool
                    or not str(d.id).isdigit() or int(d.id) <= 0
                    or not isinstance(d.category, str)):
                raise Blocked("invalid_native_inventory")
            domain = d.domain or None
            if domain is not None and (not isinstance(domain, str) or not NATIVE_DOMAIN.fullmatch(domain)):
                raise Blocked("invalid_native_domain")
            rows.append(Entry(int(d.id), d.full_name, str(d.category), domain, d.installed))
        return Snapshot(tuple(rows), frozenset(blocked), domains,
                        frozenset(str(c) for c in m.common.categories) & CATEGORIES)

    async def snapshot(self):
        return await self._snapshot(await self._checked())

    async def _authorized(self, c, *, identity=True):
        m = await self._checked()
        if await self.consent(self.user_id, c) is not True:
            raise Blocked("subscription_not_authorized")
        # Must fetch current public GitHub metadata without using stale identity.
        if identity and await self.identity(c) is not True:
            raise Blocked("repository_identity_changed")
        if self.manager() is not m:
            raise Blocked("backend_changed")
        return m

    async def validate(self, c):
        self._proof = None
        m = await self._authorized(c, identity=False)
        if self.kind == "marketplace":
            detected = await m.async_detect_categories(c.full_name)
            if not isinstance(detected, list) or [str(x) for x in detected] != [c.category]:
                raise Blocked("native_category_mismatch")
        # HACS 2.0.5 lacks detection; async_register_repository(check=True)
        # performs native validation before native insertion.
        if await self._authorized(c) is not m:
            raise Blocked("backend_changed")
        self._proof = (c, time.monotonic())

    async def register(self, c):
        from .registration import plan
        proof, self._proof = self._proof, None
        if proof is None or proof[0] != c or time.monotonic()-proof[1] > 60:
            raise Blocked("identity_proof_expired")
        m = await self._authorized(c, identity=False)
        state = await self._snapshot(m)
        if plan((c,), state, {})[0].status != "ready":
            raise Blocked("native_state_changed")
        if await self._checked() is not m or await self.consent(self.user_id, c) is not True:
            raise Blocked("authorization_changed")
        if self.manager() is not m:
            raise Blocked("backend_changed")
        if time.monotonic()-proof[1] > 60:
            raise Blocked("identity_proof_expired")
        # No skip-list reset, no supplied repository ID, no check=False.
        errors = await m.async_register_repository(repository_full_name=c.full_name,
                                                   category=c.category, check=True)
        if errors:
            raise Blocked("native_validation_failed")

    async def persist(self):
        m = await self._checked()
        await m.data.async_write()
