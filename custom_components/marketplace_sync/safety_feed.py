"""Read the canonical safety feeds without silent filtering."""
import json
from .registration import Blocked, valid_name
BASE = "https://data-v2.hacs.xyz"

def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result

def parse_names(body):
    try:
        rows = json.loads(body, object_pairs_hook=unique_object)
    except (ValueError, UnicodeError, RecursionError, TypeError) as exc:
        raise Blocked("invalid_safety_feed") from exc
    if not isinstance(rows, list) or len(rows) > 100000:
        raise Blocked("invalid_safety_feed")
    names = set()
    for row in rows:
        if not isinstance(row, dict) or not valid_name(row.get("repository")):
            raise Blocked("invalid_safety_feed")
        names.add(row["repository"].casefold())
    return names

async def fetch_safety_names(transport):
    names = set()
    for section in ("removed", "critical"):
        status, _, body = await transport.get(
            f"{BASE}/{section}/data.json",
            {"Accept": "application/json", "User-Agent": "Marketplace-Repository-Sync",
             "Cache-Control": "no-cache"})
        if status != 200:
            raise Blocked("safety_feed_unavailable")
        names.update(parse_names(body))
    return frozenset(names)
