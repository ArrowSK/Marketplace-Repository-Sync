"""Registration-only reconciliation. No Home Assistant imports or credentials."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from typing import Protocol

from .discovery import Candidate, DOMAIN, NAME, OWNER, RateLimited

CATEGORIES = frozenset({"integration", "plugin", "theme", "template"})


class Blocked(Exception):
    """Known refusal; no mutation should follow."""


@dataclass(frozen=True)
class Entry:
    repository_id: int
    full_name: str
    category: str
    domain: str | None
    installed: bool


@dataclass(frozen=True)
class Snapshot:
    entries: tuple[Entry, ...]
    blocked_names: frozenset[str]
    blocked_domains: frozenset[str]
    categories: frozenset[str]


@dataclass(frozen=True)
class Outcome:
    candidate: Candidate
    status: str
    reason: str


@dataclass(frozen=True)
class Report:
    outcomes: tuple[Outcome, ...]
    halted: bool = False
    rate_limit: RateLimited | None = None


class Backend(Protocol):
    async def snapshot(self) -> Snapshot: ...
    async def validate(self, candidate: Candidate) -> None: ...
    async def register(self, candidate: Candidate) -> None: ...
    async def persist(self) -> None: ...


# The integration layer must implement durable storage (HA Store) for this journal.
# Keys are stable GitHub IDs, not repository names.
class Journal(Protocol):
    async def load(self) -> dict[int, str]: ...
    async def save(self, values: dict[int, str]) -> None: ...


class MemoryJournal:
    """For tests only. Never use as the production write journal."""

    def __init__(self):
        self.values: dict[int, str] = {}
        self.nonce = None

    async def authorization_nonce(self):
        return self.nonce

    async def set_authorization_nonce(self, nonce):
        self.nonce = nonce

    async def load(self):
        return dict(self.values)

    async def save(self, values):
        self.values = dict(values)


def valid_name(value):
    if not isinstance(value, str):
        return False
    parts = value.split("/")
    return (len(parts) == 2 and bool(OWNER.fullmatch(parts[0]))
            and len(parts[1]) <= 100 and bool(NAME.fullmatch(parts[1])) and parts[1] not in {".", ".."})


def valid_candidate(c):
    return (type(c.repository_id) is int and 0 < c.repository_id < 10**24
            and valid_name(c.full_name) and c.category in CATEGORIES
            and (c.category != "integration" or
                 isinstance(c.domain, str) and bool(DOMAIN.fullmatch(c.domain))))


def plan(candidates, state: Snapshot, journal: dict[int, str]):
    """Conservative merge across subscriptions. Does not mutate any state."""
    candidates = tuple(candidates)
    ids = defaultdict(list)
    names = defaultdict(set)
    domains = defaultdict(set)
    for c in candidates:
        if c.status in {"candidate", "review"} and valid_name(c.full_name):
            ids[c.repository_id].append(c)
            names[c.full_name.casefold()].add(c.repository_id)
            if c.domain:
                domains[c.domain].add(c.repository_id)
    known_ids = defaultdict(list)
    known_names = defaultdict(list)
    for e in state.entries:
        known_ids[e.repository_id].append(e)
        known_names[e.full_name.casefold()].append(e)
    known_domains = {e.domain for e in state.entries if e.domain}
    blocked = {name.casefold() for name in state.blocked_names}
    seen = set()
    outcomes = []
    for c in candidates:
        def emit(status, reason):
            outcomes.append(Outcome(c, status, reason))
        if c.status != "candidate":
            emit(c.status, c.reason)
            continue
        if not valid_candidate(c):
            emit("review", "invalid_candidate")
            continue
        key = (c.repository_id, c.full_name.casefold(), c.category, c.domain)
        if key in seen:
            continue
        seen.add(key)
        variants = {(x.full_name.casefold(), x.category, x.domain, x.status)
                    for x in ids[c.repository_id]}
        if len(variants) > 1 or len(names[c.full_name.casefold()]) > 1:
            emit("review", "subscription_identity_conflict")
            continue
        matches = known_ids[c.repository_id]
        same_name = known_names[c.full_name.casefold()]
        if any(e.repository_id != c.repository_id for e in same_name) or len(matches) > 1:
            emit("review", "catalogue_identity_conflict")
            continue
        if matches:
            e = matches[0]
            if e.category != c.category or (c.domain and e.domain != c.domain):
                emit("review", "existing_category_or_domain_mismatch")
            elif journal.get(c.repository_id) == "pending":
                emit("review", "previous_write_uncertain")
            else:
                emit("existing", "registered_id" if e.full_name.casefold() == c.full_name.casefold()
                     else "renamed_repository_id")
            continue
        if c.repository_id in journal:
            emit("review", "previous_write_uncertain" if journal[c.repository_id] == "pending"
                 else "previously_registered_now_missing")
        elif c.full_name.casefold() in blocked:
            emit("skipped", "native_blocked_repository")
        elif c.category not in state.categories:
            emit("review", "unsupported_category")
        elif c.domain and (c.domain in state.blocked_domains or len(domains[c.domain]) > 1
                           or c.domain in known_domains):
            emit("review", "domain_conflict")
        else:
            emit("ready", "native_validation_required")
    return tuple(outcomes)


class Reconciler:
    """Serialize scans; save a write-ahead hold before every native mutation."""

    def __init__(self, backend: Backend, journal: Journal, *, max_writes: int = 20):
        if not 1 <= max_writes <= 100:
            raise ValueError("Invalid write bound")
        self.backend = backend
        self.journal = journal
        self.max_writes = max_writes
        self._lock = asyncio.Lock()

    async def run(self, candidates, *, register=False, target=None) -> Report:
        async with self._lock:
            candidates = tuple(candidates)
            journal = await self.journal.load()
            if any(type(k) is not int or k <= 0 or v not in {"pending", "registered"}
                   for k, v in journal.items()):
                raise Blocked("invalid_journal")
            initial = plan(candidates, await self.backend.snapshot(), journal)
            if not register:
                return Report(initial)
            results = []
            writes = 0
            halted = False
            rate_limit = None
            for item in initial:
                c = item.candidate
                if item.status != "ready":
                    results.append(item)
                    continue
                if target is not None and (c.repository_id,c.full_name.casefold()) != (target[0],target[1].casefold()):
                    results.append(item)
                    continue
                if halted or writes >= self.max_writes:
                    results.append(Outcome(c, "deferred", "batch_halted" if halted else "write_limit"))
                    continue
                # Re-read native inventory before validation and again before writing.
                try:
                    current = next(x for x in plan(candidates, await self.backend.snapshot(), journal)
                                   if x.candidate == c)
                    if current.status != "ready":
                        results.append(current)
                        continue
                    await self.backend.validate(c)
                    current = next(x for x in plan(candidates, await self.backend.snapshot(), journal)
                                   if x.candidate == c)
                    if current.status != "ready":
                        results.append(current)
                        continue
                except RateLimited as exc:
                    rate_limit = exc
                    results.append(Outcome(c, "deferred", "github_rate_limit"))
                    halted = True
                    continue
                except Blocked as exc:
                    results.append(Outcome(c, "review", str(exc)))
                    # A repository-specific refusal must not prevent unrelated
                    # repositories from being processed. Global safety failures halt.
                    if str(exc) not in {"native_category_mismatch","repository_identity_changed"}:
                        halted = True
                    continue
                except Exception:
                    results.append(Outcome(c, "deferred", "preflight_failed"))
                    halted = True
                    continue
                # Save before mutation; cancellation or process failure leaves a hold.
                pending = {**journal, c.repository_id: "pending"}
                try:
                    await self.journal.save(pending)
                except Exception:
                    results.append(Outcome(c, "deferred", "journal_save_failed"))
                    halted = True
                    continue
                journal = pending
                writes += 1
                try:
                    await self.backend.register(c)
                    entries = (await self.backend.snapshot()).entries
                    found = [e for e in entries if e.repository_id == c.repository_id]
                    if (len(found) != 1 or found[0].full_name.casefold() != c.full_name.casefold()
                            or found[0].category != c.category or found[0].domain != c.domain
                            or found[0].installed is not False):
                        raise Blocked("registration_unverified")
                    await self.backend.persist()
                    complete = {**journal, c.repository_id: "registered"}
                    await self.journal.save(complete)
                    journal = complete
                    results.append(Outcome(c, "registered", "verified_uninstalled"))
                except Exception:
                    # Do not retry an uncertain native write, even on the next scan.
                    results.append(Outcome(c, "review", "write_uncertain"))
                    halted = True
            return Report(tuple(results), halted, rate_limit)
