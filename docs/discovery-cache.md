# Persistent automatically generated discovery catalogue

The primary user workflow is account-based discovery: enter a public GitHub username or organization, without creating any catalogue file. External JSON catalogue subscriptions remain optional.

## Storage

Home Assistant Store key: marketplace_sync.discovery (normally .storage/marketplace_sync.discovery inside the HA configuration directory). Atomic writes and on-disk read-back verification use the existing VerifiedStore adapter. This is separate from marketplace_sync.journal and marketplace_sync.consent. Never edit native HACS/Marketplace storage.

Only one generation is stored: configuration-entry ID, non-secret scope fingerprint, refresh timestamp, freshness flag, aggregate discovered/skipped counts, and compact candidate/review rows (GitHub ID, name, category, domain, classification status/reason). No raw repository trees, manifests, HTTP response bodies, credentials, private or skipped repository names, or installed-state data. Exact duplicate rows are collapsed; conflicting identities are retained for review. Bounds: at most 10,000 rows and 2 MiB of compact JSON payload, plus HA storage envelope/formatting overhead. An oversized scan fails closed instead of silently truncating. No fixed-size history or append-only log. The separate journal may grow with the number of registered repositories and uncertain writes; it must not be pruned merely because discovery entries disappear.

The snapshot may also carry bounded repository results or a recognised catalogue failure code. The latter is informational, survives reload and is discarded on the next successful discovery replacement. It cannot grant consent or authorize writes.

## Refresh lifecycle

1. Mark the existing snapshot stale on disk before starting network discovery. On scope change, clear obsolete data. If a disposable cache is corrupt, replace it with an empty snapshot before a fresh scan.
2. Enumerate public repositories and classify them from GitHub using the existing filters. Complete all configured sources.
3. On success, atomically replace the snapshot, including when there are zero candidates. Entries no longer discovered are dropped from this file. No native catalogue removal, installation or update occurs.
4. Proceed with native validation and registration only using the fresh in-memory results of this run, never the persisted snapshot. Journal rules remain unchanged.
5. Release transient HTTP and external catalogue response caches after the run. Only small diagnostic counters/timestamps remain in the runtime; the generated catalogue is read from disk on demand for export.

If discovery fails or is interrupted, keep the prior successful snapshot marked stale. Do not register from it, or export it as a current catalogue. A later successful discovery replaces it. If discovery succeeded but native registration fails, the discovery snapshot remains current, with the separate scan status reporting the native error. After restarting, load the matching snapshot and restore diagnostic counters; do not imply that registration occurred during startup. Changing options changes the fingerprint; removing the integration clears the cache but retains the recovery journal.

A cache snapshot is not a permanent history and is not a native store backup. It cannot grant registration permission. API responses are fetched anew on each scan; conditional response caches are limited to that scan. A public-read GitHub token may be needed for larger accounts due to anonymous rate limits.

The [installation guide](installation.md#check-the-result) explains how to distinguish restored counts from a completed registration.
