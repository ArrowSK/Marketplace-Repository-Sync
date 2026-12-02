"""Validate and fingerprint configuration independently of Home Assistant."""
from dataclasses import dataclass
import hashlib
import json

from .const import DEFAULTS
from .discovery import Subscription
from .registration import valid_name


@dataclass(frozen=True)
class Settings:
    subscriptions: tuple[Subscription, ...]
    interval_hours: int
    token: str
    revision: str = ""

    @property
    def fingerprint(self):
        value = {"sources": [(s.kind, s.owner.casefold(), s.required_topic,
                             s.include_forks, sorted(s.excluded)) for s in self.subscriptions],
                 "interval": self.interval_hours, "revision": self.revision}
        # Never store or expose a credential digest in authorization or diagnostics.
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def parse_settings(data):
    data = DEFAULTS | dict(data)
    if any(not isinstance(data[k], str) for k in ("sources", "topic", "exclude", "github_token")):
        raise ValueError("Invalid text field")
    interval = data["interval_hours"]
    if type(interval) is not int or not 1 <= interval <= 168 or type(data["include_forks"]) is not bool:
        raise ValueError("Invalid interval or fork setting")
    excluded = frozenset(x.strip().casefold() for x in data["exclude"].splitlines() if x.strip())
    if len(excluded) > 500 or any(not valid_name(x) for x in excluded):
        raise ValueError("Invalid exclusion")
    sources = {}
    for line in data["sources"].splitlines():
        if not line.strip():
            continue
        kind, separator, owner = line.strip().partition(":")
        if not separator:
            owner, kind = kind, "user"
        kind, owner = kind.strip().lower(), owner.strip()
        source = Subscription(owner, kind, data["topic"].strip() or None,
                              data["include_forks"], excluded)
        sources[(kind, owner.casefold())] = source
    if not 1 <= len(sources) <= 20:
        raise ValueError("Specify 1–20 unique subscriptions")
    token = data["github_token"].strip()
    if len(token) > 512 or any(c.isspace() for c in token):
        raise ValueError("Invalid GitHub token")
    revision = data.get("revision", "")
    if not isinstance(revision, str) or len(revision) > 64:
        raise ValueError("Invalid configuration revision")
    return Settings(tuple(sources[k] for k in sorted(sources)), interval, token, revision)


def authorized(record, settings):
    return (isinstance(record, dict) and isinstance(record.get("user_id"), str)
            and bool(record["user_id"]) and record.get("fingerprint") == settings.fingerprint)
