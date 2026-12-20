# Security review — v1.1.0 to v1.1.1

Scope: integration lifecycle, authorization, registration adapters, GitHub discovery and optional catalogues, persistence, diagnostics, configuration, tooling and release workflows. This review covers source and regression tests. The [live registration check](installation.md#check-the-result) covers functional behaviour.

| Finding | Severity estimate | Remediation |
| --- | --- | --- |
| Incomplete native safety-feed validation | Medium | Independent strict canonical feed reader; malformed or unavailable feeds halt writes. |
| Revocation durability and missing journal | Medium | Authorization nonce in journal and consent; revocation interrupts active scans and invalidates both, retain initialization marker. |
| Mutable publisher identity | Medium | Bind immutable account/catalogue publisher IDs; mismatch blocks registration. |
| Network and resource boundaries | Low–medium | Credential host restrictions, no redirect/decompression, compact listings, storage caps and preview cooldown. |
| Development probe | Medium (only if explicitly used) | Live mode read-only; verify connection origin and require TLS outside loopback. |
| Release assurance | Defence in depth | Pinned Bandit scan reports every severity; medium/high findings block release at any confidence. |

These are code-level severity estimates, not assigned CVEs or CVSS scores. No exploitation or compromise observed. Existing authorization requires one-time renewal; compatible Core/HACS upgrades retain consent.

Residual limitations: trusted publishers may intentionally change their content; registration is not installation or a third-party code audit. Native manager operations are not transactional with this integration; a race after final verification remains possible. Loss of both authorization and journal files, or total storage failure, cannot be made fully recoverable by software alone; use backups and disable sync if a storage error occurs. The canonical safety feed is a deliberate dependency, even for mirror users; unavailability pauses registration. The live check did not measure persistence across a restart, resource use or rendering in every language. No independent penetration test or exhaustive upstream dependency audit was performed.
