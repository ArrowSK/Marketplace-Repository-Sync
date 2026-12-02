"""Read-only public GitHub repository discovery; no Home Assistant dependencies."""
from __future__ import annotations

import base64
import binascii
from collections import OrderedDict, Counter
from dataclasses import dataclass, replace
import json
import re
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
NAME = re.compile(r"[A-Za-z0-9_.-]+")
DOMAIN = re.compile(r"[a-z0-9_]+")
SHA = re.compile(r"[a-f0-9]{40}")
API = "https://api.github.com"
MAX_BODY = 8 * 1024 * 1024
MAX_MANIFEST = 64 * 1024


class DiscoveryError(Exception):
    """A scan cannot safely use the response."""


class RateLimited(DiscoveryError):
    def __init__(self, retry_after: str | None = None, reset: str | None = None):
        super().__init__("GitHub rate limit; defer the scan")
        self.retry_after = retry_after
        self.reset = reset


class HttpError(DiscoveryError):
    def __init__(self, status: int):
        super().__init__(f"GitHub HTTP {status}")
        self.status = status


class Transport(Protocol):
    async def get(self, url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        ...


class AiohttpTransport:
    """Use a caller-owned aiohttp session, with bounded reads and no redirects."""

    def __init__(self, session):
        self.session = session

    async def get(self, url, headers):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc not in
                {"api.github.com", "raw.githubusercontent.com", "data-v2.hacs.xyz"}
                or parsed.fragment or any(ord(c) < 33 for c in url)):
            raise DiscoveryError("Untrusted HTTP destination")
        if parsed.netloc != "api.github.com" and any(k.casefold() == "authorization" for k in headers):
            raise DiscoveryError("Credential destination refused")
        import aiohttp

        headers = {**headers, "Accept-Encoding": "identity"}
        async with self.session.get(url, headers=headers, allow_redirects=False,
                                    auto_decompress=False,
                                    timeout=aiohttp.ClientTimeout(total=30)) as response:
            if response.status != 200:
                return response.status, dict(response.headers), b""
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise DiscoveryError("Unexpected compressed response")
            chunks = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                chunks.extend(chunk)
                if len(chunks) > MAX_BODY:
                    raise DiscoveryError("GitHub response exceeds size limit")
            return response.status, dict(response.headers), bytes(chunks)


class GitHub:
    """Conditional GET cache, scoped to one client and credential."""

    def __init__(self, transport: Transport, token: str | None = None, cache_entries=128, request_cache=None):
        if not 0 <= cache_entries <= 1024:
            raise ValueError("Invalid cache capacity")
        self.transport = transport
        self._token = token
        self.request_cache = request_cache
        self.cache_entries = cache_entries
        self._cache: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
        self._cache_bytes = 0

    def clear_cache(self):
        """Release temporary response bodies after a scan."""
        self._cache.clear()
        self._cache_bytes = 0

    async def get(self, path: str) -> Any:
        if not path.startswith("/") or path.startswith("//") or "\\" in path:
            raise ValueError("Expected relative GitHub API path")
        headers = {"Accept": "application/vnd.github+json",
                   "Cache-Control": "no-cache",
                   "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "Marketplace-Repository-Sync"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        cached = self._cache.get(path)
        if cached:
            headers["If-None-Match"] = cached[0]
        if self.request_cache is not None:
            self.request_cache.check()
        status, response_headers, body = await self.transport.get(API + path, headers)
        h = {key.lower(): value for key, value in response_headers.items()}
        if status == 429 or (status == 403 and (
            h.get("x-ratelimit-remaining") == "0" or "retry-after" in h
        )):
            exc = RateLimited(h.get("retry-after"), h.get("x-ratelimit-reset"))
            if self.request_cache is not None:
                self.request_cache.limited(exc)
            raise exc
        if self.request_cache is not None:
            self.request_cache.observe(h)
        if status == 304 and cached:
            self._cache.move_to_end(path)
            body = cached[1]
        elif status != 200:
            raise HttpError(status)
        if len(body) > MAX_BODY:
            raise DiscoveryError("GitHub response exceeds size limit")
        try:
            data = json.loads(body)
        except (ValueError, UnicodeError) as exc:
            raise DiscoveryError("Invalid GitHub JSON") from exc
        if status == 200:
            old = self._cache.pop(path, None)
            if old:
                self._cache_bytes -= len(old[1])
            if h.get("etag") and self.cache_entries:
                self._cache[path] = (h["etag"], body)
                self._cache_bytes += len(body)
                while len(self._cache) > self.cache_entries or self._cache_bytes > MAX_BODY:
                    _, evicted = self._cache.popitem(last=False)
                    self._cache_bytes -= len(evicted[1])
        return data


@dataclass(frozen=True)
class Subscription:
    owner: str
    kind: str = "user"
    required_topic: str | None = None
    include_forks: bool = True
    excluded: frozenset[str] = frozenset()

    def __post_init__(self):
        if not OWNER.fullmatch(self.owner) or self.kind not in {"user", "org"}:
            raise ValueError("Invalid GitHub subscription")
        if self.required_topic is not None and not re.fullmatch(
                r"[a-z0-9][a-z0-9-]{0,49}", self.required_topic):
            raise ValueError("Invalid GitHub topic")


@dataclass(frozen=True)
class Candidate:
    repository_id: int
    full_name: str
    status: str
    reason: str
    category: str | None = None
    domain: str | None = None


def _identity(row, owner):
    if not isinstance(row, dict):
        raise DiscoveryError("Malformed repository metadata")
    rid, full = row.get("id"), row.get("full_name")
    if type(rid) is not int or not 0 < rid < 10**24 or not isinstance(full, str):
        raise DiscoveryError("Missing repository identity")
    parts = full.split("/")
    if (len(parts) != 2 or parts[0].casefold() != owner.casefold()
            or len(parts[1]) > 100 or not NAME.fullmatch(parts[1]) or parts[1] in {".", ".."}):
        raise DiscoveryError("Unexpected repository owner or name")
    return rid, full


async def repositories(client: GitHub, source: Subscription, max_pages=100):
    """Return all pages or raise; never silently truncate a subscription."""
    if not 1 <= max_pages <= 1000:
        raise ValueError("Invalid page bound")
    prefix = "users" if source.kind == "user" else "orgs"
    repo_type = "owner" if source.kind == "user" else "public"
    seen = set()
    rows = []
    for page in range(1, max_pages + 1):
        batch = await client.get(
            f"/{prefix}/{source.owner}/repos?type={repo_type}&sort=full_name&direction=asc&per_page=100&page={page}"
        )
        if not isinstance(batch, list) or len(batch) > 100:
            raise DiscoveryError("Malformed repository listing")
        for row in batch:
            rid, full = _identity(row, source.owner)
            if rid in seen:
                raise DiscoveryError("Repository listing changed during pagination; retry")
            seen.add(rid)
            rows.append({k: row[k] for k in ("id", "full_name", "private", "visibility",
                        "archived", "disabled", "fork", "topics", "default_branch", "pushed_at") if k in row})
        if len(batch) < 100:
            return rows
    raise DiscoveryError("Pagination limit reached; scan incomplete")


def _filter(row, source):
    for flag in ("private", "archived", "disabled", "fork"):
        if type(row.get(flag)) is not bool:
            return "metadata_incomplete"
    if row["private"] or row.get("visibility", "public") != "public":
        return "not_public"
    if row["archived"] or row["disabled"]:
        return "archived_or_disabled"
    if row["fork"] and not source.include_forks:
        return "fork_excluded"
    if row["full_name"].casefold() in {v.casefold() for v in source.excluded}:
        return "explicitly_excluded"
    if source.required_topic:
        topics = row.get("topics")
        if not isinstance(topics, list) or source.required_topic not in topics:
            return "topic_missing"
    return None


def _tree_files(data):
    if not isinstance(data, dict) or data.get("truncated") is not False or not isinstance(data.get("tree"), list):
        raise DiscoveryError("Incomplete or malformed repository tree")
    files = {}
    for entry in data["tree"]:
        if not isinstance(entry, dict):
            raise DiscoveryError("Malformed tree entry")
        if entry.get("type") == "blob" and entry.get("mode") in {"100644", "100755"}:
            path, sha = entry.get("path"), entry.get("sha")
            if (not isinstance(path, str) or not isinstance(sha, str) or not SHA.fullmatch(sha)
                    or path in files):
                raise DiscoveryError("Malformed or duplicate tree file")
            files[path] = sha
    return files


async def _manifest(client, prefix, sha):
    data = await client.get(f"{prefix}/git/blobs/{sha}")
    if not isinstance(data, dict) or data.get("encoding") != "base64":
        raise DiscoveryError("Unsupported manifest encoding")
    if data.get("sha") != sha or type(data.get("size")) is not int or not 0 <= data["size"] <= MAX_MANIFEST:
        raise DiscoveryError("Invalid manifest identity or size")
    try:
        raw = base64.b64decode("".join(data["content"].split()), validate=True)
        if len(raw) != data["size"]:
            raise ValueError("Size mismatch")
        value = json.loads(raw)
    except (KeyError, TypeError, AttributeError, ValueError, UnicodeError, binascii.Error) as exc:
        raise DiscoveryError("Malformed manifest") from exc
    if not isinstance(value, dict):
        raise DiscoveryError("Manifest must be an object")
    return value


async def classify(client, row, source, *, fresh=False):
    rid, full = _identity(row, source.owner)
    cache = getattr(client, "request_cache", None)
    key = tree_key = None
    pushed = row.get("pushed_at")
    def candidate(status, reason, category=None, domain=None):
        result = Candidate(rid, full, status, reason, category, domain)
        if cache is not None and key is not None and tree_key is not None and reason in (
                "native_validation_required","invalid_hacs_name","invalid_content_in_root",
                "invalid_filename","multiple_integration_manifests","invalid_integration_manifest",
                "ambiguous_category","unresolved_category","missing_hacs_manifest"):
            cache.remember(key,pushed,tree_key,result)
        return result
    if reason := _filter(row, source):
        return candidate("skipped", reason)
    branch = row.get("default_branch")
    if not isinstance(branch, str) or not branch or len(branch) > 255:
        return candidate("review", "missing_default_branch")
    if cache is not None:
        from .request_cache import metadata_key
        key = metadata_key(row,source)
        if not fresh and (hit := cache.lookup(key,pushed)) is not None:
            return hit
    prefix = "/repos/" + full
    try:
        tree = await client.get(f"{prefix}/git/trees/{quote(branch, safe='')}?recursive=1")
        files = _tree_files(tree)
        if cache is not None:
            from .request_cache import digest
            tree_key = digest(files)
            if (hit := cache.lookup(key,pushed,tree_key)) is not None:
                cache.remember(key,pushed,tree_key,hit)
                return hit
        if {"repository.yaml", "repository.yml", "repository.json"} & files.keys():
            return candidate("skipped", "app_repository")
        if "hacs.json" not in files:
            if any(p.startswith("custom_components/") and p.endswith("/manifest.json") for p in files):
                return candidate("review", "missing_hacs_manifest")
            return candidate("skipped", "no_hacs_manifest")
        hacs = await _manifest(client, prefix, files["hacs.json"])
        if not isinstance(hacs.get("name"), str) or not hacs["name"].strip():
            return candidate("review", "invalid_hacs_name")
        root = hacs.get("content_in_root", False)
        if type(root) is not bool:
            return candidate("review", "invalid_content_in_root")
        filename = hacs.get("filename")
        if filename is not None and (
            not isinstance(filename, str) or not NAME.fullmatch(filename) or filename in {".", ".."}
        ):
            return candidate("review", "invalid_filename")
        paths = [p for p in files if re.fullmatch(r"custom_components/[^/]+/manifest\.json", p)]
        if root and "manifest.json" in files:
            paths.append("manifest.json")
        if len(paths) > 1:
            return candidate("review", "multiple_integration_manifests")
        choices = []
        domain = None
        if paths:
            p = paths[0]
            m = await _manifest(client, prefix, files[p])
            domain = m.get("domain")
            if (not isinstance(domain, str) or not DOMAIN.fullmatch(domain)
                    or (p != "manifest.json" and domain != p.split("/")[1])
                    or (root and p != "manifest.json")
                    or not isinstance(m.get("version"), str) or not m["version"].strip()
                    or not isinstance(m.get("name"), str) or not m["name"].strip()
                    or p.rsplit("/", 1)[0] + "/__init__.py" not in files and p != "manifest.json"
                    or p == "manifest.json" and "__init__.py" not in files):
                return candidate("review", "invalid_integration_manifest")
            choices.append("integration")
        if filename and filename.endswith(".js") and (
                filename in files or "dist/" + filename in files):
            choices.append("plugin")
        elif not filename and not paths:
            slug = full.split("/")[1]
            if any(p in files for p in (slug + ".js", "dist/" + slug + ".js")):
                choices.append("plugin")
        if any(p.startswith("themes/") and p.endswith(".yaml") for p in files) or (
                root and filename and filename.endswith(".yaml") and filename in files):
            choices.append("theme")
        if filename and filename.endswith(".jinja") and filename in files:
            choices.append("template")
        if len(choices) != 1:
            return candidate("review", "ambiguous_category" if choices else "unresolved_category")
        return candidate("candidate", "native_validation_required", choices[0], domain)
    except RateLimited:
        raise
    except HttpError as exc:
        if exc.status in {401, 403, 429} or exc.status >= 500:
            raise
        return candidate("review", f"http_{exc.status}")
    except DiscoveryError as exc:
        return candidate("review", str(exc))


async def scan(client: GitHub, source: Subscription, *, max_pages=100):
    """Discover candidates only. Native validation and registration are later stages."""
    rows = await repositories(client, source, max_pages)
    found = [await classify(client, row, source) for row in rows]
    domains = Counter(c.domain for c in found if c.status == "candidate" and c.domain)
    return tuple(
        replace(c, status="review", reason="domain_conflict")
        if c.status == "candidate" and c.domain and domains[c.domain] > 1 else c
        for c in found
    )
