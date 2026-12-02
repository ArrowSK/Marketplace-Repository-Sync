# Checkpoint 3 — registration and reconciliation

## Implemented offline

- Pure reconciliation against the complete native inventory, immutable GitHub IDs, case-insensitive repository names, category/domain and cross-subscription conflicts.
- Registration-only adapters for source contracts Core 2026.11.0 and HACS 2.0.5. Exact version gating is deliberate until additional versions are inspected and tested. No fallback from a refused Marketplace to HACS.
- Recheck authorizing administrator, explicit subscription consent, current GitHub identity, native readiness, warning acceptance and GitHub connection. Marketplace uses native category detection; legacy HACS uses native validated registration.
- Preserve skipped/archived/ignored/renamed/removed/critical entries. Do not clear skip markers, pass a forced repository ID or disable native validation.
- Serial reconciliation, a bounded write batch, preflight reread, write-ahead journal, native persistence and exact postcondition (same ID/name/category/domain, uninstalled). Ambiguous or failed writes stop the batch and leave a hold. A previously registered repository missing later is not silently re-added.
- Dry-run default; no mutation or journal write in preview.

## Integration contracts for checkpoint 4

The adapters are dependency-injected: real HA manager resolution, administrator lookup, subscription authorization, full built-in/custom/loaded domain inventory, current critical feed and fresh public repository identity verification must be supplied by the HA integration. Fail closed if any provider is unavailable; never substitute an empty list for an unavailable feed. The StoreJournal codec is implemented for the synchronizer's own dedicated Home Assistant Store; checkpoint 4 must instantiate and wire it, not MemoryJournal (test-only). Serialize one shared reconciler across subscriptions, not one per subscription. Store selection must prefer loaded Marketplace, refuse if it is present but unready, and use HACS only when Marketplace is absent. Authorization must be bound to the admin who explicitly opts in, rechecked before writes and after a warning-version change. Do not store an extra admin token.

The native API can mutate its in-memory catalogue before a failure or cancellation. No rollback or automatic retry is attempted; a durable pending hold remains for explicit review. Native store operations outside this integration may race with its own operations; the preflight and postcondition reduce, but cannot eliminate, that risk. A native save is not proof of persistence across a real restart.

## Sources

- [Core 2026.11.0 Marketplace manager](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/marketplace/base.py)
- [Core Marketplace native data writer](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/marketplace/utils/data.py)
- [Core Marketplace WebSocket authorization](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/marketplace/websocket/decorators.py)
- [HACS 2.0.5 manager](https://github.com/hacs/integration/blob/2.0.5/custom_components/hacs/base.py)
- [HACS 2.0.5 native data writer](https://github.com/hacs/integration/blob/2.0.5/custom_components/hacs/utils/data.py)

## Acceptance and remaining risk

Mock tests cover dry run, duplicate prevention, rename, domain and identity conflicts, native authorization/category checks, skip/removed/critical handling, failed journal and native persistence, unverified writes, batch bounds and concurrent reconciliation. CI is the execution evidence. Actual HA wiring (including a dedicated persistent Store instance), additional version support and live verification are not implemented here. The codec and simulated restart/cancellation behavior are tested offline. The adapter pins the first observed native manager instance and refuses manager replacement until recreated. No live HA testing before stable release authorization.
