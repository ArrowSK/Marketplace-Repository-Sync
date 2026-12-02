# Controlled installation and configuration

Do not install from the default branch. Wait for a published versioned release and explicit authorization for checkpoint 7. Runtime compatibility is pending. Back up your HA configuration before any installation.

## Compatibility

- Native Marketplace: Home Assistant Core 2026.11.0, 2026.11.1, 2026.11.2, 2026.11.3 (source-reviewed).
- Legacy HACS: HACS 2.0.5 with Home Assistant Core 2026.8.0 (source-reviewed).
- Other versions: preview may work, but registration is blocked. Do not downgrade merely to use this integration. Check your Core version in Settings → About.

## After authorization for testing

In native Marketplace, add ArrowSK/Marketplace-Repository-Sync as a custom Integration repository. On legacy HACS, use Custom repositories → Integration with the same repository. Select the published release. Alternatively, download marketplace_sync.zip, verify its SHA-256 against the attached checksum, and extract the contents into config/custom_components/marketplace_sync/. Do not overwrite any other integration. Restart HA only when explicitly ready.

In Settings → Devices & services → Add integration, search for Marketplace Repository Sync. Enter a GitHub username such as ArrowSK (one per line); use org:NAME for organizations. JSON catalogues are optional. Leave the token blank unless needed. Default interval: 6 hours. Save, then press Scan now (preview). Review discovered/eligible/review and cache sensors. Preview does not register anything.

To opt in, as an active administrator open Developer tools → Actions and invoke marketplace_sync.authorize with confirm: true. For native Marketplace, first accept its warning and connect GitHub through its own UI. Then marketplace_sync.sync performs registration only. The scheduled scan runs after the configured interval. Changing options, backend identity or version requires reauthorization. marketplace_sync.revoke disables automatic registration. No repository is automatically installed or removed.

Troubleshooting: rate_limited means GitHub quota; use a limited public-read token or wait for reset. unsupported_backend_version requires a source-reviewed release. backend_reauthorization_required means reauthorize after reviewing the change. write_uncertain requires manual investigation; do not delete the journal to force a retry. Cache stale means refresh did not complete; stale data cannot trigger registration. Diagnostics exclude credentials and repository names. Removing the integration leaves native catalogue entries and the recovery journal untouched.
