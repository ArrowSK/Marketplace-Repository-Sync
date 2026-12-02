"""Disk-backed discovery snapshot regressions; no live Home Assistant."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from custom_components.marketplace_sync.discovery import Candidate
from custom_components.marketplace_sync.discovery_cache import DiscoveryCache
from custom_components.marketplace_sync.registration import Blocked
from custom_components.marketplace_sync.verified_store import VerifiedStore

A = Candidate(1, "Owner/One", "candidate", "native_validation_required", "integration", "one")
B = Candidate(2, "Owner/Two", "candidate", "native_validation_required", "integration", "two")
PRIVATE = Candidate(3, "Private/Secret", "skipped", "not_public")


class Hass:
    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


class FileStore:
    """Simulate the native Store envelope and atomic replace on a real disk."""
    key = "marketplace_sync.discovery"

    def __init__(self, directory):
        self.path = str(Path(directory) / self.key)
        self.fail = False

    async def async_save(self, data):
        if self.fail:
            return
        target = Path(self.path)
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps({"key": self.key, "version": 1, "data": data}))
        temporary.replace(target)


class CacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = FileStore(self.directory.name)
        self.verified = VerifiedStore(Hass(), self.store)
        self.cache = DiscoveryCache(self.verified, "entry", "scope")

    async def test_disk_roundtrip_and_private_data_excluded(self):
        snapshot = await self.cache.replace([A, A, B, PRIVATE])
        self.assertEqual(snapshot.discovered, 3)
        self.assertEqual(snapshot.skipped, 1)
        self.assertEqual(snapshot.eligible, 2)
        restarted = DiscoveryCache(VerifiedStore(Hass(), FileStore(self.directory.name)), "entry", "scope")
        self.assertEqual((await restarted.load()).candidates, (A, B))
        self.assertNotIn("Private/Secret", Path(self.store.path).read_text())

    async def test_replace_prunes_and_empty_scan_clears(self):
        await self.cache.replace([A, B])
        previous_size = Path(self.store.path).stat().st_size
        await self.cache.begin()
        await self.cache.replace([B])
        self.assertEqual((await self.cache.load()).candidates, (B,))
        self.assertLess(Path(self.store.path).stat().st_size, previous_size)
        self.assertNotIn("Owner/One", Path(self.store.path).read_text())
        await self.cache.begin()
        await self.cache.replace([])
        self.assertEqual((await self.cache.load()).candidates, ())
        self.assertEqual(len(list(Path(self.directory.name).iterdir())), 1)

    async def test_repeated_refresh_does_not_accumulate(self):
        for _ in range(10):
            await self.cache.begin()
            await self.cache.replace([A])
        self.assertEqual(len((await self.cache.load()).candidates), 1)
        self.assertEqual(len(list(Path(self.directory.name).iterdir())), 1)

    async def test_interrupted_refresh_remains_stale_on_restart(self):
        await self.cache.replace([A])
        await self.cache.begin()
        restarted = DiscoveryCache(VerifiedStore(Hass(), FileStore(self.directory.name)), "entry", "scope")
        self.assertFalse((await restarted.load()).fresh)
        self.assertEqual((await restarted.load()).candidates, (A,))

    async def test_scope_and_entry_change(self):
        await self.cache.replace([A])
        different = DiscoveryCache(self.verified, "entry", "new_scope")
        self.assertIsNone(await different.load())
        self.assertIsNone(await DiscoveryCache(self.verified, "new_entry", "scope").load())
        await different.begin()
        self.assertEqual(await self.verified.async_load(), {})
        await different.replace([B])
        self.assertIsNone(await self.cache.load())

    async def test_corrupt_disposable_cache_can_refresh(self):
        Path(self.store.path).write_text("bad json")
        with self.assertRaises(Blocked):
            await self.cache.load()
        await self.cache.begin()
        self.assertIsNone(await self.cache.load())
        await self.cache.replace([A])
        self.assertTrue((await self.cache.load()).fresh)

    async def test_unverified_disk_write_refused(self):
        self.store.fail = True
        with self.assertRaisesRegex(Blocked, "sync_storage_write_unverified"):
            await self.cache.replace([A])

    async def test_limits_fail_without_truncating(self):
        await self.cache.replace([A])
        await self.cache.begin()
        with patch("custom_components.marketplace_sync.discovery_cache.MAX_ROWS", 1):
            with self.assertRaisesRegex(Blocked, "discovery_cache_limit"):
                await self.cache.replace([A, B])
        with patch("custom_components.marketplace_sync.discovery_cache.MAX_BYTES", 10):
            with self.assertRaisesRegex(Blocked, "discovery_cache_limit"):
                await self.cache.replace([B])
        self.assertEqual((await self.cache.load()).candidates, (A,))
        self.assertFalse((await self.cache.load()).fresh)

    async def test_conflicts_not_erased_by_cache(self):
        conflict = Candidate(2, "Owner/Two", "candidate", "native_validation_required", "integration", "one")
        snapshot = await self.cache.replace([A, conflict])
        self.assertEqual(snapshot.eligible, 0)
        self.assertEqual(snapshot.review, 2)
