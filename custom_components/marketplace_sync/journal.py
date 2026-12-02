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

    async def load(self) -> dict[int, str]:
        data = await self.store.async_load()
        if data is None:
            return {}
        if (not isinstance(data, dict) or data.get("schema") != SCHEMA
                or not isinstance(data.get("repositories"), dict)):
            raise Blocked("invalid_journal")
        result = {}
        for key, value in data["repositories"].items():
            if (not isinstance(key, str) or not key.isascii() or not key.isdigit()
                    or len(key) > 24 or int(key) <= 0 or str(int(key)) != key
                    or value not in ("pending", "registered")):
                raise Blocked("invalid_journal")
            result[int(key)] = value
        return result

    async def save(self, values: dict[int, str]) -> None:
        if any(type(k) is not int or k <= 0 or len(str(k)) > 24
               or v not in ("pending", "registered") for k, v in values.items()):
            raise Blocked("invalid_journal")
        await self.store.async_save({"schema": SCHEMA, "repositories": {
            str(k): v for k, v in values.items()
        }})
