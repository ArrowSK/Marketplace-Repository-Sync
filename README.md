# Marketplace Repository Sync

Subscribe once to a collection of public GitHub repositories and keep Home Assistant Marketplace or legacy HACS populated with compatible projects. Installation, updates, removal and restart remain under the user's control.

**Status:** checkpoint 1 — upstream source verified; live integration tests pending. This is not yet an installable Home Assistant integration.

## Architecture and safety

- Separate discovery, validation and store adapters. No fork of Marketplace or HACS.
- Use native registration, not installation. Never modify store storage files or reset blocked/removed repositories.
- Explicit subscriptions; dry-run before enabling writes; exclude archived/private/ambiguous projects; use GitHub repository IDs and case-insensitive names for deduplication.
- Keep existing installations and configuration untouched.
- Prefer an in-process adapter for production, contingent on preserving administrator authorization and versioned Marketplace warning acceptance. Do not silently bypass these checks or persist an additional admin token by default.

## Checkpoint 1

See [verified interfaces and acceptance criteria](docs/checkpoint-1.md) and [the registration probe](tools/probe.py).

The probe is a standalone development tool, not the production integration. It defaults to read-only listing/detection; optional registration is for a disposable HA instance only. It prompts for the HA access token locally; do not share or commit it.

Run offline tests with `python3 tools/probe.py --self-test`. Live probe instructions are in the checkpoint document.

## Roadmap

1. Verify native registration contracts and prove behavior on both backends.
2. Build GitHub discovery and eligibility engine.
3. Build safe registration adapters and reconciliation.
4. Implement config/options flows, coordinator, diagnostics and manual sync.
5. Add curated catalogue subscriptions.
6. Test migrations, retries, security and rate limits; release after staging validation.
