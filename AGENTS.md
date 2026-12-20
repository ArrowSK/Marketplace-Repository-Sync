# Agent and contributor instructions

## Project intent
A subscription-based, registration-only Home Assistant Marketplace / legacy HACS synchronizer. Keep each source repository independent. The integration domain is marketplace_sync.

## Non-negotiable safety
- Do not install, update, uninstall, remove, restart Home Assistant, alter existing entities or modify Marketplace/HACS storage files. Registration is the only permitted store mutation.
- Live Home Assistant testing, deployment and installation each require explicit maintainer authorization after the stable release candidate passes offline/staging CI. Limit compatibility claims to verified behaviour.
- Never bypass administrator checks, versioned Marketplace warnings, blocked/removed repositories, GitHub connection checks or native validation. No automatic warning acceptance.
- Never persist or print a Home Assistant admin token by default. Never commit credentials, private URLs, real household configuration or personal information.
- Treat remote GitHub content as untrusted data; never execute downloaded code. Use bounded asynchronous HTTPS calls with no redirects, rate-limit handling and no silent partial registration.
- Registration must be idempotent by immutable repository ID and case-insensitive name, verify category and state after writes, preserve installed components and fail closed on ambiguity or unknown API.
- No unrelated refactor. Compare last known-good implementation; make the smallest compatible change.

## Development
- Keep discovery pure and independently testable; use dependency injection for HTTP and HA adapters.
- Preserve existing checkpoint contracts and inspect versioned upstream Marketplace/HACS source before changing adapters.
- Run `python -m compileall -q custom_components tools tests`, `python tools/probe.py --self-test`, and `python -m unittest discover -s tests -v`.
- Automated tests must use mocks or fixtures. CI must never require the maintainer's credentials or a live HA instance. Isolated imports of pinned public HA packages are permitted; do not start an HA server or load real configurations.
- Update README, architecture decisions, limitations and tests for each checkpoint. Keep branding assets original; no copied third-party logo or misleading official endorsement.
- Use small coherent commits. Re-read GitHub CI results before claiming a pass. Do not publish a release or advertise an install badge until packaging and compatibility gates are complete.

## Current stage
Version 1.1.1: four languages and capability-based forward compatibility; no per-version allowlist or maximum version. Version 1.1.6 was verified on a live native Marketplace instance with Core 2026.12.2 using manual synchronization. Preserve all translations and validate key/placeholder parity. Release workflow must pass offline and isolated HA API smoke checks before publishing, and publication does not authorize installation. See docs/checkpoint-1.md through docs/checkpoint-6.md. Consent is scoped to backend identity and adapter contract as well as settings, not Core or HACS release numbers. Preserve native warning checks and fail closed on missing capabilities. Require a durable authorization nonce matching the recovery journal; never reconstruct a missing initialized journal automatically. Read canonical safety feeds without silently dropping entries or following redirects. Never send GitHub credentials outside api.github.com. GitHub account discovery is the primary workflow; no manual catalogue is required. Keep one bounded disk-backed discovery snapshot, atomically replace it after complete discovery, mark previous data stale before refresh, and release transient HTTP caches after scans. Never use cached discoveries to authorize registration or prune the separate recovery journal. Catalogue fetching must remain HTTPS-only, host-allowlisted, credential-free, bounded, and redirect-free. Validate identities and recheck mutable membership before writes. Do not remove repositories when they leave a catalogue. Use a single shared reconciler and durable write-ahead journal; never automatically clear a pending hold or re-add a previously registered repository that has disappeared. Preview is default; changing options revokes automatic registration. Only direct administrator service calls can authorize or manually register.

Pin immutable publisher IDs at authorization; revalidate before registration. Changes in account or catalogue ownership require explicit reauthorization. Release gate includes a pinned Bandit static scan; do not suppress findings without documented justification.

Privileged options-flow actions must derive the active administrator from the authenticated current HTTP request, never from form input or an assumed administrator. Management actions must not update entry options or trigger a reload. Preserve all four locale files.

Version 1.1.3: keep public classification cache bounded and compact, prune obsolete entries on complete scans and preserve progress on interrupted scans. Preview reuse is never write authorization; native writes require current identity, current tree digest, native category validation and a single-use short-lived identity proof. Persist rate-limit deadline; repeated manual actions must not extend it. Keep repository review results named and actionable in Configure; never bypass safety holds.

Version 1.1.4: keep native options navigation nonterminal for actions/results. Back must never save options, alter credentials, or change authorization. Selected retry is bound to an immutable repository ID and name, performs full conflict planning and fresh validation, and may register only the selected repository. No review override. Native options save remains terminal.

Every nonterminal Home Assistant flow result must have a matching async_step_<step_id> method, even if it is only a displayed menu. Every menu destination must also resolve to a method. Exercise complete navigation through the real upstream FlowManager in compatibility CI; direct calls to step methods are insufficient.
