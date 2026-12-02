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

from homeassistant.const import __version__
from homeassistant.core import CoreState, SupportsResponse
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant import config_entries
from custom_components.marketplace_sync import config_flow, sensor, button, ha_backend, diagnostics
from custom_components.marketplace_sync.runtime import Status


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
