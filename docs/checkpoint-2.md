# Checkpoint 2 — GitHub discovery

> Historical design notes. See [current installation and live registration results](installation.md#check-the-result).

## Scope and implementation
- Public GitHub user and organization repository lists; explicit account kind, 100 repositories per page, bounded paging with duplicate detection. No search indexing dependency.
- Optional topic filter, case-insensitive exclusion list, fork inclusion, skip private/archived/disabled repositories.
- Inspect default-branch Git trees and fetch JSON manifests by immutable blob SHA. Never execute repository code. Reject truncated trees, malformed JSON, symlink manifests and unsafe filenames.
- Conservative local candidate classification: integration (including root layout), dashboard plugin, theme and template. Unknown, release-only/ZIP-only and ambiguous layouts need review. A hacs.json is required for automatic candidacy as a project policy, not asserted as a universal native requirement.
- Domain conflicts across candidates in a single subscription are marked for review. Cross-subscription, installed and built-in domain checks belong to checkpoint 3.
- Conditional GET ETags, bounded in-memory cache (8 MiB total), sequential requests; respect rate limits and do not silently return a partial scan on rate-limit, authorization or server errors. Scheduling and persisted cache are future work.
- Classification is provisional: the native store's category detection and validation are authoritative. Default branch may differ from the selected release; no automatic registration yet.

## References
- [GitHub REST repository endpoints](https://docs.github.com/en/rest/repos/repos)
- [GitHub Git trees](https://docs.github.com/en/rest/git/trees)
- [GitHub Git blobs](https://docs.github.com/en/rest/git/blobs)
- [HACS integration repository validation](https://github.com/hacs/integration/blob/main/custom_components/hacs/repositories/integration.py)
- [Marketplace implementation](https://github.com/home-assistant/core/tree/2026.11.0/homeassistant/components/marketplace/repositories)
- [Adaptive Lighting README](https://github.com/basnijholt/adaptive-lighting): concise badges, icon, direct navigation.
- [HA Bazaar README](https://github.com/beolink/ha-bazaar): clearly separate catalogue from native installation and explain risks.
- [HACS README](https://github.com/hacs/integration): concise scope, support links.

## Acceptance
Offline fixture tests cover pagination, ETags, category candidates, exclusions, conflicts, malformed content, rate limits and root integrations. CI results are the evidence of execution. Runtime HA testing is deferred until the first stable release is ready for maintainer-approved testing; no production HA changes in this checkpoint.

## Next
Registration adapter reconciliation, native validation, store-specific authorization, persistence, no mutation during dry run, and idempotent verification. Select production transport only after security and compatibility gates.
