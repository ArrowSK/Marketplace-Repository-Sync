"""Verify the disk envelope of our own HA Store, never the native stores.

HA Store can swallow write errors and treat corruption as missing data. Read
back the actual persisted envelope via the executor, and refuse corruption.
"""
import json
from pathlib import Path

from .registration import Blocked
from .safety_feed import unique_object


def read_envelope(path, key):
    path = Path(path)
    if path.is_symlink():
        raise Blocked("sync_storage_unreadable")
    if not path.exists():
        if any(path.parent.glob(path.name + ".corrupt.*")):
            raise Blocked("sync_storage_corrupt")
        return None
    try:
        # Only the disposable discovery cache has a hard size cap; never truncate
        # the safety journal. Allow space for native Store formatting/envelope.
        if key == "marketplace_sync.discovery" and path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("Oversized discovery cache")
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Oversized sync storage")
        envelope = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        if (not isinstance(envelope, dict) or envelope.get("key") != key
                or envelope.get("version") != 1
                or envelope.get("minor_version", 1) != 1
                or not isinstance(envelope.get("data"), dict)):
            raise ValueError("Invalid envelope")
        return envelope["data"]
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        raise Blocked("sync_storage_unreadable") from exc


class VerifiedStore:
    """Persist via native Store and verify via read-only access to our own file."""

    def __init__(self, hass, store):
        self.hass = hass
        self.store = store

    async def async_load(self):
        return await self.hass.async_add_executor_job(
            read_envelope, self.store.path, self.store.key)

    async def async_save(self, data):
        await self.store.async_save(data)
        if await self.async_load() != data:
            raise Blocked("sync_storage_write_unverified")
