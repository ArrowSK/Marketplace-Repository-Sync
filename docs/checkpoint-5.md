# Checkpoint 5 — curated JSON catalogues

> Historical design notes. See [current installation and live registration results](installation.md#check-the-result).

## Optional: create and subscribe

Create a public GitHub repository (or use an existing public repository), put a JSON file such as catalogue.json in its default branch, and copy its Raw URL into the integration's catalogue field, one per line. Example URL: https://raw.githubusercontent.com/OWNER/REPOSITORY/main/catalogue.json. You can combine account and catalogue subscriptions or use catalogues alone. Up to 20 total sources and 500 catalogue entries across them.

The [example](../examples/catalogue.json) and [schema](catalogue.schema.json) show the format. Version 1 accepts owner/repo strings or objects with repository, optional immutable numeric GitHub id, and optional category. IDs are strongly recommended for pinning identity. Category hints cannot override discovery or native validation. Names and IDs must be unique within each file; conflicts across files/accounts go to the common reconciliation engine.

Only public raw.githubusercontent.com HTTPS JSON URLs are supported initially. No query strings, credentials, redirects, nested catalogue URLs, arbitrary hosts, private catalogues or execution of downloaded content. Catalogue requests never include the GitHub API token. Conditional GET ETags are temporarily cached during a scan; no stale fallback. The generated discovery catalogue is persisted separately (see [persistent cache](discovery-cache.md)). File size max 256 KiB; strict JSON, version and entry validation. Global topic, fork and exclusion rules apply to all sources, including catalogue-only configurations.

## Synchronization and trust

Authorization covers mutable catalogue contents from the configured publishers; only subscribe to publishers you trust. A new valid item can be registered automatically after administrator opt-in. Failed catalogue fetches, malformed files, missing repositories or pinned-ID mismatches abort discovery before writes. Current membership and fresh repository identity are rechecked before registration, with no silent fallback to stale membership. Duplicate and domain checks, native blocklists, journal, administrator checks and native validation remain unchanged. Deleting a catalogue entry or subscription does not unregister or uninstall anything. Options changes revoke authorization as before.

There is an unavoidable race between reading a remote branch and native registration; pin the catalogue URL to a commit for an immutable collection (automatic future additions then require changing the URL). Catalogue files with no pinned repository ID trust the current owner/name; export includes IDs.

## Export

The admin-only action marketplace_sync.export_catalogue returns a response dictionary in version 1 format from the most recent complete, current-scope discovery snapshot on disk. It includes public repository names, numeric IDs and provisional categories, excludes ambiguous discovery candidates, and does not export credentials, user IDs, installed state or a full native-store backup. It does not create files or write to GitHub. The last complete snapshot survives restart; a failed discovery invalidates export until a successful refresh. Export is bounded to 500 entries. Copy the response into your own catalogue file. Native eligibility is rechecked when importing.

## Tests and limitations

Offline fixture tests cover schema, URL restriction, caching, credentials, rate limiting, mixed sources, identity/category mismatch, membership change, export and failure-before-write. Actual HA service/configuration behavior remains untested. Arbitrary external HTTPS catalogues and persistence of raw HTTP responses are not included. Next: release engineering, version compatibility and offline HA-specific validation, then authorized runtime testing after the stable release.
