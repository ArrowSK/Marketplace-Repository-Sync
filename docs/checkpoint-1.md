# Checkpoint 1 — native registration feasibility

Date: 2026-12-02. Evidence: Home Assistant Core tag 2026.11.0 and legacy HACS main source as retrieved on this date. HACS release pinning remains an acceptance task.

## Verified source contracts

| Operation | Marketplace | Legacy HACS |
|---|---|---|
| Enumerate | marketplace/repositories/list | hacs/repositories/list |
| Classify | marketplace/repositories/detect | no equivalent in inspected repositories.py |
| Register | marketplace/repositories/add | hacs/repositories/add |
| Categories | integration, plugin, theme, template | integration, plugin, theme, template, appdaemon, python_script |

Commands use HA's authenticated WebSocket protocol. List accepts optional categories; results are arrays with id, full_name, category, domain, installed and other fields. Marketplace detection accepts repository (owner/name or GitHub URL) and returns {categories: [...]}. Both add commands require repository and category; Marketplace uses a null/empty success result, HACS returns an empty object even for some failures. Always re-list and verify the actual entry, category and installed flag; never infer registration from a success envelope alone. List can omit entries that have never been fetched; absence is not definitive proof of non-registration.

Marketplace info returns warning_accepted and github_connected for the authenticated user. All listed commands require admin; detect/add additionally require that user's acceptance of the current Marketplace warning and an active GitHub connection. Fail closed on not_loaded, unauthorized, warning_not_accepted, github_not_connected, rate limits or unknown response schemas. Never accept warnings programmatically. Only fall back to HACS if Marketplace list explicitly returns unknown_command. Do not fall back on setup, auth or network failure.

Marketplace manager lives in the loaded config entry's runtime_data; HACS manager lives in hass.data["hacs"]. Both provide async_register_repository with validation enabled by default. Marketplace additionally provides async_detect_categories. Both registration implementations may return validation errors or return without creating a repository. In-process use is a candidate, not an approved public API. The WebSocket wrapper enforces user-specific gates; direct manager calls do not automatically enforce them. Before shipping any in-process adapter, enforce the same checks against the explicitly authorizing administrator and pause after warning version changes, admin removal, or disconnected GitHub. Verify persistence through the native storage lifecycle, duplicate/removed handling and rename behavior. Do not clear skip lists automatically (native manual add does clear the skip marker).

## References (inspected)

- [Marketplace WebSocket handlers, Core 2026.11.0](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/marketplace/websocket/repositories.py)
- [Marketplace authorization decorator](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/marketplace/websocket/decorators.py)
- [Marketplace manager](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/marketplace/base.py)
- [Marketplace categories](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/components/marketplace/enums.py)
- [Upstream WebSocket tests](https://github.com/home-assistant/core/blob/2026.11.0/tests/components/marketplace/test_websocket_api.py)
- [Legacy HACS WebSocket handlers](https://github.com/hacs/integration/blob/main/custom_components/hacs/websocket/repositories.py)
- [Legacy HACS manager](https://github.com/hacs/integration/blob/main/custom_components/hacs/base.py)
- [Legacy HACS categories](https://github.com/hacs/integration/blob/main/custom_components/hacs/enums.py)
- [HA-MCP dual backend reference](https://github.com/homeassistant-ai/ha-mcp/pull/2900)

## Runnable probe

Use an isolated test HA instance. Install aiohttp in a local virtual environment: `python3 -m pip install aiohttp`. Run `python3 tools/probe.py --self-test` for offline checks.

Read-only: `python3 tools/probe.py --url https://YOUR-TEST-HA --repository owner/repo`. For HACS, provide an explicitly known category with `--category integration`; detection is not available in the inspected HACS handler. The probe prompts for an admin token locally. HTTPS is required except loopback; explicitly opting into insecure HTTP exposes the token on the network and is discouraged. Use a temporary token, revoke it after the test. Do not pass credentials in command-line arguments, logs or GitHub.

Optional write test: append `--register` on a disposable instance, with a known public, uninstalled, compatible test repository. The probe refuses ambiguous categories and verifies the re-listed entry. It does not install, remove, update, restart, or change warning settings. A failed or uncertain registration must be investigated, not retried blindly.

## Acceptance matrix

- [x] Verify versioned Marketplace list/detect/add schemas and authorization against source and upstream tests.
- [x] Verify HACS list/add behavior and success-envelope limitation.
- [x] Identify manager entry points and category enum mapping.
- [ ] Pin and test a supported released HACS version.
- [x] Run offline probe checks.
- [ ] Stage HA 2026.11.x and legacy HA/HACS: list, detect/classify, register exactly one test repository, verify uninstalled, rerun without duplicate.
- [ ] Verify refusal for wrong category, removed/blocked repository, rate limit, missing GitHub connection, admin without accepted warning, non-admin.
- [ ] Verify catalogue entry persists after staging restart; no change to previously installed components or entities.
- [ ] Validate an authorized in-process adapter without a stored extra admin token; choose production transport only after tests pass.
- [ ] Read-only production scan via HA MCP; record exact installed Core/store versions before any production registration.

No live HA test has been performed. Maintainer decision (2026-12-02): defer all live Home Assistant testing until the stable release is ready and explicitly authorized. Offline syntax and contract tests passed in [GitHub Actions](https://github.com/ArrowSK/Marketplace-Repository-Sync/actions/runs/46911149320). The source contract is established; end-to-end feasibility and persistence are not yet proven. Do not treat this checkpoint as released software.
