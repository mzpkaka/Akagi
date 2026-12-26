"""Unit tests for the ensemble's one-row-per-model HUD contract."""
import importlib.util
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).with_name("bot.py")
SPEC = importlib.util.spec_from_file_location("ensemble_bot", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class EnsembleBotTests(unittest.TestCase):
    def test_hud_uses_only_first_backend_item(self):
        row = MODULE.hud_row("Mortal", {
            "type": "dahai",
            "pai": "5p",
            "meta": {"show": {"items": [
                {"label": "Discard 5p", "value": "91.0%", "pais": ["5p"]},
                {"label": "Discard 6p", "value": "5.0%", "pais": ["6p"]},
            ]}},
        })
        self.assertEqual(row["label"], "Mortal")
        self.assertEqual(row["value"], "91.0%")
        self.assertEqual(row["note"], "Discard 5p")
        self.assertEqual(row["pais"], ["5p"])

    def test_player_count_detected_from_start_kyoku(self):
        self.assertEqual(MODULE.player_count([
            {"type": "start_kyoku", "scores": [35000, 35000, 35000]}
        ], 4), 3)

    def test_mode_specific_command_falls_back_to_generic(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"mortal_command": "mortal-bot"}
            self.assertEqual(MODULE.command_for("Mortal", 4), "mortal-bot")
            MODULE.CONFIG = {"mortal_command_3p": "mortal-3p", "mortal_command": "generic"}
            self.assertEqual(MODULE.command_for("Mortal", 3), "mortal-3p")
            self.assertEqual(MODULE.command_for("Mortal", 4), "generic")
        finally:
            MODULE.CONFIG = previous


if __name__ == "__main__":
    unittest.main()
