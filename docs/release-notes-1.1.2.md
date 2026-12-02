# Native inventory compatibility fix

Fixes authorization blocked by legitimate hyphenated domains in the existing native catalogue. Native repository identity, ownership, validation, journal, warning and security checks remain enforced. No changes to existing installations or native catalogue entries. New-candidate discovery remains strict. Update the integration, restart Home Assistant as required for custom integration updates, then authorize and synchronize. Runtime confirmation pending.

The Configure menu now provides an authenticated administrator workflow for authorization, synchronization and revocation, with progress and localized results. No developer tools required.
Compact configuration forms use native single-line selectors, numeric hours (1–168), and separate advanced settings. Saved subscriptions and credentials are preserved.