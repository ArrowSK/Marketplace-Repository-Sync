import unittest
from custom_components.marketplace_sync.discovery import GitHub, RateLimited, Subscription, scan, classify
from custom_components.marketplace_sync.request_cache import RequestCache
from custom_components.marketplace_sync.registration import Reconciler, MemoryJournal, Blocked
from custom_components.marketplace_sync.review import render_rows
from test_discovery import Fake, repo, integration_content
from test_runtime import Store, make_runtime, C
from test_registration import Manager, backend, candidate

class Clock:
    def __init__(self): self.now=100000
    def __call__(self): return self.now

class BudgetTransport(Fake):
    def __init__(self, rows, content, clock):
        super().__init__(rows,content)
        self.clock=clock
        self.remaining=60
    async def get(self,url,headers):
        if not self.remaining:
            return 403,{"X-RateLimit-Remaining":"0","X-RateLimit-Reset":str(self.clock.now+3600)},b""
        self.remaining-=1
        status,h,body=await super().get(url,headers)
        return status,{**h,"X-RateLimit-Remaining":str(self.remaining),"X-RateLimit-Reset":str(self.clock.now+3600)},body

class RequestCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_nine_repositories_fit_unauthenticated_budget(self):
        clock=Clock(); store=Store()
        rows=[repo("Repo"+str(i),i,pushed_at="2026-12-02T00:00:00Z") for i in range(1,10)]
        content={}
        for i in range(1,10):
            content.update(integration_content("Repo"+str(i),"domain"+str(i)))
        transport=BudgetTransport(rows,content,clock)
        cache=RequestCache(store,False,clock)
        client=GitHub(transport,request_cache=cache)
        result=await scan(client,Subscription("Owner"))
        self.assertEqual(len(result),9)
        self.assertEqual(len(transport.calls),28)
        await cache.save()
        restarted=RequestCache(store,False,clock);await restarted.load()
        client=GitHub(transport,cache_entries=0,request_cache=restarted)
        self.assertEqual(await scan(client,Subscription("Owner")),result)
        self.assertEqual(len(transport.calls),29)
        for row,c in zip(rows,result):
            self.assertEqual(await classify(client,row,Subscription("Owner"),fresh=True),c)
        self.assertEqual(len(transport.calls),38)
        self.assertEqual(transport.remaining,22)
        self.assertNotIn("Owner/Repo",str(store.data))
    async def test_changed_tree_never_reuses_old_classification_for_write(self):
        clock=Clock();cache=RequestCache(Store(),False,clock)
        row=repo(pushed_at="2026-12-02T00:00:00Z")
        transport=Fake([row],integration_content())
        client=GitHub(transport,request_cache=cache)
        previous=await classify(client,row,Subscription("Owner"))
        from test_discovery import tree, entry, C as SHA_C
        transport.content["/repos/Owner/One/git/trees/main?recursive=1"]=tree(entry("repository.yaml",SHA_C))
        self.assertEqual(await classify(client,row,Subscription("Owner")),previous)
        self.assertEqual((await classify(client,row,Subscription("Owner"),fresh=True)).reason,"app_repository")
    async def test_backoff_persists_and_manual_retries_do_not_extend(self):
        clock=Clock();store=Store();cache=RequestCache(store,False,clock)
        cache.limited(RateLimited(reset=str(clock.now+600)))
        retry=cache.retry_at
        await cache.save()
        restarted=RequestCache(store,False,clock);await restarted.load()
        self.assertEqual(restarted.retry_at,retry)
        for _ in range(3):
            with self.assertRaises(RateLimited) as ctx: restarted.check()
            restarted.limited(ctx.exception)
            self.assertEqual(restarted.retry_at,retry)
        clock.now=retry+1
        restarted.check()
        self.assertTrue(restarted.pending)
    async def test_incomplete_scan_keeps_progress(self):
        clock=Clock();store=Store();cache=RequestCache(store,False,clock)
        row=repo(pushed_at="2026-12-02T00:00:00Z")
        fake=Fake([row],integration_content())
        client=GitHub(fake,request_cache=cache)
        cache.begin_scan()
        result=await classify(client,row,Subscription("Owner"))
        await cache.save()
        second=RequestCache(store,False,clock);await second.load()
        self.assertEqual(await classify(GitHub(fake,request_cache=second),row,Subscription("Owner")),result)
        self.assertEqual(len(fake.calls),3)
    async def test_removed_repository_cache_pruned(self):
        cache=RequestCache(Store(),False,Clock())
        row=repo(pushed_at="2026-12-02T00:00:00Z")
        client=GitHub(Fake([row],integration_content()),request_cache=cache)
        await classify(client,row,Subscription("Owner"))
        self.assertEqual(len(cache.rows),1)
        cache.begin_scan();cache.finish_scan()
        self.assertEqual(len(cache.rows),0)
    async def test_preflight_quota_does_not_create_pending_hold(self):
        m=Manager();journal=MemoryJournal()
        async def limited(c):raise RateLimited("60")
        report=await Reconciler(backend(m,identity=limited),journal).run([candidate()],register=True)
        self.assertEqual(report.outcomes[0].status,"deferred")
        self.assertIsNotNone(report.rate_limit)
        self.assertEqual(await journal.load(),{})
        self.assertFalse(m.writes)
    async def test_native_validation_checks_identity_once(self):
        m=Manager();calls=[]
        async def identity(c):calls.append(c);return True
        report=await Reconciler(backend(m,identity=identity),MemoryJournal()).run([candidate()],register=True)
        self.assertEqual(report.outcomes[0].status,"registered")
        self.assertEqual(len(calls),1)
    async def test_review_results_survive_restart(self):
        from dataclasses import replace
        store=Store()
        review=replace(C,repository_id=2,full_name="ArrowSK/Review",status="review",reason="missing_hacs_manifest",domain=None,category=None)
        async def discover(*args):return (C,review)
        runtime,m,consent=make_runtime(discover=discover,discovery_store=store)
        await runtime.authorize("admin")
        await runtime.run(write=True)
        new,_,_=make_runtime(store=consent,discovery_store=store)
        await new.load()
        rows,fresh=await new.repository_results("admin")
        self.assertTrue(fresh)
        self.assertEqual([x["status"] for x in rows],["review","registered"])
        self.assertIn("https://github.com/ArrowSK/Review",render_rows(rows))
        with self.assertRaises(Blocked): await new.repository_results("not-admin")

    async def test_unrelated_candidate_continues_after_review(self):
        from test_registration import Fake
        class Mixed(Fake):
            async def validate(self,c):
                if c.repository_id==1:
                    raise Blocked("native_category_mismatch")
        m=Mixed()
        result=await Reconciler(m,MemoryJournal()).run([candidate(),candidate(2,"Owner/Two","two")],register=True)
        self.assertFalse(result.halted)
        self.assertEqual([o.status for o in result.outcomes],["review","registered"])
        self.assertEqual(m.writes,[2])
