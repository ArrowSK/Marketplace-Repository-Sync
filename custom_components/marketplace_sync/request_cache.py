"""Bounded public classification cache and persistent GitHub backoff.

A preview hint is not proof of eligibility. Before a native write, the current
repository metadata and tree must be fetched; only a matching tree digest can
reuse prior classification. Never cache HTTP bodies or credentials.
"""
from collections import OrderedDict
from dataclasses import asdict
import hashlib
import json
import time

from .discovery import Candidate, RateLimited
from .registration import Blocked, valid_name
from .discovery_cache import _candidate

MAX_ROWS = 2000
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE = 86400

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def metadata_key(row, source):
    return digest([row["id"], row["full_name"].casefold(), row.get("default_branch"),
                   source.kind, source.owner.casefold(), source.required_topic,
                   source.include_forks, sorted(source.excluded)])

class RequestCache:
    def __init__(self, store, authenticated, clock=time.time):
        self.store = store
        self.authenticated = authenticated
        self.clock = clock
        self.rows = OrderedDict()
        self.retry_at = 0
        self.remaining = None
        self.reset = 0
        self.pending = False

    async def load(self):
        try:
            data = await self.store.async_load() or {}
            if data.get("schema") != 1:
                return
            rows = data.get("rows", {})
            if not isinstance(rows, dict) or len(rows) > MAX_ROWS:
                return
            for key, row in rows.items():
                if (not isinstance(key, str) or len(key) != 64 or not isinstance(row, dict)
                        or type(row.get("stamp")) not in (int,float)
                        or not 0 <= self.clock()-row["stamp"] <= MAX_AGE
                        or not isinstance(row.get("tree"), str) or len(row["tree"]) != 64):
                    continue
                try:
                    candidate = _candidate(row["candidate"])
                except (Blocked, KeyError, TypeError):
                    continue
                self.rows[key] = {**row, "candidate": asdict(candidate)}
            if data.get("authenticated") is self.authenticated:
                retry = data.get("retry_at",0)
                if type(retry) in (int,float) and self.clock()-86400 <= retry <= self.clock()+86400*7:
                    self.retry_at = retry
                    self.pending = data.get("pending") is True
        except (Blocked, ValueError, TypeError, AttributeError):
            self.rows.clear()

    def lookup(self, key, pushed, tree=None):
        row = self.rows.get(key)
        if not row or not 0 <= self.clock()-row["stamp"] <= MAX_AGE:
            return None
        if tree is not None:
            if row["tree"] != tree:
                return None
        elif not isinstance(pushed,str) or not pushed or row.get("pushed") != pushed:
            return None
        self.rows.move_to_end(key)
        return _candidate(row["candidate"])

    def remember(self,key,pushed,tree,candidate):
        if candidate.status not in ("candidate","review") or not valid_name(candidate.full_name):
            return
        try:
            value = asdict(candidate)
            _candidate(value)
        except (Blocked, TypeError):
            return
        self.rows[key] = {"pushed":pushed if isinstance(pushed,str) and len(pushed)<=64 else None,
                          "tree":tree,"stamp":self.clock(),"candidate":value}
        self.rows.move_to_end(key)
        while len(self.rows)>MAX_ROWS:
            self.rows.popitem(last=False)

    def check(self):
        if self.retry_at > self.clock():
            raise RateLimited(str(max(1,int(self.retry_at-self.clock()))),str(int(self.retry_at)))

    def limited(self,exc):
        now = self.clock()
        def positive(value):
            try:
                return max(0,int(value))
            except (TypeError,ValueError,OverflowError):
                return 0
        reset = positive(exc.reset)
        delay = positive(exc.retry_after)
        target = max(now+60, now+delay, reset+5 if reset>now else 0)
        if not delay and reset<=now:
            target=max(target,now+3600)
        self.retry_at=min(now+86400*7,max(self.retry_at,target))
        self.pending=True

    def observe(self,headers):
        try:
            remaining=int(headers["x-ratelimit-remaining"])
            reset=int(headers["x-ratelimit-reset"])
            if remaining>=0:
                self.remaining,self.reset=remaining,reset
                if remaining==0:
                    self.limited(RateLimited(reset=str(reset)))
                else:
                    self.retry_at=0
        except (KeyError,ValueError,TypeError):
            pass

    async def save(self):
        self.rows = OrderedDict((k,v) for k,v in self.rows.items()
                                if 0<=self.clock()-v["stamp"]<=MAX_AGE)
        data={"schema":1,"authenticated":self.authenticated,"retry_at":self.retry_at,
              "pending":self.pending,"rows":dict(self.rows)}
        while self.rows and len(json.dumps(data,separators=(",",":")).encode())>MAX_BYTES:
            k,_=self.rows.popitem(last=False)
            data["rows"].pop(k,None)
        await self.store.async_save(data)
