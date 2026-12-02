"""Version-scoped native manager adapters; dependency-injected for offline tests.

The future HA integration must supply authenticated administrator lookup, a
current manager resolver, a complete domain inventory and a critical-feed
reader. No additional administrator token or direct storage access is used.
"""
from __future__ import annotations

from .registration import Blocked, CATEGORIES, Entry, Snapshot, valid_name
from .discovery import DOMAIN

MARKETPLACE_TESTED_CONTRACT = "2026.11.0"
HACS_TESTED_CONTRACT = "2.0.5"
MARKETPLACE_VERSIONS = frozenset({"2026.11.0", "2026.11.1", "2026.11.2", "2026.11.3"})
HACS_CORE_VERSIONS = frozenset({"2026.8.0"})


def supported_backend(kind, version):
    return (version in MARKETPLACE_VERSIONS if kind == "marketplace"
            else kind == "hacs" and version == HACS_TESTED_CONTRACT)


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
        self.authorization_scope = f"{kind}:{version}"

    async def _checked(self):
        if not supported_backend(self.kind, self.version):
            raise Blocked("unsupported_backend_version")
        if not self.user_id or await self.admin(self.user_id) is not True:
            raise Blocked("admin_required")
        m = self.manager()
        if m is None or str(m.stage) != "running" or m.status.startup is not False:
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
            if m.unreachable_feeds or m.unreachable_categories:
                raise Blocked("native_catalogue_unavailable")
        elif not m.configuration.token or m.githubapi is None:
            raise Blocked("github_not_connected")
        self._bound_manager = m
        return m

    async def _snapshot(self, m):
        critical = await self.critical()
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
        if any(not isinstance(d, str) or not DOMAIN.fullmatch(d) for d in domains):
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
            if domain is not None and (not isinstance(domain, str) or not DOMAIN.fullmatch(domain)):
                raise Blocked("invalid_native_domain")
            rows.append(Entry(int(d.id), d.full_name, str(d.category), domain, d.installed))
        return Snapshot(tuple(rows), frozenset(blocked), domains,
                        frozenset(str(c) for c in m.common.categories) & CATEGORIES)

    async def snapshot(self):
        return await self._snapshot(await self._checked())

    async def _authorized(self, c):
        m = await self._checked()
        if await self.consent(self.user_id, c) is not True:
            raise Blocked("subscription_not_authorized")
        # Must fetch current public GitHub metadata without using stale identity.
        if await self.identity(c) is not True:
            raise Blocked("repository_identity_changed")
        if self.manager() is not m:
            raise Blocked("backend_changed")
        return m

    async def validate(self, c):
        m = await self._authorized(c)
        if self.kind == "marketplace":
            detected = await m.async_detect_categories(c.full_name)
            if not isinstance(detected, list) or [str(x) for x in detected] != [c.category]:
                raise Blocked("native_category_mismatch")
        # HACS 2.0.5 lacks detection; async_register_repository(check=True)
        # performs native validation before native insertion.

    async def register(self, c):
        from .registration import plan
        m = await self._authorized(c)
        state = await self._snapshot(m)
        if plan((c,), state, {})[0].status != "ready":
            raise Blocked("native_state_changed")
        if await self._checked() is not m or await self.consent(self.user_id, c) is not True:
            raise Blocked("authorization_changed")
        if self.manager() is not m:
            raise Blocked("backend_changed")
        # No skip-list reset, no supplied repository ID, no check=False.
        errors = await m.async_register_repository(repository_full_name=c.full_name,
                                                   category=c.category, check=True)
        if errors:
            raise Blocked("native_validation_failed")

    async def persist(self):
        m = await self._checked()
        await m.data.async_write()
