# Checkpoint 6 — release engineering and security gate

This checkpoint prepares version 1.0.0. No running Home Assistant instance is contacted.

## Source-reviewed compatibility

Native Marketplace: Core tags 2026.11.0, 2026.11.1, 2026.11.2 and 2026.11.3. Compared the manager, repository data/registration, native storage writer, catalogue client and warning enforcement. Patch changes relate to connection-error logging, README cache invalidation, restore of repository resolution state and file permissions; the required registration interfaces remain unchanged. Legacy HACS: 2.0.5 on Core 2026.8.0, the explicitly inspected legacy Core contract. Unknown versions fail closed. The minimum installation version is not a promise of registration support on all later versions. The current backend is not inferred from the user's hardware.

References: [Core 2026.11.3 Marketplace](https://github.com/home-assistant/core/tree/2026.11.3/homeassistant/components/marketplace), [Core 2026.8.0](https://github.com/home-assistant/core/tree/2026.8.0/homeassistant), [HACS 2.0.5](https://github.com/hacs/integration/tree/2.0.5), [Marketplace packaging](https://contributors.home-assistant.io/marketplace/reference/hacs-json/), [HA local brand images](https://contributors.home-assistant.io/core/integrations/brands/).

## Audit and fixes

- Bind explicit consent to backend family, version, HA version and native entry ID. Changed versions or store entries require reauthorization; old unscoped consent is not accepted.
- Limit combined discovery to 10,000 rows and 30 minutes. Cache payload capped at 2 MiB; reject oversized on-disk discovery files before reading. Never prune the recovery journal automatically.
- Optimize existing-domain lookups; preserve cross-source checks, write-ahead holds, native postcondition and native storage writer.
- No dependency on additional integration packages; uses HA-provided libraries. No execution of repository content, no extra HA tokens, no native storage modification.
- Original brand rendered into 256/512 px PNGs during packaging. ZIP contains only the integration directory contents; deterministic names and checksum.
- Offline tests and real HA package import/schema/entity and native Marketplace source-signature smoke checks run on isolated CI, not a live HA instance. No network access to household systems. CI downloads public dependencies only.

## Residual risk and release gate

Native manager APIs are internal. A race with external store operations remains possible, and a native save is not proof of persistence across a restart. Catalogue classification is conservative and may miss release-only or unconventional packages. API rate limits may require a public-read token; reauthorization is required after supported backend upgrades. The exact allowlist is intentionally narrow. No full independent security audit or live HA validation is claimed.

The release workflow must pass offline and HA API smoke checks, validate the ZIP and only then publish on the explicitly authorized release/v1.0.0 branch or explicit workflow dispatch. The release tag must match the manifest version. No publish job runs on ordinary main pushes or pull requests. Actions are pinned to resolved commit SHAs. Publishing a release does not authorize deployment. Checkpoint 7: controlled install, preview, admin consent, native registration of a non-installed test repository, duplicate/blocked checks, restart persistence, failure and removal behavior, then normal use.
