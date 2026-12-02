# Checkpoint 4 — native Home Assistant integration

Development only; no live Home Assistant instance has been contacted.

One config entry manages up to 20 public GitHub subscriptions, one shared runtime and one durable registration journal. Setup/options use normal HA integration forms. Supply one source per line: `user:ArrowSK` or `org:example`; bare usernames are accepted. Optional global topic, exclusions (one owner/repo per line), fork policy, polling interval (1–168 hours), and optional public-read GitHub token. The token is stored in HA config-entry data/options, never echoed in a form or included in diagnostics; treat HA backups as sensitive. Anonymous GitHub rate limits can limit large scans.

Preview is default. Config flow does not reliably carry authenticated user identity. Explicit direct admin action `marketplace_sync.authorize` with `confirm: true` binds the current settings to that active administrator; `marketplace_sync.revoke` disables it, and `marketplace_sync.sync` manually registers only after authorization. The entity button is deliberately preview-only; a generic entity service must not grant admin registration rights. Options changes revoke authorization. Scheduled scans use registration only when armed. No additional HA access token.

The native binding resolves the loaded Marketplace first, never falling back on a failed or unready Marketplace; legacy HACS only on older Core. Exact source versions remain gated (Core 2026.11.0 and HACS 2.0.5). Uses independently fetched native removed/critical feeds, bounded freshness, local built-in/custom/loaded/configured domain inventory, fresh GitHub metadata and manifest reclassification, explicit authorization checks and atomic dedicated Store files. The journal survives integration removal. No native storage files are edited.

Diagnostics include scan state, discovered, eligible, registered, existing, review, skipped, deferred, last scan, backend and authorization. Counts describe the most recent scan, not cumulative registrations. No initial automatic scan during HA startup. Scheduled and manual runs serialize; unload cancels active work and preserves write-ahead holds.

Remaining: curated JSON subscriptions, expanded version coverage, packaging, branding assets for HA, HA-specific offline compatibility validation, and stable-release live testing. The HA integration modules are syntax-checked; the runtime and settings are tested with fakes. A successful CI run is not proof of actual HA config flow or entity behavior. 

## Source compatibility and persistence

Core 2026.11.0 config flow uses probatio; older Core uses voluptuous. The schema adapter selects the appropriate validator. The dedicated journal and consent stores are read back from disk after native Store writes, because Core can log write failures without raising them. Corrupt or invalid own-store envelopes stop synchronization. Read-only inspection is limited to this integration's own storage, never the native Marketplace or HACS storage. Runtime testing remains deferred.
