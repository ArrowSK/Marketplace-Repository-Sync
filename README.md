<div align="center">
  <img src="assets/icon.svg" width="112" height="112" alt="Marketplace Repository Sync icon">
  <h1>Marketplace Repository Sync</h1>
  <p><strong>Subscribe once. Discover new repositories automatically.</strong></p>
  <p>Personal repository subscriptions for Home Assistant Marketplace and legacy HACS.</p>
  <p>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/checkpoint-1.yml"><img alt="Offline tests" src="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/checkpoint-1.yml/badge.svg"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/release.yml"><img alt="Release gate" src="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/release.yml/badge.svg"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/ArrowSK/Marketplace-Repository-Sync?style=flat-square"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/ArrowSK/Marketplace-Repository-Sync?style=flat-square"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/issues"><img alt="GitHub issues" src="https://img.shields.io/github/issues/ArrowSK/Marketplace-Repository-Sync?style=flat-square"></a>
  </p>
  <p>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/releases"><strong>Releases</strong></a> ·
    <a href="docs/checkpoint-6.md"><strong>Development</strong></a> ·
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/issues/new"><strong>Report an issue</strong></a> ·
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync"><strong>GitHub</strong></a>
  </p>
</div>

> **Pre-release software.** Version 1.1.5 includes security hardening, four languages and forward-compatible backend detection. Runtime compatibility remains pending. Do not install from main or use a published release without controlled validation.

## Why this project?

Adding a GitHub repository for every new Home Assistant integration is repetitive. Marketplace Repository Sync is designed to subscribe to a GitHub account, organization or curated catalogue and register eligible projects in the existing store, without moving or merging their source repositories.

```mermaid
flowchart LR
    A[GitHub subscriptions] --> B[Discover and filter]
    B --> C[Validate candidates]
    C --> D[Native store registration]
    D --> E[User chooses what to install]
```

## Features and status

| Capability | Status |
| --- | --- |
| Marketplace and HACS registration contracts | Source verified; offline probe |
| GitHub user and organization discovery | Implemented; see CI |
| Pagination, ETags, topic and fork filters | Implemented; see CI |
| Candidate classification and domain conflict detection | Implemented; see limitations |
| Registration and reconciliation engine | Implemented offline; native runtime validation pending |
| Automatic scheduled registration | Implemented; runtime validation pending |
| HA configuration, diagnostics and manual sync | Implemented; runtime validation pending |
| JSON catalogue subscriptions and export | Implemented; runtime validation pending |
| Persistent automatically generated discovery catalogue | Implemented; runtime validation pending |

## Subscribe to a GitHub account — no catalogue required

Enter a GitHub username such as `ArrowSK` (or `org:NAME` for an organization). Repository Sync scans public repositories, classifies compatible projects and builds its own internal catalogue. The latest complete discovery snapshot is stored in Home Assistant's private, atomic Store, replacing the previous snapshot on each successful scan. Removed or excluded discoveries disappear from the cache; native store entries are not removed. The cache survives restart, has a fixed 2 MiB payload limit and contains only compact candidate metadata, not source code or credentials. Failed discovery leaves the previous snapshot marked stale; it is never used for registration. Temporary HTTP response caches are cleared after each scan.

## Optional curated catalogues

Subscribe to public JSON files on raw.githubusercontent.com as well as GitHub accounts. A catalogue can contain repositories from many developers. See the [example](examples/catalogue.json), [schema](docs/catalogue.schema.json) and [catalogue guide](docs/checkpoint-5.md). Global topic, fork and exclusion filters apply to all sources. Automatic registration remains opt-in; catalogue changes do not install or remove anything.

## Compatibility and installation

Minimum Core 2026.8.0; native Marketplace from 2026.11.0, legacy HACS from 2.0.5. No maximum version or per-release allowlist. Runtime capability checks fail closed on incompatible native APIs. Compatible upgrades do not require reauthorization; store replacement or changed settings do. English, Hungarian, Russian and Ukrainian follow Home Assistant's UI language. Diagnostic codes remain stable for troubleshooting. See the [controlled installation guide](docs/installation.md), [release gate](docs/checkpoint-6.md), [changelog](CHANGELOG.md) and [security policy](SECURITY.md), [security review](docs/security-review.md). Use the latest security release for controlled testing.

## Manage from Home Assistant

Open **Settings → Devices & services → Marketplace Repository Sync → Configure**. Choose **Authorize and synchronize now** to confirm registration and run the first synchronization. Repository results and review shows named repositories, actual registration outcomes, review reasons and GitHub links. Separate actions authorize, synchronize or revoke registration, and Subscription settings edits the sources and scan interval; Advanced settings manages optional filters and credentials. Use comma-separated accounts or catalogue URLs. The interval is a numeric field (1–168 hours), not a slider. The configuration UI uses the authenticated administrator; no YAML is required. Existing Developer Tools actions remain supported.

## Safety by design

The synchronizer will register repositories only; it will never automatically install, update, uninstall, remove or replace integrations. Native Marketplace/HACS remains responsible for installation and version management. Third-party integrations are not security-reviewed merely because they are discovered. An administrator must explicitly authorize subscriptions and retain native security checks.

Discovery is read-only and provisional; a candidate is not a guarantee of native compatibility. Existing installations and Home Assistant configuration remain untouched.

## Development

- [Checkpoint 1: native registration interfaces](docs/checkpoint-1.md)
- [Checkpoint 2: discovery](docs/checkpoint-2.md)
- [Checkpoint 3: safe registration and reconciliation](docs/checkpoint-3.md)
- [Checkpoint 4: native Home Assistant integration](docs/checkpoint-4.md)
- [Checkpoint 5: curated catalogue subscriptions](docs/checkpoint-5.md)
- [Persistent discovery cache design](docs/discovery-cache.md)
- [Checkpoint 6: release engineering](docs/checkpoint-6.md)
- [Forward compatibility and translations](docs/forward-compatibility.md)
- [Agent and contributor instructions](AGENTS.md)

```bash
python tools/probe.py --self-test
python -m unittest discover -s tests -v
```

The standalone registration probe is a development tool. Live Home Assistant testing is postponed until the stable release is ready and the maintainer authorizes it. No credentials are needed for offline tests.

## Roadmap

1. Native registration contract and offline proof of concept.
2. GitHub discovery and eligibility engine.
3. Safe registration adapters and reconciliation.
4. Home Assistant config/options flow, coordinator, diagnostics.
5. Curated catalogue subscriptions.
6. Security, packaging, stable release and authorized runtime validation.

Independent community project; not affiliated with or endorsed by Home Assistant or HACS.

### GitHub quota handling

A token is optional. Public repository classification uses a bounded compact cache, refreshed when push metadata changes and always checked against a current repository tree before native writes. If GitHub limits requests, the integration stores the reset deadline, preserves completed discovery work and resumes authorized synchronization after the deadline. No raw HTTP responses or credentials are stored in the classification cache. Very large or frequently changing accounts can still need several quota windows; a public-read token remains optional.

Configuration navigation: use Back to main menu on result and confirmation pages, or Return to menu without saving on edit forms. Repository results are selectable; open a repository, inspect its explanation, and retry only that repository after fixing the reported problem. No validation override is offered. Saving an options form uses the native Home Assistant save lifecycle and closes the dialog.
