"""Offline-testable orchestration, one serialized runtime for all subscriptions."""
import asyncio
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

from .discovery import DiscoveryError, RateLimited, scan
from .catalogue import CatalogueClient, scan_catalogues, export_catalogue
from .registration import Blocked, CATEGORIES, Reconciler, Snapshot, plan
from .settings import authorized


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


class Runtime:
    def __init__(self, settings, client, journal, consent_store, backend_factory, admin,
                 changed, discover=scan, *, entry_id, registered=None, catalogue_loader=None, catalogue_scan=scan_catalogues):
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
        self._export_candidates = None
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
                and self.record.get("entry_id") == self.entry_id)

    async def load(self):
        self.record = await self.consent_store.async_load()

    async def authorize(self, user_id):
        async with self.lock:
            if self.closed or not user_id or await self.admin(user_id) is not True:
                raise Blocked("admin_required")
            # Backend readiness, warning and feeds must be checked before arming.
            backend = await self.backend_factory(user_id, (), self.settings)
            await backend.snapshot()
            record = {"user_id": user_id, "fingerprint": self.settings.fingerprint,
                      "entry_id": self.entry_id}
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
                self._export_candidates = None
                self.publish(Status(state="scanning", last_scan=self.status.last_scan))
                candidates = []
                for source in self.settings.subscriptions:
                    candidates.extend(await self.discover(self.client, source))
                if self.settings.catalogues:
                    candidates.extend(await self.catalogue_scan(self.client, self.catalogue_loader, self.settings))
                # A failed subscription raises before any registration.
                principal = self.record.get("user_id") if self.armed else None
                if write and (not principal or await self.admin(principal) is not True):
                    raise Blocked("registration_not_authorized")
                if write and user_id is not None and user_id != principal:
                    raise Blocked("authorizing_admin_required")
                backend_name = "none"
                reasons = Counter()
                if principal and await self.admin(principal) is True:
                    backend = await self.backend_factory(principal, tuple(candidates), self.settings)
                    report = await Reconciler(backend, self.journal).run(candidates, register=write)
                    counts = Counter(o.status for o in report.outcomes)
                    backend_name = backend.kind
                    reasons = Counter(o.reason for o in report.outcomes if o.status == "review")
                    names = tuple(o.candidate.full_name for o in report.outcomes if o.status == "registered")
                    if names:
                        self.registered(names, backend_name)
                    state = "review_required" if report.halted else "complete"
                else:
                    preview = plan(candidates, Snapshot((), frozenset(), frozenset(), CATEGORIES), {})
                    counts = Counter(o.status for o in preview)
                    state = "preview"
                    reasons = Counter(o.reason for o in preview if o.status == "review")
                self._export_candidates = tuple(candidates)
                self.publish(Status(state=state, discovered=len({c.repository_id for c in candidates}),
                                    eligible=counts["ready"], registered=counts["registered"],
                                    existing=counts["existing"], review=counts["review"],
                                    skipped=counts["skipped"], deferred=counts["deferred"],
                                    last_scan=datetime.now(timezone.utc), backend=backend_name,
                                    review_reasons=tuple(sorted(reasons.items()))))
            except RateLimited:
                self.publish(Status(state="rate_limited", error="github_rate_limit",
                                    last_scan=self.status.last_scan))
            except Blocked as exc:
                self.publish(Status(state="blocked", error=str(exc), last_scan=self.status.last_scan))
            except Exception:
                # Do not expose HTTP bodies, tokens, user IDs or arbitrary exception text.
                self.publish(Status(state="error", error="scan_failed", last_scan=self.status.last_scan))
            finally:
                self._active = None
            return self.status

    async def export(self, user_id):
        async with self.lock:
            if self.closed or not user_id or await self.admin(user_id) is not True:
                raise Blocked("admin_required")
            if self._export_candidates is None:
                raise Blocked("successful_scan_required")
            try:
                return export_catalogue(self._export_candidates)
            except DiscoveryError as exc:
                raise Blocked(str(exc)) from exc

    async def close(self):
        self.closed = True
        if self._active is not None and self._active is not asyncio.current_task():
            self._active.cancel()
        async with self.lock:
            pass
