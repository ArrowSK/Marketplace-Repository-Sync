"""Bounded, replace-in-place discovery snapshot in the integration's own Store.

The cache is informational only. Registration always uses fresh discovery.
No raw HTTP responses, credentials, private/skipped repository names or
historical snapshots are persisted. The recovery journal is separate.
"""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json

from .discovery import Candidate, DOMAIN
from .registration import Blocked, CATEGORIES, Snapshot, plan, valid_name

CATALOGUE_ERRORS = frozenset({
    "native_removed_feed_unavailable", "native_critical_feed_unavailable",
    "native_catalogue_unavailable",
})
SCHEMA = 1
MAX_ROWS = 10000
MAX_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class CachedDiscovery:
    candidates: tuple[Candidate, ...]
    refreshed_at: datetime
    discovered: int
    skipped: int
    fresh: bool
    size: int
    catalogue_error: str | None = None

    @property
    def eligible(self):
        return sum(o.status == "ready" for o in plan(
            self.candidates, Snapshot((), frozenset(), frozenset(), CATEGORIES), {}))

    @property
    def review(self):
        return sum(o.status == "review" for o in plan(
            self.candidates, Snapshot((), frozenset(), frozenset(), CATEGORIES), {}))


def _size(data):
    return len(json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("utf-8"))


def _candidate(row):
    if (not isinstance(row, dict) or set(row) != {
            "repository_id", "full_name", "status", "reason", "category", "domain"
        } or type(row["repository_id"]) is not int or not 0 < row["repository_id"] < 10**24
        or not valid_name(row["full_name"]) or len(row["full_name"]) > 150
        or row["status"] not in ("candidate", "review")
        or not isinstance(row["reason"], str) or not 0 < len(row["reason"]) <= 200
        or (row["category"] is not None and row["category"] not in CATEGORIES)
        or (row["domain"] is not None and (
            not isinstance(row["domain"], str) or not DOMAIN.fullmatch(row["domain"])
            or len(row["domain"]) > 100))):
        raise Blocked("invalid_discovery_cache")
    if row["status"] == "candidate" and (
            row["category"] is None or (row["category"] == "integration" and row["domain"] is None)):
        raise Blocked("invalid_discovery_cache")
    return Candidate(**row)


class DiscoveryCache:
    def __init__(self, store, entry_id, fingerprint):
        self.store = store
        self.entry_id = entry_id
        self.fingerprint = fingerprint

    def _matches(self, data):
        return (isinstance(data, dict) and data.get("entry_id") == self.entry_id
                and data.get("fingerprint") == self.fingerprint)

    def _decode(self, data):
        if not self._matches(data):
            return None
        try:
            required = {"schema", "entry_id", "fingerprint", "fresh", "refreshed_at",
                        "discovered", "skipped", "candidates"}
            if (set(data) - {"results", "catalogue_error"} != required
                    or ("catalogue_error" in data and (
                        "results" in data or data["catalogue_error"] not in CATALOGUE_ERRORS))
                    or type(data.get("schema")) is not int or data["schema"] != SCHEMA
                    or type(data.get("fresh")) is not bool
                    or not isinstance(data.get("candidates"), list)
                    or len(data["candidates"]) > MAX_ROWS or _size(data) > MAX_BYTES
                    or any(type(data.get(k)) is not int or data[k] < 0
                           for k in ("discovered", "skipped"))):
                raise Blocked("invalid_discovery_cache")
            stamp = datetime.fromisoformat(data["refreshed_at"])
            if stamp.tzinfo is None:
                raise Blocked("invalid_discovery_cache")
            rows = tuple(_candidate(row) for row in data["candidates"])
            if len(set(rows)) != len(rows) or len({c.repository_id for c in rows}) > data["discovered"]:
                raise Blocked("invalid_discovery_cache")
            return CachedDiscovery(rows, stamp, data["discovered"], data["skipped"],
                                   data["fresh"], _size(data), data.get("catalogue_error"))
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise Blocked("invalid_discovery_cache") from exc

    async def load(self):
        return self._decode(await self.store.async_load())

    async def begin(self):
        """Mark previous data stale before networking; never append a generation."""
        try:
            old = await self.store.async_load()
            previous = self._decode(old)
        except Blocked:
            # This cache is disposable, unlike consent or the write-ahead journal.
            await self.store.async_save({})
            return
        if previous is not None and previous.fresh:
            await self.store.async_save({**old, "fresh": False})
        elif old and previous is None:
            # Scope changed: remove obsolete source names before scanning.
            await self.store.async_save({})

    async def replace(self, candidates):
        """Save exactly one complete discovery generation, including empty results."""
        candidates = tuple(candidates)
        # Skipped repository names may refer to non-public repositories.
        # Keep only candidate/review rows; count skipped without storing names.
        rows = sorted({c for c in candidates if c.status in ("candidate", "review")},
                      key=lambda c: (c.full_name.casefold(), c.full_name, c.repository_id,
                                     c.status, c.category or "", c.domain or "", c.reason))
        if len(rows) > MAX_ROWS:
            raise Blocked("discovery_cache_limit")
        data = {"schema": SCHEMA, "entry_id": self.entry_id,
                "fingerprint": self.fingerprint, "fresh": True,
                "refreshed_at": datetime.now(timezone.utc).isoformat(),
                "discovered": len({c.repository_id for c in candidates}),
                "skipped": sum(c.status == "skipped" for c in candidates),
                "candidates": [asdict(c) for c in rows]}
        if _size(data) > MAX_BYTES:
            raise Blocked("discovery_cache_limit")
        snapshot = self._decode(data)
        await self.store.async_save(data)
        return snapshot


    async def save_catalogue_error(self, error):
        """Keep only a known diagnostic code for a scan blocked before planning."""
        data = await self.store.async_load()
        current = self._decode(data)
        if current and current.fresh and "results" not in data and error in CATALOGUE_ERRORS:
            updated = {**data, "catalogue_error": error}
            if _size(updated) <= MAX_BYTES:
                await self.store.async_save(updated)

    async def save_results(self, outcomes):
        """Keep latest actual reconciliation results, never names of skipped rows."""
        data = await self.store.async_load()
        current = self._decode(data)
        if current is None or not current.fresh:
            raise Blocked("successful_scan_required")
        allowed={(c.repository_id,c.full_name) for c in current.candidates}
        rows=[]
        for item in outcomes:
            c=item.candidate
            if (c.repository_id,c.full_name) not in allowed:
                continue
            if item.status not in ("ready","registered","existing","review","deferred","skipped"):
                continue
            rows.append({"repository":c.full_name,"status":item.status,"reason":item.reason[:200]})
        data={**data,"results":rows}
        if _size(data)>MAX_BYTES:
            # Keep the complete discovery snapshot rather than storing partial results.
            return
        await self.store.async_save(data)

    async def results(self, *, include_targets=False):
        data=await self.store.async_load()
        cached=self._decode(data)
        if cached is None:
            return (),False
        rows=data.get("results")
        if rows is None:
            rows=[{"repository":o.candidate.full_name,"status":o.status,"reason":o.reason}
                  for o in plan(cached.candidates,Snapshot((),frozenset(),frozenset(),CATEGORIES),{})]
        allowed={c.full_name for c in cached.candidates}
        if (not isinstance(rows,list) or len(rows)>MAX_ROWS
                or any(not isinstance(r,dict) or set(r)!={"repository","status","reason"}
                       or r["repository"] not in allowed
                       or r["status"] not in ("ready","registered","existing","review","deferred","skipped")
                       or not isinstance(r["reason"],str) or len(r["reason"])>200 for r in rows)):
            raise Blocked("invalid_discovery_cache")
        order={"review":0,"deferred":1,"ready":2,"registered":3,"existing":4,"skipped":5}
        if include_targets:
            identities = {}
            for candidate in cached.candidates:
                identities.setdefault(candidate.full_name.casefold(), set()).add(candidate.repository_id)
            rows = [{**row, "repository_id": next(iter(ids)) if len(ids) == 1 else None}
                    for row in rows if (ids := identities.get(row["repository"].casefold(), set()))]
        return tuple(sorted(rows,key=lambda r:(order[r["status"]],r["repository"].casefold()))),cached.fresh
