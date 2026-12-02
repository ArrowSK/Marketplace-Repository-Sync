import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "marketplace_sync"

def leaves(value, path=()):
    if isinstance(value, dict):
        return {k:v for key, child in value.items() for k,v in leaves(child,path+(key,)).items()}
    return {path:value}

class TranslationTests(unittest.TestCase):
    def test_all_languages_complete_and_placeholders_preserved(self):
        source = json.loads((ROOT / "strings.json").read_text())
        self.assertEqual(source, json.loads((ROOT / "translations/en.json").read_text()))
        base = leaves(source)
        for language in ("hu","ru","uk"):
            translated = leaves(json.loads((ROOT / "translations" / (language+".json")).read_text()))
            self.assertEqual(set(base),set(translated),language)
            for key, value in translated.items():
                self.assertIsInstance(value,str)
                self.assertTrue(value.strip())
                self.assertEqual(sorted(re.findall(r"\{\w+\}",value)),sorted(re.findall(r"\{\w+\}",base[key])))
