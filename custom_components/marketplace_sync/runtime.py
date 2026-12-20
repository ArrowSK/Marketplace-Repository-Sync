"""Offline-testable orchestration, one serialized runtime for all subscriptions."""
import asyncio
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import uuid4

from .discovery import DiscoveryError, RateLimited, scan
from .discovery_cache import CATALOGUE_ERRORS, DiscoveryCache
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
        self.request_cache = getattr(client, "request_cache", None)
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
        self._nonce = None
        self._active = None

    def publish(self, status):
        self.status = status
        self.changed()

    @property
    def armed(self):
        return (authorized(self.record, self.settings)
                and self.record.get("entry_id") == self.entry_id
                and isinstance(self.record.get("backend_scope"), str)
                and bool(self.record["backend_scope"])
                and isinstance(self._nonce, str)
                and self.record.get("nonce") == self._nonce
                and isinstance(self.record.get("publishers"), dict))

    async def load(self):
        if self.request_cache is not None:
            await self.request_cache.load()
        self.record = await self.consent_store.async_load()
        if hasattr(self.journal, "require_existing") and isinstance(self.record, dict) and self.record.get("journal_initialized") is True:
            self.journal.require_existing = True
        self._nonce = await self.journal.authorization_nonce()
        try:
            cached = await self.cache.load()
        except Blocked:
            self.status = Status(state="cache_invalid", cache_state="invalid")
            return
        if cached is not None:
            self.status = Status(state="cached" if cached.fresh else "cached_stale",
                                 error=cached.catalogue_error,
                                 discovered=cached.discovered, eligible=cached.eligible,
                                 review=cached.review, skipped=cached.skipped,
                                 last_scan=cached.refreshed_at,
                                 cache_state="current" if cached.fresh else "stale",
                                 cache_entries=len(cached.candidates), cache_bytes=cached.size)

    async def authorization_current(self):
        return self.armed and await self.journal.authorization_nonce() == self._nonce and self.armed

    async def authorize(self, user_id):
        async with self.lock:
            if self.closed or not user_id or await self.admin(user_id) is not True:
                raise Blocked("admin_required")
            # Backend readiness, warning and feeds must be checked before arming.
            try:
                backend = await self.backend_factory(user_id, (), self.settings)
                await backend.snapshot()
            except RateLimited as exc:
                if self.request_cache is not None:
                    self.request_cache.limited(exc)
                    await self.request_cache.save()
                self.publish(replace(self.status,state="rate_limited",error="github_rate_limit"))
                raise Blocked("github_rate_limit") from exc
            self.record = None
            self._nonce = None
            nonce = uuid4().hex
            await self.journal.set_authorization_nonce(nonce)
            record = {"nonce": nonce, "journal_initialized": True, "user_id": user_id, "fingerprint": self.settings.fingerprint,
                      "entry_id": self.entry_id, "backend_scope": backend.authorization_scope,
                      "publishers": dict(getattr(backend, "publisher_pins", {}))}
            await self.consent_store.async_save(record)
            self.record = record
            self._nonce = nonce
            if self.request_cache is not None:
                await self.request_cache.save()
            self.changed()

    async def revoke(self, user_id=None):
        if user_id is not None and await self.admin(user_id) is not True:
            raise Blocked("admin_required")
        # Invalidate before waiting; prevent future writes during a current scan.
        self.record = None
        self._nonce = None
        # Interrupt an in-flight scan rather than delaying durable revocation.
        # If native registration was in progress, the write-ahead hold survives.
        if self._active is not None and self._active is not asyncio.current_task():
            self._active.cancel()
        async with self.lock:
            self.record = None
            self._nonce = None
            try:
                await self.journal.set_authorization_nonce(None)
            finally:
                await self.consent_store.async_save({"journal_initialized": True})
                self.changed()

    async def run(self, *, write=False, user_id=None, target=None):
        async with self.lock:
            if self.closed:
                return self.status
            self._active = asyncio.current_task()
            try:
                if user_id is not None and await self.admin(user_id) is not True:
                    raise Blocked("admin_required")
                if target is not None:
                    if (not write or not user_id or not self.armed
                            or self.record.get("user_id") != user_id):
                        raise Blocked("registration_not_authorized")
                    if await self.repository_target(user_id,target[1]) != target:
                        raise Blocked("repository_selection_changed")
                if self.request_cache is not None:
                    self.request_cache.check()
                    self.request_cache.pending = False
                    self.request_cache.begin_scan()
                    self.request_cache.force_id = target[0] if target is not None else None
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
                if target is not None and not any((c.repository_id,c.full_name.casefold()) == (target[0],target[1].casefold()) for c in candidates):
                    raise Blocked("repository_no_longer_in_subscription")
                # A failed subscription raises before any registration.
                # Atomically replace the complete discovery snapshot before native writes.
                cached = await self.cache.replace(candidates)
                if self.request_cache is not None:
                    self.request_cache.finish_scan()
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
                    if write and (not await self.authorization_current() or self.record["backend_scope"] != backend.authorization_scope
                                  or self.record.get("publishers") != getattr(backend, "publisher_pins", {})):
                        self.record = None
                        self._nonce = None
                        await self.journal.set_authorization_nonce(None)
                        await self.consent_store.async_save({"journal_initialized": True})
                        raise Blocked("backend_reauthorization_required")
                    self.publish(replace(self.status, backend=backend.kind))
                    report = await Reconciler(backend, self.journal).run(candidates, register=write, target=target)
                    counts = Counter(o.status for o in report.outcomes)
                    backend_name = backend.kind
                    reasons = Counter(o.reason for o in report.outcomes if o.status == "review")
                    names = tuple(o.candidate.full_name for o in report.outcomes if o.status == "registered")
                    if names:
                        self.registered(names, backend_name)
                    state = "review_required" if report.halted else "complete"
                    if report.rate_limit is not None:
                        state = "rate_limited"
                        if self.request_cache is not None:
                            self.request_cache.limited(report.rate_limit)
                    outcomes = report.outcomes
                else:
                    if write:
                        raise Blocked("registration_not_authorized")
                    preview = plan(candidates, Snapshot((), frozenset(), frozenset(), CATEGORIES), {})
                    outcomes = preview
                    counts = Counter(o.status for o in preview)
                    state = "preview"
                    reasons = Counter(o.reason for o in preview if o.status == "review")
                await self.cache.save_results(outcomes)
                self.publish(Status(state=state, discovered=len({c.repository_id for c in candidates}),
                                    eligible=counts["ready"], registered=counts["registered"],
                                    existing=counts["existing"], review=counts["review"],
                                    skipped=counts["skipped"], deferred=counts["deferred"],
                                    last_scan=cached.refreshed_at, backend=backend_name,
                                    error="github_rate_limit" if state == "rate_limited" else None,
                                    review_reasons=tuple(sorted(reasons.items())),
                                    cache_state="current", cache_entries=len(cached.candidates),
                                    cache_bytes=cached.size))
            except TimeoutError:
                self.publish(replace(self.status, state="error", error="discovery_timeout"))
            except RateLimited as exc:
                if self.request_cache is not None:
                    self.request_cache.limited(exc)
                self.publish(replace(self.status, state="rate_limited", error="github_rate_limit"))
            except Blocked as exc:
                if self.status.state == "reconciling" and str(exc) in CATALOGUE_ERRORS:
                    try:
                        await self.cache.save_catalogue_error(str(exc))
                    except Blocked:
                        # Keep the original safety failure visible even if storage failed.
                        pass
                self.publish(replace(self.status, state="blocked", error=str(exc)))
            except Exception:
                # Do not expose HTTP bodies, tokens, user IDs or arbitrary exception text.
                self.publish(replace(self.status, state="error", error="scan_failed"))
            finally:
                if self.request_cache is not None:
                    self.request_cache.seen = None
                    self.request_cache.force_id = None
                    try:
                        await self.request_cache.save()
                    except Blocked:
                        self.publish(replace(self.status, state="error",error="request_cache_write_failed"))
                # Raw response caches are transient.
                if self.client is not None:
                    self.client.clear_cache()
                if self.catalogue_loader is not None:
                    self.catalogue_loader.clear_cache()
                self._active = None
            return self.status

    @property
    def retry_due(self):
        return (self.request_cache is not None and self.request_cache.pending
                and self.request_cache.retry_at <= self.request_cache.clock())

    async def repository_target(self, user_id, name):
        if self.closed or not user_id or await self.admin(user_id) is not True:
            raise Blocked("admin_required")
        cached = await self.cache.load()
        if cached is None:
            return None
        matches = {(c.repository_id,c.full_name) for c in cached.candidates
                   if c.full_name.casefold() == name.casefold()}
        return next(iter(matches)) if len(matches) == 1 else None

    async def repository_results(self, user_id, *, include_targets=False):
        if self.closed or not user_id or await self.admin(user_id) is not True:
            raise Blocked("admin_required")
        return await self.cache.results(include_targets=include_targets)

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
