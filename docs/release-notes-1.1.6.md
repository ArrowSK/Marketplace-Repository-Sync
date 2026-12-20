## Marketplace removal checks

Core 2026.12.2 can mark an unchanged removal list as unavailable. Repository Sync now cross-checks every removal from the fresh public feed against Marketplace before registering anything when this is the only flag. The combined exclusion list remains in force. No Core patch or storage edit is needed.

- Distinguish feed failures and retain the diagnostic across reloads.
- Include source branding, HACS and hassfest checks, and updated setup and troubleshooting guidance.
- Existing subscriptions and authorization are preserved. Check the next scheduled scan or use **Synchronize now** if you intend to register eligible repositories.

Validation uses synthetic registration and isolated Core packages. Live end-to-end registration has not been verified. See the [installation guide](https://github.com/ArrowSK/Marketplace-Repository-Sync/blob/v1.1.6/docs/installation.md).
