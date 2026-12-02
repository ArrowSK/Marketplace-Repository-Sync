import unittest
from dataclasses import replace
from custom_components.marketplace_sync.registration import Reconciler, MemoryJournal
from test_registration import Fake, candidate
from test_runtime import C, make_runtime

class SelectedRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_targeted_retry_writes_only_selected(self):
        backend=Fake()
        report=await Reconciler(backend,MemoryJournal()).run(
            [candidate(),candidate(2,"Owner/Two","two")],register=True,target=(2,"Owner/Two"))
        self.assertEqual(backend.writes,[2])
        self.assertEqual([o.status for o in report.outcomes],["ready","registered"])

    async def test_target_does_not_override_domain_conflict(self):
        backend=Fake()
        report=await Reconciler(backend,MemoryJournal()).run(
            [candidate(),candidate(2,"Owner/Two","one")],register=True,target=(2,"Owner/Two"))
        self.assertFalse(backend.writes)
        self.assertTrue(all(o.status=="review" for o in report.outcomes))

    async def test_runtime_requires_matching_selected_identity(self):
        async def discover(*args):return (C,replace(C,repository_id=2,full_name="ArrowSK/Two",domain="two"))
        runtime, backend, _=make_runtime(discover=discover)
        await runtime.run(write=False)
        await runtime.authorize("admin")
        target=await runtime.repository_target("admin","ArrowSK/Two")
        self.assertEqual(target,(2,"ArrowSK/Two"))
        status=await runtime.run(write=True,user_id="admin",target=(3,"ArrowSK/Two"))
        self.assertEqual(status.error,"repository_selection_changed")
        self.assertEqual(backend.writes,0)
        status=await runtime.run(write=True,user_id="admin",target=target)
        self.assertEqual(status.registered,1)
        self.assertEqual(backend.entries[0].repository_id,2)

    async def test_selected_review_cannot_be_forced(self):
        review=replace(C,status="review",reason="missing_hacs_manifest",domain=None,category=None)
        async def discover(*args):return (review,)
        runtime,backend,_=make_runtime(discover=discover)
        await runtime.run(write=False)
        await runtime.authorize("admin")
        result=await runtime.run(write=True,user_id="admin",target=(C.repository_id,C.full_name))
        self.assertEqual(result.review,1)
        self.assertEqual(backend.writes,0)

    async def test_result_selection_pins_identity_from_same_snapshot(self):
        runtime,_,_=make_runtime()
        await runtime.run(write=False)
        rows,fresh=await runtime.repository_results("admin",include_targets=True)
        self.assertTrue(fresh)
        self.assertEqual(rows[0]["repository_id"],C.repository_id)
        plain,_=await runtime.repository_results("admin")
        self.assertNotIn("repository_id",plain[0])
