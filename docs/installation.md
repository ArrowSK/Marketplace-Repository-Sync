# Controlled installation and configuration

Do not install from the default branch. Wait for a published versioned release and explicit authorization for checkpoint 7. Runtime compatibility is pending. Back up your HA configuration before any installation.

## Compatibility

- Native Marketplace: Core 2026.11.0 or later, if native capabilities remain compatible.
- Legacy HACS: HACS 2.0.5 or later on Core 2026.8.0 or later without native Marketplace.
- No maximum version. Missing or incompatible native interfaces block writes; preview remains available. Check Core version in Settings → About. UI language follows HA (en, hu, ru, uk).

## After authorization for testing

In native Marketplace, add ArrowSK/Marketplace-Repository-Sync as a custom Integration repository. On legacy HACS, use Custom repositories → Integration with the same repository. Select the published release. Alternatively, download marketplace_sync.zip, verify its SHA-256 against the attached checksum, and extract the contents into config/custom_components/marketplace_sync/. Do not overwrite any other integration. Restart HA only when explicitly ready.

In Settings → Devices & services → Add integration, search for Marketplace Repository Sync. Enter a GitHub username such as ArrowSK (comma-separated); use org:NAME for organizations. JSON catalogues are optional. Optional filters and GitHub credentials are in Configure → Advanced settings. Leave the token blank unless needed. The numeric interval field accepts whole hours from 1 to 168. Existing newline-delimited configuration is preserved. Default interval: 6 hours. Save, then press Scan now (preview). Review discovered/eligible/review and cache sensors. Preview does not register anything.

To opt in, open the integration's Configure menu and choose Authorize and synchronize now, then confirm. The menu also provides separate authorization, synchronization, revocation and subscription settings. Alternatively, as an active administrator open Developer tools → Actions and invoke marketplace_sync.authorize with confirm: true. For native Marketplace, first accept its warning and connect GitHub through its own UI. Then marketplace_sync.sync performs registration only. The scheduled scan runs after the configured interval. Changing options or backend identity requires reauthorization. Compatible version upgrades do not; native warning acceptance is still required. Existing v1.0 and v1.1.0 consent requires one-time reauthorization for the hardened contract. If journal_missing is reported, recover the original journal from backup rather than recreating it. marketplace_sync.revoke disables automatic registration. No repository is automatically installed or removed.

Troubleshooting: rate_limited means GitHub quota; use a limited public-read token or wait for reset. backend_incompatible means the native interface changed; report it and do not bypass the checks. backend_reauthorization_required means reauthorize after reviewing the change. write_uncertain requires manual investigation; do not delete the journal to force a retry. Cache stale means refresh did not complete; stale data cannot trigger registration. Diagnostics exclude credentials and repository names. Removing the integration leaves native catalogue entries and the recovery journal untouched.

If authorization reports `invalid_native_domain` on v1.1.1 or earlier, update to v1.1.2 or newer. Marketplace permits legacy hyphenated domains in its existing catalogue. Do not remove native repositories or edit storage to work around this error.

In Configure → Repository results and review, review items appear first, with repository links and the actual reason. Resolve packaging or identity issues at the source, then synchronize again. No manual override of native safety checks is provided. If GitHub quota is exhausted, the dialog reports the reset time; an already authorized integration retries automatically. If initial authorization itself failed, authorize again after reset. The cache is bounded and does not replace current native validation.

Configuration navigation: confirmation and result screens have Back to main menu. On settings forms, select Return to menu without saving and submit to discard changes; actual saves close the dialog using HA's native options lifecycle. In Repository results and review, select an individual repository and use OK to return to the list or Check again and register if eligible. The latter requires explicit confirmation, existing authorization and a fresh scan. Only the selected repository can be registered by that action; genuine conflicts and safety holds remain blocked. Normal scheduled synchronization is unchanged.
