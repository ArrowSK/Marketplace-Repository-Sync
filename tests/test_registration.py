import asyncio
import unittest
from unittest.mock import AsyncMock
from custom_components.marketplace_sync.safety_feed import fetch_safety_names
from dataclasses import replace
from types import SimpleNamespace as NS

from custom_components.marketplace_sync.discovery import Candidate
from custom_components.marketplace_sync.registration import (
    Blocked, Entry, MemoryJournal, Reconciler, Snapshot, plan,
)
from custom_components.marketplace_sync.backends import NativeBackend
from custom_components.marketplace_sync.journal import StoreJournal


def candidate(i=1, name="Owner/One", domain="one"):
    return Candidate(i, name, "candidate", "native_validation_required", "integration", domain)


def state(entries=(), blocked=(), domains=()):
    return Snapshot(tuple(entries), frozenset(blocked), frozenset(domains), frozenset({"integration"}))


class Fake:
    def __init__(self):
        self.entries = []
        self.writes = []
        self.persisted = 0
        self.false_success = False
        self.error = False
        self.blocked = ()
        self.domains = ()

    async def snapshot(self):
        return state(self.entries, self.blocked, self.domains)

    async def validate(self, c):
        if self.error:
            raise Blocked("native_category_mismatch")

    async def register(self, c):
        self.writes.append(c.repository_id)
        if not self.false_success:
            self.entries.append(Entry(c.repository_id, c.full_name, c.category, c.domain, False))

    async def persist(self):
        self.persisted += 1


class ReconcileTests(unittest.IsolatedAsyncioTestCase):
    async def test_preview_no_writes(self):
        f, j = Fake(), MemoryJournal()
        r = await Reconciler(f, j).run([candidate()])
        self.assertEqual(r.outcomes[0].status, "ready")
        self.assertEqual(f.writes, [])
        self.assertEqual(j.values, {})

    async def test_register_then_duplicate(self):
        f, j = Fake(), MemoryJournal()
        r = Reconciler(f, j)
        self.assertEqual((await r.run([candidate()], register=True)).outcomes[0].status, "registered")
        self.assertEqual((await r.run([candidate()], register=True)).outcomes[0].status, "existing")
        self.assertEqual(f.writes, [1])
        self.assertEqual(f.persisted, 1)
        self.assertEqual(j.values, {1: "registered"})

    async def test_removed_after_success_not_readded(self):
        f, j = Fake(), MemoryJournal()
        r = Reconciler(f, j)
        await r.run([candidate()], register=True)
        f.entries.clear()
        report = await r.run([candidate()], register=True)
        self.assertEqual(report.outcomes[0].reason, "previously_registered_now_missing")
        self.assertEqual(f.writes, [1])

    async def test_uncertain_halts_and_blocks_retry(self):
        f, j = Fake(), MemoryJournal()
        f.false_success = True
        r = Reconciler(f, j)
        report = await r.run([candidate(), candidate(2, "Owner/Two", "two")], register=True)
        self.assertTrue(report.halted)
        self.assertEqual([x.status for x in report.outcomes], ["review", "deferred"])
        self.assertEqual(j.values, {1: "pending"})
        await r.run([candidate()], register=True)
        self.assertEqual(f.writes, [1])

    async def test_cancellation_leaves_hold(self):
        class Cancelled(Fake):
            async def register(self, c):
                self.writes.append(c.repository_id)
                raise asyncio.CancelledError()
        f, j = Cancelled(), MemoryJournal()
        with self.assertRaises(asyncio.CancelledError):
            await Reconciler(f, j).run([candidate()], register=True)
        self.assertEqual(j.values, {1: "pending"})
        r = await Reconciler(f, j).run([candidate()], register=True)
        self.assertEqual(r.outcomes[0].reason, "previous_write_uncertain")
        self.assertEqual(f.writes, [1])

    async def test_persistence_failure(self):
        class Broken(Fake):
            async def persist(self):
                raise OSError()
        f, j = Broken(), MemoryJournal()
        r = Reconciler(f, j)
        self.assertTrue((await r.run([candidate()], register=True)).halted)
        self.assertEqual(j.values, {1: "pending"})
        self.assertEqual((await r.run([candidate()], register=True)).outcomes[0].reason,
                         "previous_write_uncertain")

    async def test_journal_failure_prevents_write(self):
        class Broken(MemoryJournal):
            async def save(self, values):
                raise OSError()
        f = Fake()
        report = await Reconciler(f, Broken()).run([candidate()], register=True)
        self.assertTrue(report.halted)
        self.assertEqual(f.writes, [])

    async def test_candidate_validation_failure_does_not_halt(self):
        f = Fake()
        f.error = True
        report = await Reconciler(f, MemoryJournal()).run([candidate()], register=True)
        self.assertFalse(report.halted)
        self.assertEqual(report.outcomes[0].reason,"native_category_mismatch")
        self.assertEqual(f.writes, [])

    async def test_write_limit(self):
        f = Fake()
        r = Reconciler(f, MemoryJournal(), max_writes=1)
        report = await r.run([candidate(), candidate(2, "Owner/Two", "two")], register=True)
        self.assertEqual([x.status for x in report.outcomes], ["registered", "deferred"])

    async def test_concurrent_runs(self):
        f = Fake()
        r = Reconciler(f, MemoryJournal())
        await asyncio.gather(r.run([candidate()], register=True), r.run([candidate()], register=True))
        self.assertEqual(f.writes, [1])

    def test_conflicts_and_rename(self):
        c = candidate()
        self.assertEqual(plan([c], state([Entry(1, "Owner/Old", "integration", "one", True)]), {})[0].reason,
                         "renamed_repository_id")
        self.assertEqual(plan([c], state([Entry(2, "owner/one", "integration", "one", True)]), {})[0].reason,
                         "catalogue_identity_conflict")
        self.assertEqual(plan([c, candidate(2, "Owner/Two")], state(), {})[0].reason, "domain_conflict")
        self.assertEqual(plan([c], state(domains=["one"]), {})[0].reason, "domain_conflict")
        self.assertEqual(plan([c], state(blocked=["OWNER/ONE"]), {})[0].reason, "native_blocked_repository")
        self.assertEqual(len(plan([c, c], state(), {})), 1)
        self.assertEqual(plan([c, replace(c, domain="different")], state(), {})[0].reason,
                         "subscription_identity_conflict")


async def yes(*args):
    return True


async def empty(*args):
    return set()


class Manager:
    def __init__(self):
        self.stage = "running"
        self.status = NS(startup=False)
        self.system = NS(disabled=False)
        self.github_connected = True
        self.githubapi = object()
        self.configuration = NS(token="test-only")
        self.unreachable_feeds = set()
        self.unreachable_categories = set()
        self.common = NS(skip=set(), archived_repositories=set(), ignored_repositories=set(),
                         renamed_repositories={}, categories={"integration"})
        self.repositories = NS(list_all=[], list_removed=[])
        self.accepted = True
        self.detected = ["integration"]
        self.writes = []
        self.saves = 0
        self.data = NS(async_write=self.save)

    def warning_accepted(self, user_id):
        return self.accepted

    async def async_detect_categories(self, name):
        return self.detected

    async def async_register_repository(self, repository_full_name, category, *, check=True):
        kwargs = dict(repository_full_name=repository_full_name, category=category, check=check)
        self.writes.append(kwargs)
        self.repositories.list_all.append(NS(data=NS(
            id="1", full_name=kwargs["repository_full_name"], category="integration",
            domain="one", installed=False)))

    async def save(self):
        self.saves += 1


def backend(m, **overrides):
    args = dict(kind="marketplace", version="2026.11.0", manager=lambda: m,
                admin=yes, user_id="admin", consent=yes, domains=empty, critical=empty, identity=yes)
    return NativeBackend(**(args | overrides))


class BackendTests(unittest.IsolatedAsyncioTestCase):
    async def test_removed_304_requires_independent_corroboration(self):
        transport = AsyncMock()
        transport.get.side_effect = [
            (200, {}, b'[{"repository":"owner/removed"}]'),
            (200, {}, b'[{"repository":"owner/critical"}]'),
        ]
        feeds = await fetch_safety_names(transport)
        for args, _ in transport.get.call_args_list:
            self.assertNotIn("If-None-Match", args[1])
            self.assertEqual(args[1]["Cache-Control"], "no-cache")
        m = Manager()
        m.unreachable_feeds.add("removed")
        b = backend(m, critical=AsyncMock(return_value=feeds))
        with self.assertRaisesRegex(Blocked, "native_removed_feed_unavailable"):
            await b.snapshot()
        m.repositories.list_removed = [NS(repository="Owner/Removed"), NS(repository="Owner/Extra")]
        for field, flag in (("unreachable_categories", "integration"),
                            ("unreachable_feeds", "critical"), ("unreachable_feeds", "other")):
            getattr(m, field).add(flag)
            with self.assertRaises(Blocked):
                await b.snapshot()
            getattr(m, field).remove(flag)
        self.assertFalse(m.writes)
        sync = Reconciler(b, MemoryJournal())
        batch = [candidate(), candidate(2, "Owner/Removed", "removed"),
                 candidate(3, "Owner/Critical", "critical"), candidate(4, "Owner/Extra", "extra")]
        result = await sync.run(batch, register=True)
        self.assertEqual([o.status for o in result.outcomes].count("skipped"), 3)
        self.assertEqual(m.writes, [{"repository_full_name": "Owner/One",
                                     "category": "integration", "check": True}])
        await sync.run(batch, register=True)
        self.assertEqual(len(m.writes), 1)
        self.assertEqual(m.unreachable_feeds, {"removed"})
        self.assertEqual(len(m.repositories.list_removed), 2)

    async def test_removed_evidence_rechecked_before_write(self):
        from custom_components.marketplace_sync.safety_feed import SafetyFeeds
        m = Manager()
        m.unreachable_feeds.add("removed")
        m.repositories.list_removed = [NS(repository="Owner/Removed")]
        evidence = AsyncMock(return_value=SafetyFeeds(frozenset({"owner/removed"}), frozenset()))
        b = backend(m, critical=evidence)
        await b.validate(candidate())
        m.repositories.list_removed.clear()
        with self.assertRaisesRegex(Blocked, "native_removed_feed_unavailable"):
            await b.register(candidate())
        evidence.return_value = SafetyFeeds(frozenset(), frozenset())
        with self.assertRaisesRegex(Blocked, "native_removed_feed_unavailable"):
            await b.snapshot()
        evidence.side_effect = Blocked("safety_feed_expired")
        with self.assertRaisesRegex(Blocked, "safety_feed_expired"):
            await b.snapshot()
        self.assertFalse(m.writes)

    async def test_unavailable_inventory_blocks_until_native_recovery(self):
        for field, value, reason in (
            ("unreachable_feeds", "removed", "native_removed_feed_unavailable"),
            ("unreachable_feeds", "critical", "native_critical_feed_unavailable"),
            ("unreachable_feeds", "unknown", "native_catalogue_unavailable"),
            ("unreachable_categories", "integration", "native_catalogue_unavailable"),
        ):
            with self.subTest(value=value):
                m = Manager()
                getattr(m, field).add(value)
                sync = Reconciler(backend(m), MemoryJournal())
                with self.assertRaisesRegex(Blocked, reason):
                    await sync.run([candidate()], register=True)
                self.assertFalse(m.writes)
                self.assertEqual(m.saves, 0)
                getattr(m, field).clear()
                await sync.run([candidate()], register=True)
                self.assertEqual(len(m.writes), 1)

    async def test_marketplace_native_write(self):
        m = Manager()
        r = await Reconciler(backend(m), MemoryJournal()).run([candidate()], register=True)
        self.assertEqual(r.outcomes[0].status, "registered")
        self.assertEqual(m.writes, [{"repository_full_name":"Owner/One", "category":"integration", "check":True}])
        self.assertEqual(m.saves, 1)

    async def test_hacs_native_write(self):
        m = Manager()
        b = backend(m, kind="hacs", version="2.0.5")
        r = await Reconciler(b, MemoryJournal()).run([candidate()], register=True)
        self.assertEqual(r.outcomes[0].status, "registered")
        self.assertEqual(m.saves, 1)

    async def test_warning_admin_version(self):
        m = Manager()
        m.accepted = False
        with self.assertRaisesRegex(Blocked, "warning_not_accepted"):
            await backend(m).snapshot()
        async def no(*args):
            return False
        with self.assertRaisesRegex(Blocked, "admin_required"):
            await backend(m, admin=no).snapshot()
        with self.assertRaisesRegex(Blocked, "backend_below_minimum"):
            await backend(m, version="future").snapshot()

    async def test_skip_not_cleared(self):
        m = Manager()
        m.common.skip.add("owner/one")
        r = await Reconciler(backend(m), MemoryJournal()).run([candidate()], register=True)
        self.assertEqual(r.outcomes[0].status, "skipped")
        self.assertEqual(m.common.skip, {"owner/one"})
        self.assertFalse(m.writes)

    async def test_critical_and_removed(self):
        m = Manager()
        m.repositories.list_removed = [NS(repository="owner/one")]
        r = await Reconciler(backend(m), MemoryJournal()).run([candidate()], register=True)
        self.assertEqual(r.outcomes[0].status, "skipped")
        m.repositories.list_removed.clear()
        async def critical():
            return {"owner/one"}
        r = await Reconciler(backend(m, critical=critical), MemoryJournal()).run([candidate()], register=True)
        self.assertEqual(r.outcomes[0].status, "skipped")
        self.assertFalse(m.writes)

    async def test_native_mismatch(self):
        m = Manager()
        m.detected = ["integration", "plugin"]
        r = await Reconciler(backend(m), MemoryJournal()).run([candidate()], register=True)
        self.assertFalse(r.halted)
        self.assertEqual(r.outcomes[0].reason,"native_category_mismatch")
        self.assertFalse(m.writes)

    async def test_manager_replacement_refused(self):
        holder = [Manager()]
        b = backend(holder[0], manager=lambda: holder[0])
        await b.snapshot()
        holder[0] = Manager()
        with self.assertRaisesRegex(Blocked, "backend_changed"):
            await b.snapshot()

    async def test_missing_safety_feed_refused(self):
        async def missing():
            return None
        with self.assertRaisesRegex(Blocked, "invalid_safety_inventory"):
            await backend(Manager(), critical=missing).snapshot()

    async def test_consent_identity(self):
        async def no(*args):
            return False
        for field in ("consent", "identity"):
            m = Manager()
            r = await Reconciler(backend(m, **{field:no}), MemoryJournal()).run([candidate()], register=True)
            self.assertEqual(r.halted,field=="consent")
            self.assertFalse(m.writes)


class FakeStore:
    def __init__(self):
        self.data = None

    async def async_load(self):
        return self.data

    async def async_save(self, data):
        self.data = data


class JournalTests(unittest.IsolatedAsyncioTestCase):
    async def test_roundtrip_across_instances(self):
        store = FakeStore()
        self.assertEqual(await StoreJournal(store).load(), {})
        await StoreJournal(store).save({123: "pending", 456: "registered"})
        self.assertEqual(await StoreJournal(store).load(), {123: "pending", 456: "registered"})

    async def test_invalid_storage_fails_closed(self):
        store = FakeStore()
        store.data = {"schema": 1, "repositories": {"01": "registered"}}
        with self.assertRaisesRegex(Blocked, "invalid_journal"):
            await StoreJournal(store).load()


if __name__ == "__main__":
    unittest.main()


class CapabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_future_versions_work_without_allowlist(self):
        for kind, version in (("marketplace","2027.5.8"), ("hacs","3.4.0")):
            m = Manager()
            report = await Reconciler(backend(m,kind=kind,version=version),MemoryJournal()).run([candidate()],register=True)
            self.assertEqual(report.outcomes[0].status,"registered")
    async def test_changed_signature_blocks_before_write(self):
        m = Manager()
        async def changed(repository_full_name, category):
            raise AssertionError("must not call")
        m.async_register_repository = changed
        with self.assertRaisesRegex(Blocked,"backend_incompatible"):
            await backend(m,version="2028.1.0").snapshot()
        self.assertFalse(m.writes)
    async def test_changed_api_blocks_before_registration(self):
        async def positional_check(check=False, /, *, repository_full_name, category, **kwargs):
            raise AssertionError("must not call")

        async def warning(user_id):
            raise AssertionError("must not call")

        for change in ("registration", "warning", "persistence"):
            with self.subTest(change=change):
                m = Manager()
                if change == "registration":
                    m.async_register_repository = positional_check
                elif change == "warning":
                    m.warning_accepted = warning
                else:
                    m.data.async_write = lambda: None
                with self.assertRaisesRegex(Blocked, "backend_incompatible"):
                    await backend(m).snapshot()
                self.assertFalse(m.writes)
                self.assertEqual(m.saves, 0)

    async def test_missing_safety_field_blocks(self):
        m = Manager()
        del m.common.skip
        with self.assertRaisesRegex(Blocked,"backend_incompatible"):
            await backend(m,version="2028.1.0").snapshot()
    async def test_scope_independent_of_version(self):
        self.assertEqual(backend(Manager(),version="2026.11.0").authorization_scope,
                         backend(Manager(),version="2028.1.0").authorization_scope)
    async def test_warning_still_required_on_future_version(self):
        m = Manager()
        m.accepted = False
        with self.assertRaisesRegex(Blocked,"warning_not_accepted"):
            await backend(m,version="2028.1.0").snapshot()

class NativeDomainRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_hyphen_does_not_block_unrelated_registration(self):
        for kind, version in (("marketplace","2026.11.3"),("hacs","2.0.5")):
            m = Manager()
            m.repositories.list_all.append(NS(data=NS(
                id="2",full_name="Other/Legacy",category="integration",
                domain="legacy-domain",installed=True)))
            async def domains():
                return {"legacy-domain","another_domain"}
            adapter = backend(m,kind=kind,version=version,domains=domains)
            inventory = await adapter.snapshot()
            self.assertEqual(inventory.entries[0].domain,"legacy-domain")
            report = await Reconciler(adapter,MemoryJournal()).run([candidate()],register=True)
            self.assertEqual(report.outcomes[0].status,"registered")
            self.assertTrue(m.repositories.list_all[0].data.installed)
    async def test_native_unsafe_domains_still_block(self):
        for domain in ("../escape","some/path","a.b","a\\b","bad domain"):
            m = Manager()
            m.repositories.list_all.append(NS(data=NS(
                id="2",full_name="Other/Legacy",category="integration",
                domain=domain,installed=True)))
            with self.assertRaisesRegex(Blocked,"invalid_native_domain"):
                await backend(m).snapshot()
            self.assertFalse(m.writes)
    async def test_new_candidate_domain_remains_strict(self):
        result = plan([candidate(domain="new-domain")],state(),{})
        self.assertEqual(result[0].reason,"invalid_candidate")
