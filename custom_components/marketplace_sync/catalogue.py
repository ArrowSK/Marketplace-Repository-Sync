"""Versioned, public GitHub catalogue subscriptions. No executable content."""
from dataclasses import dataclass, replace
import json
import re
from urllib.parse import urlsplit

from .discovery import DiscoveryError, HttpError, RateLimited, Subscription, classify
from .registration import CATEGORIES, Snapshot, plan, valid_name

MAX_BYTES = 256 * 1024
MAX_ENTRIES = 500
RAW_HOST = "raw.githubusercontent.com"
PART = re.compile(r"[A-Za-z0-9_.-]+")


def catalogue_url(value):
    """Allow only public raw GitHub JSON URLs, without credentials or redirects."""
    if not isinstance(value, str) or len(value) > 1024 or any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise ValueError("Invalid catalogue URL")
    parsed = urlsplit(value)
    parts = parsed.path.split("/")[1:]
    if (parsed.scheme != "https" or parsed.netloc != RAW_HOST or parsed.query
            or parsed.fragment or "?" in value or "#" in value
            or len(parts) < 4 or not valid_name("/".join(parts[:2]))
            or any(not PART.fullmatch(p) or p in {".", ".."} for p in parts)
            or not parts[-1].endswith(".json")):
        raise ValueError("Use a public raw.githubusercontent.com JSON URL")
    return value


@dataclass(frozen=True)
class CatalogueEntry:
    repository: str
    repository_id: int | None = None
    category: str | None = None


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def parse_catalogue(body):
    if not isinstance(body, bytes) or len(body) > MAX_BYTES:
        raise DiscoveryError("catalogue_size_limit")
    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise DiscoveryError("invalid_catalogue_json") from exc
    if (not isinstance(data, dict) or set(data) != {"version", "repositories"}
            or type(data["version"]) is not int or data["version"] != 1
            or not isinstance(data["repositories"], list)
            or len(data["repositories"]) > MAX_ENTRIES):
        raise DiscoveryError("invalid_catalogue_schema")
    entries, names, ids = [], set(), set()
    for raw in data["repositories"]:
        if isinstance(raw, str):
            raw = {"repository": raw}
        if (not isinstance(raw, dict) or set(raw) - {"repository", "id", "category"}
                or not valid_name(raw.get("repository"))):
            raise DiscoveryError("invalid_catalogue_entry")
        name, rid, category = raw["repository"], raw.get("id"), raw.get("category")
        if "id" in raw and (type(rid) is not int or not 0 < rid < 10**24):
            raise DiscoveryError("invalid_catalogue_id")
        if "category" in raw and (not isinstance(category, str) or category not in CATEGORIES):
            raise DiscoveryError("invalid_catalogue_category")
        if name.casefold() in names or (rid is not None and rid in ids):
            raise DiscoveryError("duplicate_catalogue_entry")
        names.add(name.casefold())
        if rid is not None:
            ids.add(rid)
        entries.append(CatalogueEntry(name, rid, category))
    return tuple(entries)


class CatalogueClient:
    """Conditional requests without GitHub API credentials or stale fallback."""

    def __init__(self, transport):
        self.transport = transport
        self.cache = {}

    def clear_cache(self):
        self.cache.clear()

    async def get(self, url):
        catalogue_url(url)
        headers = {"Accept": "application/json", "User-Agent": "Marketplace-Repository-Sync",
                   "Cache-Control": "no-cache"}
        old = self.cache.get(url)
        if old:
            headers["If-None-Match"] = old[0]
        status, response_headers, body = await self.transport.get(url, headers)
        h = {k.lower(): v for k, v in response_headers.items()}
        if status == 429 or (status == 403 and ("retry-after" in h or h.get("x-ratelimit-remaining") == "0")):
            raise RateLimited(h.get("retry-after"), h.get("x-ratelimit-reset"))
        if status == 304 and old:
            return old[1]
        if status != 200:
            raise HttpError(status)
        entries = parse_catalogue(body)
        self.cache.pop(url, None)
        if h.get("etag"):
            # Configuration permits at most 20 URLs; bound this independently.
            if len(self.cache) >= 20:
                self.cache.pop(next(iter(self.cache)))
            self.cache[url] = (h["etag"], entries)
        return entries


def policy(settings, owner):
    return Subscription(owner, "user", settings.topic, settings.include_forks, settings.excluded)


async def inspect_entry(client, entry, settings, row=None, *, fresh=False):
    if row is None:
        row = await client.get("/repos/" + entry.repository)
    if not isinstance(row, dict) or not valid_name(row.get("full_name")):
        raise DiscoveryError("invalid_catalogue_repository_identity")
    if row["full_name"].casefold() != entry.repository.casefold():
        raise DiscoveryError("catalogue_repository_name_changed")
    rid = row.get("id")
    if type(rid) is not int or rid <= 0 or (entry.repository_id is not None and rid != entry.repository_id):
        raise DiscoveryError("catalogue_repository_id_changed")
    result = await classify(client, row, policy(settings, entry.repository.split("/")[0]), fresh=fresh)
    if result.status == "candidate" and entry.category is not None and result.category != entry.category:
        return replace(result, status="review", reason="catalogue_category_mismatch")
    return result


async def scan_catalogues(client, loader, settings):
    result = []
    total = 0
    for url in settings.catalogues:
        entries = await loader.get(url)
        total += len(entries)
        if total > MAX_ENTRIES:
            raise DiscoveryError("catalogue_total_limit")
        for entry in entries:
            result.append(await inspect_entry(client, entry, settings))
    return tuple(result)


async def current_membership(client, loader, settings, candidate, row):
    """Recheck mutable catalogues immediately before native registration."""
    matches = []
    for source in settings.subscriptions:
        if source.owner.casefold() == candidate.full_name.split("/")[0].casefold():
            matches.append(await classify(client, row, source, fresh=True))
    total = 0
    for url in settings.catalogues:
        entries = await loader.get(url)
        total += len(entries)
        if total > MAX_ENTRIES:
            raise DiscoveryError("catalogue_total_limit")
        for entry in entries:
            if (entry.repository.casefold() == candidate.full_name.casefold()
                    or entry.repository_id == candidate.repository_id):
                matches.append(await inspect_entry(client, entry, settings, row, fresh=True))
    # A contradictory review result cannot be overridden by another subscription.
    return candidate in matches and all(c == candidate or c.status == "skipped" for c in matches)


def export_catalogue(candidates):
    """Export structurally eligible, non-conflicting public candidates, not installed state."""
    state = Snapshot((), frozenset(), frozenset(), CATEGORIES)
    eligible = [o.candidate for o in plan(candidates, state, {}) if o.status == "ready"]
    if len(eligible) > MAX_ENTRIES:
        raise DiscoveryError("catalogue_export_limit")
    rows = [{"repository": c.full_name, "id": c.repository_id, "category": c.category}
            for c in sorted(eligible, key=lambda x: x.full_name.casefold())]
    data = {"version": 1, "repositories": rows}
    parse_catalogue(json.dumps(data).encode())
    return data
