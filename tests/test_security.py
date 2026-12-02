import unittest
from unittest.mock import AsyncMock
from custom_components.marketplace_sync.safety_feed import parse_names, fetch_safety_names
from custom_components.marketplace_sync.registration import Blocked
from custom_components.marketplace_sync.discovery import AiohttpTransport, DiscoveryError
from custom_components.marketplace_sync.settings import parse_settings
from custom_components.marketplace_sync.journal import StoreJournal
from test_runtime import make_runtime, Store

class SecurityTests(unittest.IsolatedAsyncioTestCase):
    def test_safety_feed_keeps_names_despite_metadata_changes(self):
        self.assertEqual(parse_names(b'[{"repository":"Owner/Repo","removal_type":"new_type"}]'), {"owner/repo"})
    def test_safety_feed_refuses_partial_or_duplicate_data(self):
        for body in (b'[{"repository":"Owner/Repo"},{}]', b'[{"repository":"A/B","repository":"C/D"}]', b'{}'):
            with self.assertRaises(Blocked):
                parse_names(body)
    async def test_feed_unavailable_fails_closed(self):
        transport = AsyncMock()
        transport.get.side_effect = [(200,{},b'[]'),(302,{},b'')]
        with self.assertRaisesRegex(Blocked,"safety_feed_unavailable"):
            await fetch_safety_names(transport)
    async def test_transport_refuses_credentials_to_other_hosts(self):
        transport = AiohttpTransport(None)
        for url in ("https://raw.githubusercontent.com/a/b/main/x.json", "https://data-v2.hacs.xyz/removed/data.json", "http://api.github.com/repos/a/b", "https://127.0.0.1/"):
            with self.assertRaises(DiscoveryError):
                await transport.get(url, {"Authorization":"fixture"})
    def test_token_not_in_repr(self):
        self.assertNotIn("fixture-secret", repr(parse_settings({"sources":"Owner","github_token":"fixture-secret"})))
    async def test_revoke_survives_failed_consent_write(self):
        class Failing(Store):
            fail = False
            async def async_save(self, data):
                if self.fail:
                    raise Blocked("disk_failed")
                await super().async_save(data)
        store = Failing()
        runtime, backend, _ = make_runtime(store=store)
        await runtime.authorize("admin")
        store.fail = True
        with self.assertRaises(Blocked):
            await runtime.revoke("admin")
        restarted, other, _ = make_runtime(store=store)
        await restarted.load()
        self.assertFalse(restarted.armed)
        self.assertEqual((await restarted.run(write=True)).state,"blocked")
        self.assertEqual(other.writes,0)
    async def test_missing_journal_blocks_after_initialization(self):
        store = Store()
        journal = StoreJournal(store)
        await journal.set_authorization_nonce("a"*32)
        await journal.save({1:"pending"})
        self.assertEqual(await journal.authorization_nonce(),"a"*32)
        store.data = None
        with self.assertRaisesRegex(Blocked,"journal_missing"):
            await journal.load()
    async def test_revocation_nonce_is_preserved_in_journal(self):
        store = Store()
        journal = StoreJournal(store)
        await journal.set_authorization_nonce("a"*32)
        await journal.save({1:"registered"})
        await journal.set_authorization_nonce(None)
        self.assertIsNone(await journal.authorization_nonce())
        self.assertEqual(await journal.load(),{1:"registered"})

    async def test_publisher_identity_is_pinned(self):
        from custom_components.marketplace_sync.publishers import publisher_pins
        client = AsyncMock()
        client.get.side_effect = [
            {"id":1,"login":"Owner","type":"User"},
            {"id":2,"full_name":"Other/Collection","owner":{"id":3},"private":False}]
        settings = parse_settings({"sources":"Owner","catalogues":"https://raw.githubusercontent.com/Other/Collection/main/catalogue.json"})
        pins = await publisher_pins(client, settings)
        self.assertEqual(pins["user:owner"],"1")
        self.assertEqual(pins["catalogue:"+settings.catalogues[0]],"3:2")
    async def test_reused_publisher_name_revokes_consent(self):
        runtime, backend, _ = make_runtime()
        backend.publisher_pins = {"user:arrowsk":"1"}
        await runtime.authorize("admin")
        backend.publisher_pins = {"user:arrowsk":"2"}
        self.assertEqual((await runtime.run(write=True)).error,"backend_reauthorization_required")
        self.assertFalse(runtime.armed)
        self.assertEqual(backend.writes,0)
    async def test_private_catalogue_refused(self):
        from custom_components.marketplace_sync.publishers import publisher_pins
        client = AsyncMock()
        client.get.return_value = {"id":1,"full_name":"Owner/Repo","owner":{"id":2},"private":True}
        with self.assertRaisesRegex(Blocked,"publisher_identity_unverified"):
            await publisher_pins(client,parse_settings({"catalogues":"https://raw.githubusercontent.com/Owner/Repo/main/catalogue.json"}))

    async def test_revocation_interrupts_running_discovery(self):
        import asyncio
        started = asyncio.Event()
        async def slow(*args):
            started.set()
            await asyncio.Event().wait()
        runtime, backend, store = make_runtime(discover=slow)
        await runtime.authorize("admin")
        scan = asyncio.create_task(runtime.run(write=True))
        await started.wait()
        await asyncio.wait_for(runtime.revoke("admin"), timeout=1)
        with self.assertRaises(asyncio.CancelledError):
            await scan
        self.assertFalse(runtime.armed)
        self.assertEqual(await runtime.journal.authorization_nonce(),None)
        self.assertEqual(backend.writes,0)
