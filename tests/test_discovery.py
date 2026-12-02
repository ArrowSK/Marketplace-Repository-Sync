"""Network-free tests for checkpoint 2."""
import base64
import json
import unittest

from custom_components.marketplace_sync.discovery import (
    DiscoveryError, GitHub, RateLimited, Subscription, scan, repositories,
)

A = "a" * 40
B = "b" * 40
C = "c" * 40


def repo(name="One", rid=1, **overrides):
    return dict(id=rid, full_name="Owner/" + name, default_branch="main",
                private=False, archived=False, disabled=False, fork=False,
                topics=["marketplace-sync"], **{}) | overrides


def entry(path, sha=A, mode="100644"):
    return {"path": path, "sha": sha, "type": "blob", "mode": mode}


def blob(sha, value):
    body = json.dumps(value).encode()
    return {"sha": sha, "size": len(body), "encoding": "base64",
            "content": base64.b64encode(body).decode()}


def tree(*entries, truncated=False):
    return {"truncated": truncated, "tree": list(entries)}


class Fake:
    def __init__(self, rows, content=None):
        self.rows = rows
        self.content = content or {}
        self.calls = []
        self.override = None
        self.conditional = False

    async def get(self, url, headers):
        self.calls.append((url, dict(headers)))
        if self.override:
            return self.override
        if self.conditional and "If-None-Match" in headers:
            return 304, {}, b""
        if "/users/" in url or "/orgs/" in url:
            page = int(url.split("page=")[-1])
            value = self.rows[(page-1)*100:page*100]
        else:
            value = self.content[url.split("api.github.com")[1]]
        return 200, {"ETag": '"test"'}, json.dumps(value).encode()


def integration_content(name="One", domain="demo"):
    p = "/repos/Owner/" + name
    return {
        p + "/git/trees/main?recursive=1": tree(
            entry("hacs.json"), entry(f"custom_components/{domain}/manifest.json", B),
            entry(f"custom_components/{domain}/__init__.py", C)),
        p + "/git/blobs/" + A: blob(A, {"name": "Demo"}),
        p + "/git/blobs/" + B: blob(B, {"domain": domain, "version": "1.0", "name": "Demo"}),
    }


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_integration_and_etag(self):
        fake = Fake([repo()], integration_content())
        client = GitHub(fake)
        result = await scan(client, Subscription("Owner"))
        self.assertEqual((result[0].status, result[0].category, result[0].domain),
                         ("candidate", "integration", "demo"))
        fake.conditional = True
        self.assertEqual(await scan(client, Subscription("Owner")), result)
        self.assertTrue(all("If-None-Match" in h for _, h in fake.calls[-4:]))

    async def test_pagination_org(self):
        fake = Fake([repo(str(i), i) for i in range(1, 102)])
        result = await repositories(GitHub(fake), Subscription("Owner", "org"))
        self.assertEqual(len(result), 101)
        self.assertEqual(len(fake.calls), 2)
        self.assertIn("/orgs/Owner/", fake.calls[0][0])
        self.assertIn("type=public&", fake.calls[0][0])

    async def test_user_listing_query(self):
        fake = Fake([])
        await repositories(GitHub(fake), Subscription("Owner"))
        self.assertIn("/users/Owner/repos?type=owner&", fake.calls[0][0])

    async def test_page_bound(self):
        fake = Fake([repo(str(i), i) for i in range(1, 101)])
        with self.assertRaises(DiscoveryError):
            await repositories(GitHub(fake), Subscription("Owner"), max_pages=1)

    async def test_duplicate_identity_fails(self):
        fake = Fake([repo(), repo("Other")])
        with self.assertRaises(DiscoveryError):
            await repositories(GitHub(fake), Subscription("Owner"))

    async def test_filter(self):
        rows = [repo("Private", 1, private=True), repo("Archived", 2, archived=True),
                repo("Fork", 3, fork=True), repo("NoTopic", 4, topics=[]),
                repo("Excluded", 5)]
        fake = Fake(rows)
        result = await scan(GitHub(fake), Subscription("Owner", required_topic="marketplace-sync",
                            include_forks=False, excluded=frozenset({"owner/excluded"})))
        self.assertEqual([x.status for x in result], ["skipped"] * 5)
        self.assertEqual(len(fake.calls), 1)

    async def test_domain_conflict(self):
        fake = Fake([repo(), repo("Two", 2)], integration_content() | integration_content("Two"))
        result = await scan(GitHub(fake), Subscription("Owner"))
        self.assertEqual([x.reason for x in result], ["domain_conflict"] * 2)

    async def test_categories(self):
        for category, filename, path in [("plugin", "card.js", "dist/card.js"),
                ("theme", None, "themes/blue.yaml"), ("template", "helper.jinja", "helper.jinja")]:
            with self.subTest(category=category):
                manifest = {"name": "Example"}
                if filename:
                    manifest["filename"] = filename
                p = "/repos/Owner/One"
                fake = Fake([repo()], {p+"/git/trees/main?recursive=1": tree(entry("hacs.json"), entry(path, B)),
                                      p+"/git/blobs/"+A: blob(A, manifest)})
                result = await scan(GitHub(fake), Subscription("Owner"))
                self.assertEqual(result[0].category, category)

    async def test_truncated_and_addon(self):
        p = "/repos/Owner/One/git/trees/main?recursive=1"
        for value, expected in [(tree(truncated=True), "review"),
                               (tree(entry("repository.yaml")), "skipped")]:
            fake = Fake([repo()], {p: value})
            self.assertEqual((await scan(GitHub(fake), Subscription("Owner")))[0].status, expected)

    async def test_rate_limit(self):
        fake = Fake([])
        fake.override = (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "123"}, b"")
        with self.assertRaises(RateLimited) as ctx:
            await scan(GitHub(fake), Subscription("Owner"))
        self.assertEqual(ctx.exception.reset, "123")

    async def test_root_integration(self):
        p = "/repos/Owner/One"
        fake = Fake([repo()], {p+"/git/trees/main?recursive=1": tree(
            entry("hacs.json"), entry("manifest.json", B), entry("__init__.py", C)),
            p+"/git/blobs/"+A: blob(A, {"name":"Root","content_in_root": True}),
            p+"/git/blobs/"+B: blob(B, {"name":"Root","domain":"root","version":"1"})})
        self.assertEqual((await scan(GitHub(fake), Subscription("Owner")))[0].domain, "root")

    async def test_malformed_manifest_and_ambiguous(self):
        for value in [{"name": "Demo", "filename": "../bad.js"}, {"name":"Demo","filename":"card.js"}]:
            p = "/repos/Owner/One"
            fake = Fake([repo()], {p+"/git/trees/main?recursive=1": tree(
                entry("hacs.json"), entry("card.js", B), entry("themes/x.yaml", C)),
                p+"/git/blobs/"+A: blob(A, value)})
            self.assertEqual((await scan(GitHub(fake), Subscription("Owner")))[0].status, "review")

    def test_bad_subscription(self):
        with self.assertRaises(ValueError):
            Subscription("../wrong")


if __name__ == "__main__":
    unittest.main()
