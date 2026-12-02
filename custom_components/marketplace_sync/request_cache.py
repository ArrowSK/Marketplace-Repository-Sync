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
CACHEABLE = {"native_validation_required","invalid_hacs_name","invalid_content_in_root",
             "invalid_filename","multiple_integration_manifests","invalid_integration_manifest",
             "ambiguous_category","unresolved_category","missing_hacs_manifest",
             "no_hacs_manifest","app_repository"}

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
        self.seen = None
        self.force_id = None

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
                result = row.get("result")
                if not self.valid_result(result):
                    continue
                self.rows[key] = {"pushed":row.get("pushed") if isinstance(row.get("pushed"),str) and len(row["pushed"])<=64 else None,"tree":row["tree"],
                                  "stamp":row["stamp"],"result":result}
            if data.get("authenticated") is self.authenticated:
                self.pending = data.get("pending") is True
                retry = data.get("retry_at",0)
                if type(retry) in (int,float) and self.clock()-86400 <= retry <= self.clock()+86400*7:
                    self.retry_at = retry
                    self.pending = data.get("pending") is True
        except (Blocked, ValueError, TypeError, AttributeError):
            self.rows.clear()

    @staticmethod
    def valid_result(result):
        if not isinstance(result,dict) or set(result)!={"status","reason","category","domain"}:
            return False
        if not isinstance(result["reason"],str) or result["reason"] not in CACHEABLE:
            return False
        if result["status"]=="skipped":
            return result["reason"] in ("no_hacs_manifest","app_repository") and result["category"] is None and result["domain"] is None
        if result["status"] not in ("candidate","review") or (result["status"]=="candidate")!=(result["reason"]=="native_validation_required"):
            return False
        try:
            _candidate({"repository_id":1,"full_name":"Fixture/Repo",**result})
            return True
        except (Blocked, TypeError):
            return False

    def begin_scan(self):
        self.seen=set()

    def finish_scan(self):
        if self.seen is not None:
            self.rows=OrderedDict((k,v) for k,v in self.rows.items() if k in self.seen)
        self.seen=None

    def lookup(self, key, pushed, tree=None, *, rid, full):
        if self.seen is not None:
            self.seen.add(key)
        row = self.rows.get(key)
        if not row or not 0 <= self.clock()-row["stamp"] <= MAX_AGE:
            return None
        if tree is not None:
            if row["tree"] != tree:
                return None
        elif not isinstance(pushed,str) or not pushed or row.get("pushed") != pushed:
            return None
        self.rows.move_to_end(key)
        return Candidate(rid,full,**row["result"])

    def remember(self,key,pushed,tree,candidate):
        value = {k:v for k,v in asdict(candidate).items() if k not in ("repository_id","full_name")}
        if not self.valid_result(value) or not valid_name(candidate.full_name):
            return
        if self.seen is not None:
            self.seen.add(key)
        self.rows[key] = {"pushed":pushed if isinstance(pushed,str) and len(pushed)<=64 else None,
                          "tree":tree,"stamp":self.clock(),"result":value}
        self.rows.move_to_end(key)
        while len(self.rows)>MAX_ROWS:
            self.rows.popitem(last=False)

    def check(self):
        if self.retry_at > self.clock():
            exc=RateLimited(str(max(1,int(self.retry_at-self.clock()))),str(int(self.retry_at)))
            exc.local_backoff=True
            raise exc

    def limited(self,exc):
        if getattr(exc,"local_backoff",False):
            self.pending=True
            return
        now = self.clock()
        def positive(value):
            try:
                return max(0,int(value))
            except (TypeError,ValueError,OverflowError):
                return 0
        reset = positive(exc.reset)
        delay = positive(exc.retry_after)
        target = max(now+60, now+delay, reset+5 if reset>now else 0)
        if self.retry_at>now and reset+5<=self.retry_at and now+delay<=self.retry_at:
            self.pending=True
            return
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
