"""Offline catalogue parser, transport, membership and export tests."""
import json
import unittest
from unittest.mock import AsyncMock, patch

from custom_components.marketplace_sync.catalogue import (
    CatalogueClient, CatalogueEntry, catalogue_url, current_membership,
    export_catalogue, inspect_entry, parse_catalogue, scan_catalogues,
)
from custom_components.marketplace_sync.discovery import Candidate, DiscoveryError, HttpError, RateLimited
from custom_components.marketplace_sync.settings import parse_settings

URL = "https://raw.githubusercontent.com/Owner/Collection/main/catalogue.json"
URL2 = "https://raw.githubusercontent.com/Owner/Second/main/catalogue.json"
C = Candidate(11, "Developer/One", "candidate", "native_validation_required", "integration", "one")
ROW = {"id": 11, "full_name": "Developer/One"}


def body(*entries):
    return json.dumps({"version": 1, "repositories": list(entries)}).encode()


class Transport:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    async def get(self, url, headers):
        self.calls.append((url, dict(headers)))
        return next(self.responses)


class ParserTests(unittest.TestCase):
    def test_string_and_object(self):
        self.assertEqual(parse_catalogue(body("Owner/One", {"repository":"Other/Two","id":9,"category":"theme"})),
                         (CatalogueEntry("Owner/One"), CatalogueEntry("Other/Two", 9, "theme")))

    def test_invalid_schema(self):
        for raw in (b'{"version":true,"repositories":[]}',
                    b'{"version":2,"repositories":[]}',
                    b'{"version":1,"version":1,"repositories":[]}',
                    b'{"version":1,"repositories":[],"other":0}',
                    b'not-json', b'\xff', b'x' * (256*1024+1)):
            with self.subTest(raw=raw[:40]), self.assertRaises(DiscoveryError):
                parse_catalogue(raw)

    def test_invalid_entries_and_duplicates(self):
        cases = [
            ("Owner/One","owner/one"), ("Owner/..",),
            ({"repository":"Owner/One","id":True},),
            ({"repository":"Owner/One","id":1},{"repository":"Owner/Two","id":1}),
            ({"repository":"Owner/One","category":"addon"},),
            ({"repository":"Owner/One","url":"https://example.com"},),
            ("https://example.com/catalogue.json",),
        ]
        for entries in cases:
            with self.subTest(entries=entries), self.assertRaises(DiscoveryError):
                parse_catalogue(body(*entries))

    def test_entry_limit(self):
        with self.assertRaises(DiscoveryError):
            parse_catalogue(body(*[f"Owner/R{i}" for i in range(501)]))

    def test_url_allowlist(self):
        self.assertEqual(catalogue_url(URL), URL)
        for url in ["http://raw.githubusercontent.com/Owner/Repo/main/x.json",
                    "https://raw.githubusercontent.com.evil.test/Owner/Repo/main/x.json",
                    "https://raw.githubusercontent.com@127.0.0.1/a/b/c/x.json",
                    "https://raw.githubusercontent.com:443/Owner/Repo/main/x.json",
                    "https://raw.githubusercontent.com/Owner/Repo/main/../x.json",
                    "https://raw.githubusercontent.com/Owner/Repo/main/%2e%2e/x.json",
                    URL+"?token=abc", URL+"#fragment", URL+"\n",
                    "https://192.168.1.1/Owner/Repo/main/x.json",
                    "https://raw.githubusercontent.com/Owner/Repo/main/x.yaml"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                catalogue_url(url)

    def test_settings_catalogue_only_and_mixed(self):
        only = parse_settings({"catalogues":URL,"topic":"ha","include_forks":False})
        self.assertEqual(only.catalogues, (URL,))
        self.assertEqual(only.subscriptions, ())
        self.assertFalse(only.include_forks)
        self.assertEqual(only.topic, "ha")
        mixed = parse_settings({"sources":"Owner","catalogues":URL+"\n"+URL})
        self.assertEqual(len(mixed.subscriptions), 1)
        self.assertEqual(mixed.catalogues, (URL,))
        self.assertNotEqual(mixed.fingerprint, parse_settings({"sources":"Owner"}).fingerprint)
        self.assertNotEqual(only.fingerprint, parse_settings({"catalogues":URL,"topic":"other","include_forks":False}).fingerprint)

    def test_settings_invalid(self):
        for data in ({"catalogues":"http://example.com/a.json"},
                     {"catalogues":URL,"topic":"bad topic"},
                     {"sources":"\n".join(f"Owner{i}" for i in range(20)),"catalogues":URL}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_settings(data)

    def test_export_roundtrip_and_conflicts(self):
        other = Candidate(12,"Other/Two","candidate","native_validation_required","integration","two")
        conflict = Candidate(13,"Other/Three","candidate","native_validation_required","integration","two")
        result = export_catalogue([C,C,other,conflict])
        self.assertEqual(parse_catalogue(json.dumps(result).encode()), (CatalogueEntry("Developer/One",11,"integration"),))


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_conditional_and_no_credentials(self):
        transport = Transport([(200,{"ETag":"abc"},body("Owner/One")),
                               (304,{},b""), (500,{},b"")])
        loader = CatalogueClient(transport)
        first = await loader.get(URL)
        self.assertEqual(await loader.get(URL), first)
        self.assertEqual(transport.calls[1][1]["If-None-Match"],"abc")
        self.assertTrue(all("Authorization" not in h for _,h in transport.calls))
        with self.assertRaises(HttpError):
            await loader.get(URL)

    async def test_rate_limit_and_redirect(self):
        for status, headers, error in [(429,{},RateLimited),(403,{"Retry-After":"60"},RateLimited),
                                        (302,{"Location":"https://127.0.0.1/"},HttpError),
                                        (304,{},HttpError)]:
            loader = CatalogueClient(Transport([(status,headers,b"")]))
            with self.assertRaises(error):
                await loader.get(URL)

    async def test_pinned_identity_mismatch(self):
        settings = parse_settings({"catalogues":URL})
        client = AsyncMock()
        client.get.return_value = ROW
        with self.assertRaisesRegex(DiscoveryError,"id_changed"):
            await inspect_entry(client,CatalogueEntry("Developer/One",99),settings)
        with self.assertRaisesRegex(DiscoveryError,"name_changed"):
            await inspect_entry(client,CatalogueEntry("Developer/Old"),settings)

    async def test_category_mismatch(self):
        settings = parse_settings({"catalogues":URL})
        with patch("custom_components.marketplace_sync.catalogue.classify",new=AsyncMock(return_value=C)):
            result = await inspect_entry(None,CatalogueEntry("Developer/One",11,"theme"),settings,ROW)
        self.assertEqual(result.status,"review")
        self.assertEqual(result.reason,"catalogue_category_mismatch")

    async def test_membership_changed(self):
        settings = parse_settings({"catalogues":URL})
        loader = AsyncMock()
        loader.get.side_effect = [(CatalogueEntry("Developer/One",11),), ()]
        with patch("custom_components.marketplace_sync.catalogue.classify",new=AsyncMock(return_value=C)):
            self.assertTrue(await current_membership(None,loader,settings,C,ROW))
            self.assertFalse(await current_membership(None,loader,settings,C,ROW))

    async def test_mixed_membership_conflicting_hint(self):
        settings = parse_settings({"sources":"Developer","catalogues":URL})
        loader = AsyncMock()
        loader.get.return_value = (CatalogueEntry("Developer/One",11,"plugin"),)
        with patch("custom_components.marketplace_sync.catalogue.classify",new=AsyncMock(return_value=C)):
            self.assertFalse(await current_membership(None,loader,settings,C,ROW))

    async def test_catalogue_total_bound(self):
        settings = parse_settings({"catalogues":URL+"\n"+URL2})
        loader = AsyncMock()
        loader.get.side_effect = [tuple(CatalogueEntry(f"Owner/R{i}") for i in range(300)),
                                  tuple(CatalogueEntry(f"Other/R{i}") for i in range(201))]
        with patch("custom_components.marketplace_sync.catalogue.inspect_entry",new=AsyncMock(return_value=C)):
            with self.assertRaisesRegex(DiscoveryError,"total_limit"):
                await scan_catalogues(None,loader,settings)

    async def test_shared_filters(self):
        settings = parse_settings({"catalogues":URL,"topic":"ha","exclude":"Developer/One","include_forks":False})
        with patch("custom_components.marketplace_sync.catalogue.classify",new=AsyncMock(return_value=C)) as classify:
            await inspect_entry(None,CatalogueEntry("Developer/One"),settings,ROW)
            source = classify.call_args.args[2]
            self.assertEqual(source.required_topic,"ha")
            self.assertFalse(source.include_forks)
            self.assertIn("developer/one",source.excluded)
