"""Durable journal codec for an injected Home Assistant Store.

The caller supplies a dedicated, versioned Store (not Marketplace/HACS storage).
Use one instance and one reconciler for the whole integration.
"""
from __future__ import annotations

from .registration import Blocked

SCHEMA = 1


class StoreJournal:
    def __init__(self, store):
        self.store = store
        self.require_existing = False

    async def _read(self):
        data = await self.store.async_load()
        if data is None and self.require_existing:
            raise Blocked("journal_missing")
        return data

    async def load(self) -> dict[int, str]:
        data = await self._read()
        if data is None:
            return {}
        if (not isinstance(data, dict) or type(data.get("schema")) is not int or data.get("schema") != SCHEMA
                or set(data) - {"schema", "repositories", "authorization_nonce"}
                or (data.get("authorization_nonce") is not None and (
                    not isinstance(data["authorization_nonce"], str) or len(data["authorization_nonce"]) != 32))
                or not isinstance(data.get("repositories"), dict)):
            raise Blocked("invalid_journal")
        result = {}
        for key, value in data["repositories"].items():
            if (not isinstance(key, str) or not key.isascii() or not key.isdigit()
                    or len(key) > 24 or int(key) <= 0 or str(int(key)) != key
                    or value not in ("pending", "registered")):
                raise Blocked("invalid_journal")
            result[int(key)] = value
        self.require_existing = True
        return result

    async def save(self, values: dict[int, str]) -> None:
        if any(type(k) is not int or k <= 0 or len(str(k)) > 24
               or v not in ("pending", "registered") for k, v in values.items()):
            raise Blocked("invalid_journal")
        old = await self._read()
        await self.store.async_save({"schema": SCHEMA, "repositories": {
            str(k): v for k, v in values.items()
        }, "authorization_nonce": old.get("authorization_nonce") if old else None})
        self.require_existing = True

    async def authorization_nonce(self):
        await self.load()
        data = await self._read()
        return data.get("authorization_nonce") if data else None

    async def set_authorization_nonce(self, nonce):
        values = await self.load()
        await self.store.async_save({"schema": SCHEMA, "repositories": {
            str(k): v for k, v in values.items()
        }, "authorization_nonce": nonce})
        self.require_existing = True
