# Changelog

## 1.1.6 — Marketplace removal checks

- Verified live registration on Core 2026.12.2. Marketplace listed both new repositories without installing either one.
- Handle the unchanged-feed flag only when a fresh independent removal list is corroborated by the native inventory.

- Identify unavailable removed and critical feeds separately and retain the catalogue error across reloads. Unverified inventories block registration.
- Declare the HTTP dependency and UI-only configuration schema. Include source icons and run HACS and hassfest validation.

## 1.1.5 — review flow hotfix

- Fix missing Home Assistant step handlers for repository detail and all nine result menus, which caused the blank error dialog in v1.1.4.
- Test real upstream FlowManager navigation, re-display, result screens and all declared translated menu destinations. No change to discovery, registration or authorization.

## 1.1.4 — configuration navigation and selectable review

- Native back navigation on confirmation, results and review screens; unsaved form edits can be discarded without revoking consent.
- Select individual repository rows, inspect details and recheck/register only that repository after explicit confirmation.
- Preserve full conflict detection, journal, publisher identity and native validation; no forced registration.
- Four-language navigation and regression tests.

## 1.1.3 — quota efficiency and repository review

- Bounded persistent classification cache, incremental discovery, current-tree verification before writes and one fresh identity check per candidate.
- Persistent GitHub backoff with automatic retry after reset; no repeated quota requests during backoff.
- Repository results and review in Configure, showing named eligible, registered, existing, deferred and review outcomes with links and reasons.
- Candidate-specific validation refusals do not stop unrelated repositories. Global safety failures still halt the batch.

## 1.1.2 — native inventory compatibility and configuration UI

- Compact setup and options forms: single-line comma-separated lists, explicit numeric hours selector and separate advanced settings; existing saved configuration is preserved.
- Configure menu offers authorize and synchronize, authorization, synchronization and revocation without YAML; authenticated request principal is checked and all four languages are supported.

- Accept hyphenated domains already present in native Marketplace/HACS inventory, matching Marketplace's documented validator.
- Preserve stricter discovery validation and all registration safety checks. Unsafe path-like domains remain blocked.
- Add regression tests for existing installed repositories, local inventory and native validator parity.

## 1.1.1 — security hardening

- Strict, bounded canonical safety-feed reads; no silent filtering or redirect following.
- Durable authorization nonce tied to the recovery journal; missing initialized journal blocks registration.
- Restrict credential destinations; suppress tokens from object representations; bound stored data and preview frequency.
- Development probe live mode is read-only.
- Immutable publisher identity binding, fresh catalogue checks and compression bounds.
- Bandit static security scan added to the release gate.
- One-time reauthorization for the updated security contract.

## 1.1.0

- English, Hungarian, Russian and Ukrainian UI translations, including diagnostic state labels and action messages.
- Minimum versions plus runtime capability checks replace exact version allowlists.
- Compatible Core/HACS upgrades retain authorization; store identity and native warning checks remain mandatory.
- Future-version and broken-contract regression tests.

## 1.0.0 — initial release candidate

- Public GitHub user, organization and optional JSON catalogue subscriptions.
- Discovery, native eligibility validation and registration without installation.
- Persistent bounded discovery snapshots, automatic replacement and cleanup.
- Explicit administrator authorization scoped to settings and backend identity; verified write-ahead journal.
- Configuration flow, diagnostics, manual preview and synchronization, scheduled scanning, catalogue export and registration event.
- Release ZIP, local brand PNGs generated from the original SVG, offline checks and isolated API compatibility tests.
- Registration allowlist: native Marketplace on Core 2026.11.0–2026.11.3; legacy HACS 2.0.5 on Core 2026.8.0.
