"""Offline settings, scheduling decisions and authorization regression tests."""
import asyncio
import unittest

from custom_components.marketplace_sync.discovery import Candidate, RateLimited
from custom_components.marketplace_sync.registration import Blocked, Entry, MemoryJournal, Snapshot
from custom_components.marketplace_sync.runtime import Runtime
from custom_components.marketplace_sync.settings import parse_settings

C = Candidate(1, "ArrowSK/Test", "candidate", "native_validation_required", "integration", "test")


class Store:
    def __init__(self):
        self.data = None
    async def async_load(self):
        return self.data
    async def async_save(self, data):
        self.data = dict(data)


class Backend:
    kind = "marketplace"
    authorization_scope = "marketplace:fixture:entry"
    def __init__(self):
        self.entries = []
        self.writes = 0
    async def snapshot(self):
        return Snapshot(tuple(self.entries), frozenset(), frozenset(), frozenset({"integration"}))
    async def validate(self, candidate):
        pass
    async def register(self, candidate):
        self.writes += 1
        self.entries.append(Entry(candidate.repository_id, candidate.full_name,
                                  candidate.category, candidate.domain, False))
    async def persist(self):
        pass


def make_runtime(settings=None, store=None, discover=None, entry_id="test", discovery_store=None):
    backend = Backend()
    if store is None:
        store = Store()
    async def factory(*args):
        return backend
    async def admin(user):
        return user == "admin"
    async def default_discover(*args):
        return (C,)
    if not hasattr(store, "journal"):
        store.journal = MemoryJournal()
    runtime = Runtime(settings or parse_settings({"sources":"ArrowSK"}), None,
                      store.journal, store, factory, admin, lambda: None,
                      discover or default_discover, entry_id=entry_id,
                      discovery_store=discovery_store if discovery_store is not None else Store())
    return runtime, backend, store


class SettingsTests(unittest.TestCase):
    def test_multi_source_and_dedup(self):
        settings = parse_settings({"sources":"ArrowSK\nuser:arrowsk\norg:Example",
                                   "topic":"marketplace-sync", "exclude":"ArrowSK/Test"})
        self.assertEqual(len(settings.subscriptions), 2)
        self.assertTrue(all(s.required_topic == "marketplace-sync" for s in settings.subscriptions))
        self.assertTrue(all("arrowsk/test" in s.excluded for s in settings.subscriptions))
    def test_invalid_settings(self):
        for data in ({"sources":""}, {"sources":"url:https://example.com"},
                     {"sources":"ArrowSK","exclude":"../bad"},
                     {"sources":"ArrowSK","interval_hours":0},
                     {"sources":"ArrowSK","github_token":"bad token"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_settings(data)
    def test_revision_invalidates_consent(self):
        a = parse_settings({"sources":"ArrowSK","revision":"a"})
        b = parse_settings({"sources":"ArrowSK","revision":"b"})
        self.assertNotEqual(a.fingerprint, b.fingerprint)

    def test_fingerprint_changes_with_scope(self):
        a = parse_settings({"sources":"ArrowSK"})
        b = parse_settings({"sources":"ArrowSK","topic":"ha"})
        self.assertNotEqual(a.fingerprint, b.fingerprint)
        self.assertEqual(a.fingerprint, parse_settings({"sources":"user:arrowsk"}).fingerprint)


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_catalogue_failure_survives_reload_until_next_scan(self):
        cache = Store()
        runtime, backend, store = make_runtime(discovery_store=cache)
        await runtime.load()
        await runtime.authorize("admin")

        async def unavailable():
            raise Blocked("native_removed_feed_unavailable")

        backend.snapshot = unavailable
        result = await runtime.run(write=True)
        self.assertEqual((result.state, result.backend), ("blocked", "marketplace"))
        self.assertEqual(backend.writes, 0)
        restored, _, _ = make_runtime(store=store, discovery_store=cache)
        await restored.load()
        self.assertEqual(restored.status.state, "cached")
        self.assertEqual(restored.status.error, "native_removed_feed_unavailable")
        self.assertEqual((await restored.run(write=True)).state, "complete")
        self.assertIsNone((await restored.cache.load()).catalogue_error)

    async def test_preview_default(self):
        runtime, backend, _ = make_runtime()
        await runtime.load()
        self.assertFalse(runtime.armed)
        self.assertEqual((await runtime.run()).state, "preview")
        self.assertEqual(backend.writes, 0)
    async def test_authorize_and_sync(self):
        runtime, backend, store = make_runtime()
        await runtime.authorize("admin")
        self.assertTrue(runtime.armed)
        self.assertEqual(store.data["entry_id"], "test")
        self.assertEqual((await runtime.run(write=True)).registered, 1)
        self.assertEqual((await runtime.run(write=True)).existing, 1)
        self.assertEqual(backend.writes, 1)
        await runtime.revoke("admin")
        self.assertFalse(runtime.armed)
        self.assertEqual((await runtime.run(write=True)).state, "blocked")
    async def test_registration_event_only_after_verified_write(self):
        runtime, backend, _ = make_runtime()
        events = []
        runtime.registered = lambda names, store: events.append((names, store))
        await runtime.authorize("admin")
        await runtime.run(write=False)
        self.assertEqual(events, [])
        await runtime.run(write=True)
        await runtime.run(write=True)
        self.assertEqual(events, [(("ArrowSK/Test",), "marketplace")])

    async def test_no_admin(self):
        runtime, backend, _ = make_runtime()
        with self.assertRaises(Blocked):
            await runtime.authorize("not-admin")
        self.assertEqual(backend.writes, 0)
    async def test_scope_and_entry_replacement(self):
        runtime, _, store = make_runtime()
        await runtime.authorize("admin")
        changed, _, _ = make_runtime(parse_settings({"sources":"Different"}), store)
        await changed.load()
        self.assertFalse(changed.armed)
        new, _, _ = make_runtime(store=store, entry_id="new")
        await new.load()
        self.assertFalse(new.armed)
        same, _, _ = make_runtime(store=store)
        await same.load()
        self.assertTrue(same.armed)
    async def test_armed_preview_is_read_only(self):
        runtime, backend, _ = make_runtime()
        await runtime.authorize("admin")
        self.assertEqual((await runtime.run(write=False)).eligible, 1)
        self.assertEqual(backend.writes, 0)
    async def test_partial_discovery_prevents_registration(self):
        async def discover(client, source):
            if source.owner == "Second":
                raise RateLimited()
            return (C,)
        runtime, backend, _ = make_runtime(parse_settings({"sources":"ArrowSK\nSecond"}), discover=discover)
        await runtime.authorize("admin")
        self.assertEqual((await runtime.run(write=True)).state, "rate_limited")
        self.assertEqual(backend.writes, 0)
    async def test_unload_cancels_scan(self):
        started = asyncio.Event()
        async def discover(*args):
            started.set()
            await asyncio.Event().wait()
        runtime, backend, _ = make_runtime(discover=discover)
        task = asyncio.create_task(runtime.run())
        await started.wait()
        await runtime.close()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(backend.writes, 0)
        self.assertTrue(runtime.closed)

class VerifiedStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_silent_write_failure_and_corruption(self):
        from pathlib import Path
        import tempfile
        import json
        from custom_components.marketplace_sync.verified_store import VerifiedStore

        class Hass:
            async def async_add_executor_job(self, fn, *args):
                return fn(*args)

        class Silent:
            key = "marketplace_sync.journal"
            async def async_save(self, data):
                pass

        with tempfile.TemporaryDirectory() as directory:
            store = Silent()
            store.path = str(Path(directory) / store.key)
            verified = VerifiedStore(Hass(), store)
            self.assertIsNone(await verified.async_load())
            with self.assertRaisesRegex(Blocked, "sync_storage_write_unverified"):
                await verified.async_save({"schema":1,"repositories":{"1":"pending"}})
            Path(store.path).write_text(json.dumps({"key":store.key,"version":1,"data":{"ok":True}}))
            self.assertEqual(await verified.async_load(), {"ok":True})
            Path(store.path).write_text("corrupt")
            with self.assertRaisesRegex(Blocked, "sync_storage_unreadable"):
                await verified.async_load()
            Path(store.path).rename(store.path + ".corrupt.test")
            with self.assertRaisesRegex(Blocked, "sync_storage_corrupt"):
                await verified.async_load()

class CatalogueRuntimeTests(unittest.IsolatedAsyncioTestCase):
    URL = "https://raw.githubusercontent.com/Owner/Collection/main/catalogue.json"

    async def test_mixed_source_export_and_dedup(self):
        runtime, backend, _ = make_runtime(parse_settings({"sources":"ArrowSK","catalogues":self.URL}))
        async def catalogue(*args):
            return (C,)
        runtime.catalogue_scan = catalogue
        with self.assertRaisesRegex(Blocked,"successful_scan_required"):
            await runtime.export("admin")
        status = await runtime.run()
        self.assertEqual(status.discovered,1)
        self.assertEqual(status.eligible,1)
        self.assertEqual((await runtime.export("admin"))["repositories"],
                         [{"repository":"ArrowSK/Test","id":1,"category":"integration"}])
        with self.assertRaisesRegex(Blocked,"admin_required"):
            await runtime.export("not-admin")
        await runtime.authorize("admin")
        await runtime.run(write=True)
        self.assertEqual(backend.writes,1)

    async def test_catalogue_failure_prevents_writes_and_invalidates_export(self):
        runtime, backend, _ = make_runtime(parse_settings({"sources":"ArrowSK","catalogues":self.URL}))
        async def catalogue(*args):
            return ()
        runtime.catalogue_scan = catalogue
        await runtime.run()
        await runtime.export("admin")
        await runtime.authorize("admin")
        async def broken(*args):
            raise RateLimited()
        runtime.catalogue_scan = broken
        self.assertEqual((await runtime.run(write=True)).state,"rate_limited")
        self.assertEqual(backend.writes,0)
        with self.assertRaisesRegex(Blocked,"successful_scan_required"):
            await runtime.export("admin")

class PersistentDiscoveryRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_restart_restores_export_without_registration(self):
        disk = Store()
        runtime, backend, _ = make_runtime(discovery_store=disk)
        await runtime.run()
        restored, restored_backend, _ = make_runtime(discovery_store=disk)
        await restored.load()
        self.assertEqual(restored.status.state, "cached")
        self.assertEqual(restored.status.cache_entries, 1)
        self.assertEqual(restored.status.registered, 0)
        self.assertEqual((await restored.export("admin"))["repositories"][0]["id"], 1)
        self.assertEqual(restored_backend.writes, 0)

    async def test_failed_refresh_never_registers_cached_entries(self):
        disk = Store()
        runtime, backend, consent = make_runtime(discovery_store=disk)
        await runtime.run()
        await runtime.authorize("admin")
        async def fail(*args):
            raise RateLimited()
        runtime.discover = fail
        self.assertEqual((await runtime.run(write=True)).cache_state, "stale")
        self.assertEqual(backend.writes, 0)
        restored, other, _ = make_runtime(store=consent, discovery_store=disk, discover=fail)
        await restored.load()
        self.assertEqual(restored.status.state, "cached_stale")
        with self.assertRaisesRegex(Blocked, "successful_scan_required"):
            await restored.export("admin")
        await restored.run(write=True)
        self.assertEqual(other.writes, 0)

    async def test_cache_failure_prevents_native_registration(self):
        class Broken(Store):
            async def async_save(self, data):
                raise Blocked("disk_write_failed")
        runtime, backend, _ = make_runtime(discovery_store=Broken())
        await runtime.authorize("admin")
        status = await runtime.run(write=True)
        self.assertEqual(status.error, "disk_write_failed")
        self.assertEqual(backend.writes, 0)

    async def test_cleanup_never_prunes_recovery_journal(self):
        runtime, backend, _ = make_runtime()
        await runtime.authorize("admin")
        await runtime.run(write=True)
        async def empty(*args):
            return ()
        runtime.discover = empty
        await runtime.run(write=True)
        self.assertEqual((await runtime.cache.load()).candidates, ())
        self.assertEqual(await runtime.journal.load(), {1: "registered"})
        self.assertEqual(backend.writes, 1)
        self.assertEqual(len(backend.entries), 1)

    async def test_transient_http_cache_released(self):
        from custom_components.marketplace_sync.discovery import GitHub
        class Transport:
            async def get(self, url, headers):
                return 200, {"ETag":"test"}, b'{"ok":true}'
        runtime, _, _ = make_runtime()
        client = GitHub(Transport())
        runtime.client = client
        await client.get("/test")
        self.assertTrue(client._cache)
        await runtime.run()
        self.assertFalse(client._cache)
        self.assertEqual(client._cache_bytes, 0)

class ReleaseSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_store_change_requires_authorization(self):
        runtime, backend, _ = make_runtime()
        await runtime.authorize("admin")
        backend.authorization_scope = "hacs:fixture:entry"
        self.assertEqual((await runtime.run(write=True)).error, "backend_reauthorization_required")
        self.assertFalse(runtime.armed)
        self.assertEqual(await runtime.consent_store.async_load(), {"journal_initialized": True})
        self.assertEqual(backend.writes, 0)
        await runtime.authorize("admin")
        self.assertEqual((await runtime.run(write=True)).registered, 1)

    async def test_legacy_consent_does_not_arm(self):
        runtime, backend, store = make_runtime()
        await runtime.authorize("admin")
        store.data.pop("backend_scope")
        await runtime.load()
        self.assertFalse(runtime.armed)
        self.assertEqual((await runtime.run(write=True)).state, "blocked")
        self.assertEqual(backend.writes, 0)

    async def test_discovery_limit_before_registration(self):
        from unittest.mock import patch
        runtime, backend, _ = make_runtime()
        await runtime.authorize("admin")
        with patch("custom_components.marketplace_sync.runtime.MAX_SCAN_ROWS", 0):
            self.assertEqual((await runtime.run(write=True)).error, "scan_repository_limit")
        self.assertEqual(backend.writes, 0)

    async def test_preview_remains_available_when_backend_changes(self):
        runtime, backend, _ = make_runtime()
        await runtime.authorize("admin")
        async def incompatible(*args):
            raise Blocked("backend_incompatible")
        runtime.backend_factory = incompatible
        self.assertEqual((await runtime.run(write=False)).state, "preview")
        self.assertEqual((await runtime.run(write=True)).error, "backend_incompatible")
        self.assertEqual(backend.writes, 0)
