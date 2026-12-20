"""Isolated API smoke checks against installed, pinned Home Assistant packages.

Never instantiate/start Home Assistant, contact a real instance, load a household
configuration or perform native registration. Actual APIs are imported and
forms/entities are constructed with synthetic fixtures.
"""
from __future__ import annotations

import ast
import inspect
import homeassistant
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from homeassistant.const import __version__
from homeassistant.core import CoreState, SupportsResponse
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant import config_entries
from custom_components.marketplace_sync import config_flow, sensor, button, ha_backend, diagnostics
from custom_components.marketplace_sync.runtime import Status


class UIActionSmoke(unittest.IsolatedAsyncioTestCase):
    async def test_removed_feed_on_affected_core(self):
        """Reproduce the unchanged-feed path on Core with a synthetic inventory."""
        if __version__ != "2026.12.2":
            self.skipTest("Regression fixture targets Core 2026.12.2")
        from homeassistant.components.marketplace.base import MarketplaceManager, Repositories
        from homeassistant.components.marketplace.exceptions import NotModifiedError
        from custom_components.marketplace_sync.safety_feed import fetch_safety_names
        from tests.test_registration import Manager, backend

        manager = Manager()
        manager.repositories = Repositories()
        manager.repositories.removed_repository("Owner/Removed")
        manager.system.removed = False
        manager.data_client = SimpleNamespace(
            async_get_removed=AsyncMock(side_effect=NotModifiedError()))
        manager._async_feed_not_reached = MarketplaceManager._async_feed_not_reached.__get__(manager)
        await MarketplaceManager.async_handle_removed_repositories(manager)
        self.assertEqual(manager.unreachable_feeds, {"removed"})
        transport = AsyncMock()
        transport.get.side_effect = [(200, {}, b'[{"repository":"Owner/Removed"}]'),
                                     (200, {}, b'[{"repository":"Owner/Critical"}]')]
        feeds = await fetch_safety_names(transport)
        snapshot = await backend(manager, critical=AsyncMock(return_value=feeds)).snapshot()
        self.assertEqual({name.casefold() for name in snapshot.blocked_names},
                         {"owner/removed", "owner/critical"})
        self.assertEqual(manager.unreachable_feeds, {"removed"})
        self.assertFalse(manager.writes)

    async def test_ui_uses_authenticated_principal(self):
        from homeassistant.components.http import KEY_AUTHENTICATED, KEY_HASS_USER
        from unittest.mock import patch
        class Request(dict):
            method = "POST"
            path = "/api/config/config_entries/options/flow/fixture"
        user = SimpleNamespace(id="fixture-admin", is_active=True, is_admin=True, system_generated=False)
        req = Request({KEY_AUTHENTICATED: True, KEY_HASS_USER: user})
        with patch.object(ha_backend, "admin", AsyncMock(return_value=True)) as check:
            self.assertEqual(await config_flow.options_admin(None, req, "fixture"), user.id)
            check.assert_awaited_once_with(None, user.id)
            self.assertIsNone(await config_flow.options_admin(None, req, "wrong"))
            user.is_admin = False
            self.assertIsNone(await config_flow.options_admin(None, req, "fixture"))
            self.assertIsNone(await config_flow.options_admin(None, None, "fixture"))
    async def test_ui_rate_limit_explains_retry(self):
        from types import SimpleNamespace
        runtime=SimpleNamespace(authorize=AsyncMock(),run=AsyncMock(return_value=Status(state="rate_limited",error="github_rate_limit")),request_cache=SimpleNamespace(retry_at=2000000000))
        reason, details=await config_flow.run_ui_action(runtime,"sync","fixture")
        self.assertEqual(reason,"rate_limited")
        self.assertIn("UTC",details["retry"])

    async def test_back_discards_unsaved_settings(self):
        from unittest.mock import patch
        flow = config_flow.OptionsFlow()
        flow.flow_id = "fixture"
        flow.handler = "marketplace_sync"
        with patch.object(flow, "async_create_entry") as save:
            result = await flow.async_step_subscriptions({"back_to_menu":True})
            self.assertEqual(result["step_id"], "init")
            save.assert_not_called()
        result = await flow.async_step_sync()
        self.assertIn("back", result["menu_options"])
        result = await flow.async_step_back()
        self.assertEqual(result["step_id"],"init")
        self.assertIsNone(flow._pending_action)

    async def test_result_menu_does_not_close_or_save_flow(self):
        flow = config_flow.OptionsFlow()
        flow.flow_id = "fixture"
        flow.handler = "marketplace_sync"
        result = flow._result_menu("authorized")
        self.assertEqual(result["step_id"], "result_authorized")
        self.assertIn("back", result["menu_options"])
        self.assertIn("repository_results", result["menu_options"])

    async def test_review_selection_has_native_menu_labels(self):
        from unittest.mock import patch, PropertyMock
        flow = config_flow.OptionsFlow()
        flow.flow_id = "fixture"
        flow.handler = "marketplace_sync"
        row={"repository":"Owner/One","repository_id":1,"status":"review","reason":"missing_hacs_manifest"}
        runtime=SimpleNamespace(repository_results=AsyncMock(return_value=((row,),True)),
            repository_target=AsyncMock(return_value=(1,"Owner/One")))
        entry=SimpleNamespace(runtime_data=runtime)
        flow.hass=SimpleNamespace(config_entries=SimpleNamespace(async_loaded_entries=lambda _: [entry]))
        with patch.object(config_flow,"options_admin",AsyncMock(return_value="fixture")), patch.object(
                config_flow.OptionsFlow,"config_entry",new_callable=PropertyMock,return_value=entry):
            result=await flow.async_step_repository_results()
            self.assertEqual(result["menu_options"],["repository_0","back"])
            self.assertEqual(result["description_placeholders"]["repo0"],"Owner/One")
            detail=await flow.async_step_repository_0()
            self.assertEqual(detail["step_id"],"repository_detail")
            self.assertIn("retry_selected",detail["menu_options"])
            runtime.repository_target.return_value=(2,"Owner/One")
            stale=await flow.async_step_repository_0()
            self.assertEqual(stale["step_id"],"result_action_failed")

    async def test_selected_retry_uses_only_target(self):
        runtime = SimpleNamespace(run=AsyncMock(return_value=Status(state="complete",registered=1)),
            repository_results=AsyncMock(return_value=(({"repository":"Owner/One","status":"registered",
                "reason":"verified_uninstalled"},),True)))
        reason, details = await config_flow.run_ui_action(runtime,"retry_selected","fixture",target=(1,"Owner/One"))
        self.assertEqual(reason,"selected_result")
        runtime.run.assert_awaited_once_with(write=True,user_id="fixture",target=(1,"Owner/One"))
        self.assertIn("Owner/One",details["repository"])

    async def test_ui_combined_action_uses_same_runtime(self):
        runtime = SimpleNamespace(authorize=AsyncMock(), revoke=AsyncMock(), run=AsyncMock(return_value=Status(state="complete", registered=2)))
        reason, details = await config_flow.run_ui_action(runtime, "authorize_and_sync", "fixture")
        self.assertEqual((reason, details["registered"]), ("sync_result", "2"))
        runtime.authorize.assert_awaited_once_with("fixture")
        runtime.run.assert_awaited_once_with(write=True,user_id="fixture")
        await config_flow.run_ui_action(runtime, "revoke", "fixture")
        runtime.revoke.assert_awaited_once_with("fixture")


class FlowManagerNavigationSmoke(unittest.IsolatedAsyncioTestCase):
    """Exercise the real upstream flow manager, not just individual methods."""

    async def test_review_navigation_and_every_result_menu(self):
        from homeassistant.data_entry_flow import FlowManager, FlowResultType
        from unittest.mock import patch, PropertyMock
        flow = config_flow.OptionsFlow()
        row = {"repository":"Owner/One","repository_id":1,"status":"review",
               "reason":"missing_hacs_manifest"}
        runtime = SimpleNamespace(
            repository_results=AsyncMock(return_value=((row,), True)),
            repository_target=AsyncMock(return_value=(1, "Owner/One")))
        entry = SimpleNamespace(runtime_data=runtime)
        hass = SimpleNamespace(config_entries=SimpleNamespace(
            async_loaded_entries=lambda _: [entry]))

        class Manager(FlowManager):
            async def async_create_flow(self, handler_key, *, context=None, data=None):
                return flow
            async def async_finish_flow(self, current, result):
                return result

        manager = Manager(hass)
        with patch.object(config_flow, "options_admin", AsyncMock(return_value="fixture")), patch.object(
                config_flow.OptionsFlow, "config_entry", new_callable=PropertyMock, return_value=entry):
            initial = await manager.async_init("marketplace_sync")
            flow_id = initial["flow_id"]
            async def choose(step):
                result = await manager.async_configure(flow_id, {"next_step_id":step})
                self.assertEqual(result["type"], FlowResultType.MENU)
                self.assertTrue(callable(getattr(flow,"async_step_"+result["step_id"],None)))
                return result

            self.assertEqual((await choose("repository_results"))["step_id"], "repository_results")
            detail = await choose("repository_0")
            self.assertEqual(detail["step_id"], "repository_detail")
            self.assertIn("retry_selected", detail["menu_options"])
            self.assertEqual((await manager.async_configure(flow_id))["step_id"],"repository_detail")
            self.assertEqual((await choose("review_list"))["step_id"],"repository_results")
            await choose("repository_0")
            self.assertEqual((await choose("retry_selected"))["step_id"],"retry_selected")
            await choose("back")
            await choose("repository_results")
            runtime.repository_target.return_value = (2,"Owner/One")
            self.assertEqual((await choose("repository_0"))["step_id"],"result_action_failed")
            self.assertEqual((await manager.async_configure(flow_id))["step_id"],"result_action_failed")
            await choose("back")
            runtime.repository_results.return_value = ((),True)
            self.assertEqual((await choose("repository_results"))["step_id"],"result_no_results")
            await choose("back")
            self.assertEqual((await choose("sync"))["step_id"],"sync")
            await choose("back")
            # Verify all informational result steps via upstream validation.
            for reason in ("not_ready","busy","authorized","revoked","sync_result",
                           "action_failed","no_results","rate_limited","selected_result"):
                flow._result_menu(reason, {"reason":"fixture"})
                result = await manager._async_handle_step(flow, "result_"+reason, None)
                self.assertEqual(result["step_id"],"result_"+reason)
                self.assertEqual(result["type"],FlowResultType.MENU)
                await choose("back")
            self.assertEqual(manager.async_get(flow_id)["step_id"],"init")
            manager.async_abort(flow_id)

    def test_all_translated_option_screens_have_handlers(self):
        root = Path(__file__).resolve().parents[1] / "custom_components" / "marketplace_sync"
        options = json.loads((root / "strings.json").read_text())["options"]["step"]
        for step, config in options.items():
            self.assertTrue(callable(getattr(config_flow.OptionsFlow,"async_step_"+step,None)),step)
            for choice in config.get("menu_options",{}):
                self.assertTrue(callable(getattr(config_flow.OptionsFlow,"async_step_"+choice,None)),choice)


class ContractSmoke(unittest.TestCase):
    def test_api_imports_and_signatures(self):
        self.assertGreaterEqual(tuple(map(int, __version__.split(".")[:2])), (2026, 8))
        self.assertIn("atomic_writes", inspect.signature(Store).parameters)
        self.assertIn("supports_response", inspect.signature(async_register_admin_service).parameters)
        self.assertIn("options", inspect.signature(config_entries.ConfigFlow.async_create_entry).parameters)
        self.assertTrue(hasattr(CoreState, "running"))
        self.assertTrue(hasattr(SupportsResponse, "ONLY"))
        self.assertTrue(callable(ha_backend.admin))
        self.assertTrue(callable(diagnostics.async_get_config_entry_diagnostics))

    def test_native_marketplace_source_contract(self):
        if tuple(map(int, __version__.split(".")[:2])) < (2026, 11):
            self.skipTest("Marketplace is not the selected native store on legacy Core")
        root = Path(homeassistant.__file__).parent / "components" / "marketplace"
        source = ast.parse((root / "base.py").read_text())
        methods = {node.name: node for node in ast.walk(source)
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for name in ("async_detect_categories", "async_register_repository",
                     "warning_accepted", "github_connected"):
            self.assertIn(name, methods)
        register = methods["async_register_repository"]
        self.assertIn("repository_full_name", [arg.arg for arg in register.args.args])
        self.assertIn("category", [arg.arg for arg in register.args.args])
        self.assertIn("check", [arg.arg for arg in register.args.kwonlyargs])
        self.assertIsInstance(register, ast.AsyncFunctionDef)
        self.assertTrue((root / "utils" / "data.py").is_file())
        self.assertTrue((root / "data_client.py").is_file())
        from homeassistant.components.marketplace.utils.validate import VALID_DOMAIN
        from custom_components.marketplace_sync.backends import NATIVE_DOMAIN
        for value in ("legacy-domain", "normal_domain", "../escape", "a/b", "a.b"):
            self.assertEqual(bool(NATIVE_DOMAIN.fullmatch(value)), bool(VALID_DOMAIN.fullmatch(value)))

    def test_form_accepts_account_and_retains_token(self):
        fields = config_flow.schema({})
        values = fields({"sources": "Example", "interval_hours": 6, "include_forks": True})
        normalized = config_flow.normalized(values, {})
        self.assertEqual(normalized["sources"], "Example")
        self.assertEqual(normalized["github_token"], "")
        self.assertTrue(normalized["revision"])
        retained = config_flow.normalized(values, {"github_token": "fixture-token"})
        self.assertEqual(retained["github_token"], "fixture-token")
        cleared = config_flow.normalized({**values, "clear_token": True}, {"github_token": "fixture-token"})
        self.assertEqual(cleared["github_token"], "")

    def test_compact_forms_preserve_settings(self):
        basic = config_flow.schema({"sources":"Owner\norg:Example","interval_hours":6},"basic")
        values = basic({"sources":"Owner, org:Example","interval_hours":12,"include_forks":False})
        previous = {"github_token":"fixture-token","topic":"home-assistant","exclude":"Owner/Old"}
        normalized = config_flow.normalized(values,previous)
        self.assertEqual(normalized["sources"],"Owner\norg:Example")
        self.assertEqual(normalized["interval_hours"],12)
        self.assertIs(type(normalized["interval_hours"]),int)
        self.assertEqual(normalized["github_token"],"fixture-token")
        self.assertEqual(normalized["topic"],"home-assistant")
        self.assertEqual(config_flow.hours_selector().config["mode"],"box")
        updated = config_flow.normalized({"exclude":"Owner/One, Owner/Two","clear_token":False},normalized)
        self.assertEqual(updated["exclude"],"Owner/One\nOwner/Two")
        self.assertEqual(updated["sources"],normalized["sources"])
        self.assertEqual(updated["interval_hours"],12)
        with self.assertRaises(ValueError):
            config_flow.normalized({"interval_hours":1.5},normalized)

    def test_entities_construct_without_live_hass(self):
        entry = SimpleNamespace(entry_id="fixture", runtime_data=SimpleNamespace(
            status=Status(cache_entries=3), armed=False))
        entities = [sensor.SyncSensor(entry, key) for key in sensor.KEYS]
        self.assertEqual(len({e.unique_id for e in entities}), len(entities))
        self.assertEqual(next(e for e in entities if e.key == "cache_entries").native_value, 3)
        self.assertEqual(next(e for e in entities if e.key == "authorization").native_value, "preview_only")
        self.assertEqual(button.ScanButton(entry, "scan").unique_id, "fixture_scan")

    def test_translation_coverage(self):
        root = Path(__file__).resolve().parents[1] / "custom_components" / "marketplace_sync"
        strings = json.loads((root / "strings.json").read_text())
        self.assertEqual(strings, json.loads((root / "translations/en.json").read_text()))
        self.assertEqual(set(strings["entity"]["sensor"]), set(sensor.KEYS))
        for key, options in sensor.ENUM_STATES.items():
            self.assertEqual(set(strings["entity"]["sensor"][key]["state"]), set(options))
        for language in ("hu", "ru", "uk"):
            translated = json.loads((root / "translations" / (language + ".json")).read_text())
            self.assertEqual(set(translated["entity"]["sensor"]), set(sensor.KEYS))


if __name__ == "__main__":
    unittest.main(verbosity=2)
