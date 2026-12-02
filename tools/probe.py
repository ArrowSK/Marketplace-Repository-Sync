"""Checkpoint 1: a development-only native store protocol probe."""
import argparse
import asyncio
import getpass
import json
import re
import sys
import unittest
from urllib.parse import urlsplit, urlunsplit

CATEGORIES = {"integration", "plugin", "theme", "template"}
LEGACY = CATEGORIES | {"appdaemon", "python_script"}


class Refused(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def repo_name(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", value):
        raise ValueError("Use a GitHub owner/repository name.")
    if value.split("/")[1] in {".", ".."}:
        raise ValueError("Invalid repository name.")
    return value


def endpoint(url, insecure=False):
    p = urlsplit(url)
    if (p.scheme not in {"https", "http"} or not p.hostname
            or p.username or p.password or p.query or p.fragment
            or p.path not in {"", "/"}):
        raise ValueError("Use the HA origin only, without credentials or path.")
    if p.scheme == "http" and p.hostname not in {"localhost", "127.0.0.1", "::1"} and not insecure:
        raise ValueError("HTTPS required; HTTP exposes credentials.")
    return urlunsplit(("wss" if p.scheme == "https" else "ws", p.netloc,
                       "/api/websocket", "", ""))


def result(response):
    if response.get("type") != "result":
        raise Refused("unexpected_response")
    if response.get("success") is True:
        return response.get("result")
    raise Refused(str(response.get("error", {}).get("code", "unknown_error")))


def find_repo(rows, name):
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("full_name"), str)
        for row in rows
    ):
        raise Refused("invalid_list")
    matches = [r for r in rows if r["full_name"].casefold() == name.casefold()]
    if len(matches) > 1:
        raise Refused("duplicate_entries")
    return matches[0] if matches else None


async def probe(call, name, category=None, register=False):
    """Only list, info, detect and explicitly authorized add are reachable."""
    backend = "marketplace"
    try:
        rows = await call("marketplace/repositories/list")
    except Refused as exc:
        if exc.code != "unknown_command":
            raise
        backend = "hacs"
        rows = await call("hacs/repositories/list")
    found = find_repo(rows, name)
    report = {"backend": backend, "repository": name}
    if found:
        return {**report, "status": "already_registered", "installed": found.get("installed"),
                "category": found.get("category")}
    if backend == "marketplace":
        info = await call("marketplace/info")
        if not isinstance(info, dict):
            raise Refused("invalid_info")
        if info.get("warning_accepted") is not True:
            raise Refused("warning_not_accepted")
        if info.get("github_connected") is not True:
            raise Refused("github_not_connected")
        detected = await call("marketplace/repositories/detect", repository=name)
        choices = detected.get("categories") if isinstance(detected, dict) else None
        if not isinstance(choices, list) or any(
                not isinstance(c, str) or c not in CATEGORIES for c in choices):
            raise Refused("invalid_categories")
        if len(choices) != 1 or (category is not None and category != choices[0]):
            return {**report, "status": "review_required", "categories": choices}
        category = choices[0]
    elif category not in LEGACY:
        return {**report, "status": "explicit_category_required"}
    report["category"] = category
    if not register:
        return {**report, "status": "preview_only"}
    await call(backend + "/repositories/add", repository=name, category=category)
    found = find_repo(await call(backend + "/repositories/list"), name)
    if not found or found.get("category") != category or found.get("installed") is not False:
        raise Refused("registration_unverified_do_not_retry_blindly")
    return {**report, "status": "registered_uninstalled"}


async def live(args):
    import aiohttp

    from yarl import URL
    url = endpoint(args.url, False)
    token = getpass.getpass("Temporary HA admin token: ")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
        async with session.ws_connect(url, max_msg_size=32 * 1024 * 1024) as ws:
            async def receive():
                return await asyncio.wait_for(ws.receive_json(), timeout=60)
            if ws._response.url.origin() != URL(url).origin():
                raise Refused("redirected_endpoint")
            hello = await receive()
            if hello.get("type") != "auth_required":
                raise Refused("unexpected_auth_handshake")
            await ws.send_json({"type": "auth", "access_token": token})
            del token
            auth = await receive()
            if auth.get("type") != "auth_ok":
                raise Refused("authentication_failed")
            counter = 0

            async def call(command, **fields):
                nonlocal counter
                counter += 1
                await ws.send_json({"id": counter, "type": command, **fields})
                while True:
                    message = await receive()
                    if message.get("id") == counter:
                        return result(message)

            report = await probe(call, args.repository, args.category, args.register)
            report["ha_version"] = auth.get("ha_version", hello.get("ha_version"))
            print(json.dumps(report, indent=2))


class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_preview(self):
        calls = []
        async def call(command, **fields):
            calls.append(command)
            return {"marketplace/repositories/list": [],
                    "marketplace/info": {"warning_accepted": True, "github_connected": True},
                    "marketplace/repositories/detect": {"categories": ["integration"]}}[command]
        self.assertEqual((await probe(call, "owner/repo"))["status"], "preview_only")
        self.assertEqual(len(calls), 3)

    async def test_fallback_and_verify(self):
        calls = []
        async def call(command, **fields):
            calls.append(command)
            if command.startswith("marketplace/"):
                raise Refused("unknown_command")
            if command.endswith("/add"):
                return {}
            return [] if len(calls) == 2 else [
                {"full_name": "Owner/Repo", "category": "integration", "installed": False}]
        self.assertEqual((await probe(call, "owner/repo", "integration", True))["status"],
                         "registered_uninstalled")
        self.assertEqual(calls, ["marketplace/repositories/list", "hacs/repositories/list",
                                 "hacs/repositories/add", "hacs/repositories/list"])

    async def test_false_success(self):
        async def call(command, **fields):
            if command.startswith("marketplace/"):
                raise Refused("unknown_command")
            return {} if command.endswith("/add") else []
        with self.assertRaisesRegex(Refused, "registration_unverified"):
            await probe(call, "owner/repo", "integration", True)

    async def test_no_fallback_on_auth_error(self):
        calls = []
        async def call(command, **fields):
            calls.append(command)
            raise Refused("unauthorized")
        with self.assertRaisesRegex(Refused, "unauthorized"):
            await probe(call, "owner/repo")
        self.assertEqual(len(calls), 1)

    async def test_existing(self):
        async def call(command, **fields):
            self.assertTrue(command.endswith("/list"))
            return [{"full_name": "OWNER/REPO", "installed": True, "category": "integration"}]
        self.assertEqual((await probe(call, "owner/repo", register=True))["status"],
                         "already_registered")

    async def test_warning(self):
        async def call(command, **fields):
            return [] if command.endswith("/list") else {"warning_accepted": False}
        with self.assertRaisesRegex(Refused, "warning_not_accepted"):
            await probe(call, "owner/repo", register=True)

    def test_endpoint(self):
        self.assertEqual(endpoint("https://ha.example"), "wss://ha.example/api/websocket")
        with self.assertRaises(ValueError):
            endpoint("http://ha.example")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--url")
    parser.add_argument("--repository", type=repo_name)
    parser.add_argument("--category", choices=sorted(LEGACY))
    parser.add_argument("--register", action="store_true",
                        help="Register one repository on an isolated test instance only")
    parser.add_argument("--allow-insecure-http", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.self_test:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    if not args.url or not args.repository:
        parser.error("--url and --repository are required")
    if args.register:
        parser.error("Live probe is read-only; use the integration for authorized registration.")
    try:
        asyncio.run(live(args))
    except Refused as exc:
        print("Probe refused: " + exc.code, file=sys.stderr)
        return 1
    except Exception as exc:
        print("Probe failed: " + type(exc).__name__ + "; check state before retrying.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
