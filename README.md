<div align="center">
  <img src="custom_components/marketplace_sync/brand/icon.png" width="112" height="112" alt="Marketplace Repository Sync icon">
  <h1>Marketplace Repository Sync</h1>
  <p><strong>Subscribe once. Discover new repositories automatically.</strong></p>
  <p>Personal repository subscriptions for Home Assistant Marketplace and legacy HACS.</p>
  <p>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/checkpoint-1.yml"><img alt="Offline tests" src="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/checkpoint-1.yml/badge.svg"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/release.yml"><img alt="Release gate" src="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/release.yml/badge.svg"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/ArrowSK/Marketplace-Repository-Sync?style=flat-square"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/validate.yml"><img alt="HACS and hassfest" src="https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/workflows/validate.yml/badge.svg"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/ArrowSK/Marketplace-Repository-Sync?style=flat-square"></a>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/issues"><img alt="GitHub issues" src="https://img.shields.io/github/issues/ArrowSK/Marketplace-Repository-Sync?style=flat-square"></a>
  </p>
  <p>
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/releases"><strong>Releases</strong></a> ·
    <a href="docs/installation.md"><strong>Setup and troubleshooting</strong></a> ·
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync/issues/new"><strong>Report an issue</strong></a> ·
    <a href="https://github.com/ArrowSK/Marketplace-Repository-Sync"><strong>GitHub</strong></a>
  </p>
</div>

Follow a GitHub user, organisation or curated list from Home Assistant. When a publisher adds a public repository, Repository Sync checks whether your store can register it. You decide what to install. The integration never installs, updates or removes software.

**Custom repository only.** Add `https://github.com/ArrowSK/Marketplace-Repository-Sync` as an **Integration** using the [installation guide](docs/installation.md). This project is outside the default catalog.

Registration relies on internal Marketplace and HACS methods. An update can change their behaviour even if their signatures still match. If the [compatibility checks](docs/forward-compatibility.md) fail, registration stops. Use preview to inspect the results before authorizing synchronization.

**Version 1.1.6 is live.** Manual synchronization registered two new repositories in native Marketplace on Home Assistant Core 2026.12.2. Both remained available for installation. [View the verified results](docs/installation.md#check-the-result).

**Upgrading from 1.1.5?** Version 1.1.6 handles an unchanged removed-repositories feed on Core 2026.12.2. It cross-checks the current removal list with Marketplace before proceeding. No Core changes are needed. [Check your scan result](docs/installation.md#check-the-result) after upgrading.

## Start with a preview

1. Follow the [installation guide](docs/installation.md). Use native Marketplace on Core 2026.11 or later, or HACS 2.0.5 or later on Core 2026.8–2026.10.
2. Add **Marketplace Repository Sync** under **Settings → Devices & services**. Enter a GitHub user such as `ArrowSK` or an organisation such as `org:Example`. A token is optional.
3. Press **Scan now (preview)** on the integration device. Open **Configure → Repository results and review** to inspect candidates. Preview does not add repositories.
4. If you trust the sources, an administrator can choose **Authorize and synchronize now**. This also covers future eligible repositories from those sources. The default interval is six hours.

## Did it work?

| What you see | What it means |
| --- | --- |
| Discovered or eligible repositories | GitHub discovery found projects. Native validation may still block them. |
| Authorized | An administrator granted permission. Check the latest scan separately. |
| Cached | Home Assistant restored discovery data after a reload. Check the previous scan in History. |
| Blocked | Inspect the **Scan status** sensor’s `error` attribute. [Troubleshooting](docs/installation.md#check-the-result) covers feed failures and recovery. |
| Complete | Check **Newly registered**, **Already registered**, **Deferred repositories** and individual results. Verify the repository appears in the store. A repeat scan can legitimately add zero repositories. |

## Managing subscriptions

Use **Configure → Subscription settings** to edit sources and the interval. **Advanced settings** controls the GitHub token, topic, exclusions and forks. Saving changes revokes registration permission. **Revoke registration authorization** stops future automatic registration and leaves existing store entries in place.

For a list spanning several publishers, use a public JSON catalogue on `raw.githubusercontent.com`. See the [example](examples/catalogue.json), [schema](docs/catalogue.schema.json) and [catalogue guide](docs/checkpoint-5.md). Review third-party code before installing it.

The interface follows Home Assistant’s language setting for English, Hungarian, Russian and Ukrainian. [Release history](CHANGELOG.md) · [Security policy](SECURITY.md) · [Cache and privacy](docs/discovery-cache.md) · [Compatibility](docs/forward-compatibility.md)

## Development

Run the offline checks from the repository root.

```bash
python -m compileall -q custom_components tools tests
python tools/probe.py --self-test
python -m unittest discover -s tests -v
```

See the [contributor instructions](AGENTS.md), [native interfaces](docs/checkpoint-1.md), [discovery](docs/checkpoint-2.md), [registration](docs/checkpoint-3.md), [Home Assistant lifecycle](docs/checkpoint-4.md) and [release checks](docs/checkpoint-6.md).

Independent community project. No affiliation with or endorsement by Home Assistant or HACS.
