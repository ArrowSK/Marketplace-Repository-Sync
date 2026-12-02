"""Offline-testable orchestration, one serialized runtime for all subscriptions."""
import asyncio
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime

from .discovery import DiscoveryError, RateLimited, scan
from .discovery_cache import DiscoveryCache
from .catalogue import CatalogueClient, scan_catalogues, export_catalogue
from .registration import Blocked, CATEGORIES, Reconciler, Snapshot, plan
from .settings import authorized

MAX_SCAN_ROWS = 10000
DISCOVERY_TIMEOUT = 1800


@dataclass(frozen=True)
class Status:
    state: str = "idle"
    discovered: int = 0
    eligible: int = 0
    registered: int = 0
    existing: int = 0
    review: int = 0
    skipped: int = 0
    deferred: int = 0
    last_scan: datetime | None = None
    backend: str = "none"
    error: str | None = None
    review_reasons: tuple[tuple[str, int], ...] = ()
    cache_state: str = "empty"
    cache_entries: int = 0
    cache_bytes: int = 0


class Runtime:
    def __init__(self, settings, client, journal, consent_store, backend_factory, admin,
                 changed, discover=scan, *, entry_id, discovery_store, registered=None, catalogue_loader=None, catalogue_scan=scan_catalogues):
        self.entry_id = entry_id
        self.settings = settings
        self.client = client
        self.journal = journal
        self.consent_store = consent_store
        self.backend_factory = backend_factory
        self.admin = admin
        self.changed = changed
        self.registered = registered or (lambda names, backend: None)
        self.discover = discover
        self.catalogue_loader = catalogue_loader or (CatalogueClient(client.transport) if settings.catalogues and client is not None else None)
        self.catalogue_scan = catalogue_scan
        self.cache = DiscoveryCache(discovery_store, entry_id, settings.fingerprint)
        self.lock = asyncio.Lock()
        self.status = Status()
        self.closed = False
        self.record = None
        self._active = None

    def publish(self, status):
        self.status = status
        self.changed()

    @property
    def armed(self):
        return (authorized(self.record, self.settings)
                and self.record.get("entry_id") == self.entry_id
                and isinstance(self.record.get("backend_scope"), str)
                and bool(self.record["backend_scope"]))

    async def load(self):
        self.record = await self.consent_store.async_load()
        try:
            cached = await self.cache.load()
        except Blocked:
            self.status = Status(state="cache_invalid", cache_state="invalid")
            return
        if cached is not None:
            self.status = Status(state="cached" if cached.fresh else "cached_stale",
                                 discovered=cached.discovered, eligible=cached.eligible,
                                 review=cached.review, skipped=cached.skipped,
                                 last_scan=cached.refreshed_at,
                                 cache_state="current" if cached.fresh else "stale",
                                 cache_entries=len(cached.candidates), cache_bytes=cached.size)

    async def authorize(self, user_id):
        async with self.lock:
            if self.closed or not user_id or await self.admin(user_id) is not True:
                raise Blocked("admin_required")
            # Backend readiness, warning and feeds must be checked before arming.
            backend = await self.backend_factory(user_id, (), self.settings)
            await backend.snapshot()
            record = {"user_id": user_id, "fingerprint": self.settings.fingerprint,
                      "entry_id": self.entry_id, "backend_scope": backend.authorization_scope}
            await self.consent_store.async_save(record)
            self.record = record
            self.changed()

    async def revoke(self, user_id=None):
        if user_id is not None and await self.admin(user_id) is not True:
            raise Blocked("admin_required")
        # Invalidate before waiting; prevent future writes during a current scan.
        self.record = None
        async with self.lock:
            self.record = None
            await self.consent_store.async_save({})
            self.changed()

    async def run(self, *, write=False, user_id=None):
        async with self.lock:
            if self.closed:
                return self.status
            self._active = asyncio.current_task()
            try:
                if user_id is not None and await self.admin(user_id) is not True:
                    raise Blocked("admin_required")
                await self.cache.begin()
                self.publish(replace(self.status, state="scanning", error=None,
                                     registered=0, deferred=0,
                                     cache_state="stale" if self.status.last_scan else "empty"))
                candidates = []
                async with asyncio.timeout(DISCOVERY_TIMEOUT):
                    for source in self.settings.subscriptions:
                        batch = await self.discover(self.client, source)
                        if len(candidates) + len(batch) > MAX_SCAN_ROWS:
                            raise Blocked("scan_repository_limit")
                        candidates.extend(batch)
                    if self.settings.catalogues:
                        batch = await self.catalogue_scan(self.client, self.catalogue_loader, self.settings)
                        if len(candidates) + len(batch) > MAX_SCAN_ROWS:
                            raise Blocked("scan_repository_limit")
                        candidates.extend(batch)
                # A failed subscription raises before any registration.
                # Atomically replace the complete discovery snapshot before native writes.
                cached = await self.cache.replace(candidates)
                self.publish(Status(state="reconciling", discovered=cached.discovered,
                                    eligible=cached.eligible, review=cached.review, skipped=cached.skipped,
                                    last_scan=cached.refreshed_at, cache_state="current",
                                    cache_entries=len(cached.candidates), cache_bytes=cached.size))
                principal = self.record.get("user_id") if self.armed else None
                if write and (not principal or await self.admin(principal) is not True):
                    raise Blocked("registration_not_authorized")
                if write and user_id is not None and user_id != principal:
                    raise Blocked("authorizing_admin_required")
                backend_name = "none"
                reasons = Counter()
                backend = None
                if principal and await self.admin(principal) is True:
                    try:
                        backend = await self.backend_factory(principal, tuple(candidates), self.settings)
                    except Blocked:
                        if write:
                            raise
                if backend is not None:
                    if write and (not self.armed or self.record["backend_scope"] != backend.authorization_scope):
                        self.record = None
                        await self.consent_store.async_save({})
                        raise Blocked("backend_reauthorization_required")
                    report = await Reconciler(backend, self.journal).run(candidates, register=write)
                    counts = Counter(o.status for o in report.outcomes)
                    backend_name = backend.kind
                    reasons = Counter(o.reason for o in report.outcomes if o.status == "review")
                    names = tuple(o.candidate.full_name for o in report.outcomes if o.status == "registered")
                    if names:
                        self.registered(names, backend_name)
                    state = "review_required" if report.halted else "complete"
                else:
                    if write:
                        raise Blocked("registration_not_authorized")
                    preview = plan(candidates, Snapshot((), frozenset(), frozenset(), CATEGORIES), {})
                    counts = Counter(o.status for o in preview)
                    state = "preview"
                    reasons = Counter(o.reason for o in preview if o.status == "review")
                self.publish(Status(state=state, discovered=len({c.repository_id for c in candidates}),
                                    eligible=counts["ready"], registered=counts["registered"],
                                    existing=counts["existing"], review=counts["review"],
                                    skipped=counts["skipped"], deferred=counts["deferred"],
                                    last_scan=cached.refreshed_at, backend=backend_name,
                                    review_reasons=tuple(sorted(reasons.items())),
                                    cache_state="current", cache_entries=len(cached.candidates),
                                    cache_bytes=cached.size))
            except TimeoutError:
                self.publish(replace(self.status, state="error", error="discovery_timeout"))
            except RateLimited:
                self.publish(replace(self.status, state="rate_limited", error="github_rate_limit"))
            except Blocked as exc:
                self.publish(replace(self.status, state="blocked", error=str(exc)))
            except Exception:
                # Do not expose HTTP bodies, tokens, user IDs or arbitrary exception text.
                self.publish(replace(self.status, state="error", error="scan_failed"))
            finally:
                # Request caches are transient, not the persistent discovery catalogue.
                if self.client is not None:
                    self.client.clear_cache()
                if self.catalogue_loader is not None:
                    self.catalogue_loader.clear_cache()
                self._active = None
            return self.status

    async def export(self, user_id):
        async with self.lock:
            if self.closed or not user_id or await self.admin(user_id) is not True:
                raise Blocked("admin_required")
            cached = await self.cache.load()
            if cached is None or not cached.fresh:
                raise Blocked("successful_scan_required")
            try:
                return export_catalogue(cached.candidates)
            except DiscoveryError as exc:
                raise Blocked(str(exc)) from exc

    async def close(self):
        self.closed = True
        if self._active is not None and self._active is not asyncio.current_task():
            self._active.cancel()
        async with self.lock:
            pass
