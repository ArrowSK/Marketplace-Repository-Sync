# Installation and configuration

Back up your Home Assistant configuration before installation. Use a [published release](https://github.com/ArrowSK/Marketplace-Repository-Sync/releases), as the default branch may contain unreleased changes. Start with preview to check the sources before authorizing registration.

## Compatibility

- Native Marketplace: Core 2026.11.0 or later, if native capabilities remain compatible.
- Legacy HACS: HACS 2.0.5 or later on Core 2026.8.0 or later without native Marketplace.
- No maximum version. Missing or incompatible native interfaces block writes; preview remains available. Check Core version in Settings → About. UI language follows HA (en, hu, ru, uk).

## Install and configure

In native Marketplace, add `https://github.com/ArrowSK/Marketplace-Repository-Sync` as a custom Integration repository. On legacy HACS, use Custom repositories → Integration with the same repository. Select the published release. Alternatively, download marketplace_sync.zip, verify its SHA-256 against the attached checksum, and extract the contents into config/custom_components/marketplace_sync/. Do not overwrite any other integration. Restart HA only when explicitly ready.

In Settings → Devices & services → Add integration, search for Marketplace Repository Sync. Enter a GitHub username such as ArrowSK (comma-separated); use org:NAME for organizations. JSON catalogues are optional. Optional filters and GitHub credentials are in Configure → Advanced settings. Leave the token blank unless needed. The numeric interval field accepts whole hours from 1 to 168. Existing newline-delimited configuration is preserved. Default interval: 6 hours. Save, then press Scan now (preview). Review discovered/eligible/review and cache sensors. Preview does not register anything.

To opt in, open the integration's Configure menu and choose Authorize and synchronize now, then confirm. The menu also provides separate authorization, synchronization, revocation and subscription settings. Alternatively, as an active administrator open Developer tools → Actions and invoke marketplace_sync.authorize with confirm: true. For native Marketplace, first accept its warning and connect GitHub through its own UI. Then marketplace_sync.sync performs registration only. The scheduled scan runs after the configured interval. Changing options or backend identity requires reauthorization. Compatible version upgrades do not; native warning acceptance is still required. Existing v1.0 and v1.1.0 consent requires one-time reauthorization for the hardened contract. If journal_missing is reported, recover the original journal from backup rather than recreating it. marketplace_sync.revoke disables automatic registration. No repository is automatically installed or removed.

## Check the result

On 20 December 2026, an administrator ran **Synchronize now** with version 1.1.6 on Home Assistant Core 2026.12.2. Native Marketplace confirmed two new custom repositories. Both remained uninstalled. The scan also recognized nine existing repositories, held three for review and deferred none. Your counts will depend on the subscriptions and the repositories already in your store.

Look at **Scan status** on the integration device. In **History**, find the last transition after **Reconciling**. A reload restores discovery counts and resets the live registration counters. The **Last scan** timestamp records discovery and can advance even when registration fails. Scheduled intervals start again when the integration loads.

- **Blocked** — Inspect the `error` attribute in **Developer tools → States**. In release 1.1.5, `native_catalogue_unavailable` covers both unreachable categories and safety feeds. Version 1.1.6 distinguishes `native_removed_feed_unavailable` and `native_critical_feed_unavailable` and retains these catalogue errors with the discovery snapshot across reloads. A cached error describes the earlier scan.
- **Marketplace feed failure** — In the native Marketplace integration diagnostics inspect only `unreachable_feeds` and `unreachable_categories`. Do not post the full diagnostics. General catalogue connectivity can be healthy while a specific feed is flagged. If verification fails, wait for the next Marketplace refresh and scheduled scan. Do not edit storage or disable safety checks.
- **Complete** — Open **Repository results and review** and verify a newly registered project in the native store. On the next run it should already exist. **Synchronize now** can add repositories. Use **Scan now (preview)** for a read-only check.

### Core 2026.12.2

The [Marketplace client](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/marketplace/data_client.py#L126-L174) raises `NotModifiedError` on HTTP 304. This [inherits from MarketplaceError](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/marketplace/exceptions.py). The [removed feed handler](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/marketplace/base.py#L1346-L1360) treats that exception like an outage. A genuine outage can produce the same diagnostic. Reauthorizing cannot repair the feed.

Starting with 1.1.6, if only the removed feed is flagged, Repository Sync requires successful, unconditional HTTP 200 downloads of both canonical safety feeds. The removed list must be nonempty and every name must also appear in Marketplace’s own removal inventory. Additional native exclusions remain blocked. An expired or malformed response, a missing removal, an unreachable category or another failed feed stops registration. The integration leaves Core’s flags and caches untouched.

After upgrading, check **Scan status** after the next scheduled run. An administrator who has already authorized registration can use **Synchronize now** to run sooner. Existing authorization remains valid if the settings and store identity are unchanged.

### Other issues

`rate_limited` means GitHub quota exhaustion. Use a limited public-read token or wait for reset. backend_incompatible means the native interface changed; report it and do not bypass the checks. backend_reauthorization_required means reauthorize after reviewing the change. write_uncertain requires manual investigation; do not delete the journal to force a retry. Cache stale means refresh did not complete; stale data cannot trigger registration. Diagnostics exclude credentials and repository names. Removing the integration leaves native catalogue entries and the recovery journal untouched.

If authorization reports `invalid_native_domain` on v1.1.1 or earlier, update to v1.1.2 or newer. Marketplace permits legacy hyphenated domains in its existing catalogue. Do not remove native repositories or edit storage to work around this error.

In Configure → Repository results and review, review items appear first, with repository links and the actual reason. Resolve packaging or identity issues at the source, then synchronize again. No manual override of native safety checks is provided. If GitHub quota is exhausted, the dialog reports the reset time; an already authorized integration retries automatically. If initial authorization itself failed, authorize again after reset. The cache is bounded and does not replace current native validation.

Configuration navigation: confirmation and result screens have Back to main menu. On settings forms, select Return to menu without saving and submit to discard changes; actual saves close the dialog using HA's native options lifecycle. In Repository results and review, select an individual repository and use OK to return to the list or Check again and register if eligible. The latter requires explicit confirmation, existing authorization and a fresh scan. Only the selected repository can be registered by that action; genuine conflicts and safety holds remain blocked. Normal scheduled synchronization is unchanged.
