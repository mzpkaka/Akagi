"""Unit tests for the ensemble's one-row-per-model HUD contract."""
import importlib.util
import io
import threading
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).with_name("bot.py")
SPEC = importlib.util.spec_from_file_location("ensemble_bot", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class EnsembleBotTests(unittest.TestCase):
    def test_json_reader_skips_upstream_log_lines(self):
        stream = io.StringIO(
            "14:40:27.804 [main] INFO  epsilon - Round start\n"
            '{"type":"dahai","pai":"5m"}\n'
        )
        self.assertEqual(
            MODULE._read_json_reply_with_timeout(stream, timeout=1),
            {"type": "dahai", "pai": "5m"},
        )

    def test_non_epsilon_unavailable_note_is_not_overwritten_by_epsilon_setting(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"epsilon_local_selfplay": True}
            self.assertEqual(
                MODULE.hud_row("Mortal", None)["note"],
                "Backend not configured or no response",
            )
        finally:
            MODULE.CONFIG = previous

    def test_none_response_is_not_misreported_as_a_pass(self):
        row = MODULE.hud_row("Epsilon-Prism v2", {"type": "none"})
        self.assertEqual(row["value"], "—")
        self.assertEqual(row["note"], "No recommendation for this event")

    def test_hud_uses_only_first_backend_item(self):
        row = MODULE.hud_row("Mortal", {
            "type": "dahai",
            "pai": "5p",
            "meta": {"show": {"items": [
                {"label": "Discard 5p", "value": "91.0%", "pais": ["5p"]},
                {"label": "Discard 6p", "value": "5.0%", "pais": ["6p"]},
            ]}},
        })
        self.assertEqual(row["label"], "\u6253\u51fa 5p")
        self.assertEqual(row["models"], ["Mortal"])
        self.assertEqual(row["value"], "91.0%")
        self.assertEqual(row["note"], "")
        self.assertEqual(row["pais"], ["5p"])

    def test_hud_action_labels_are_translated_to_chinese(self):
        cases = {
            "Discard 5m": "\u6253\u51fa 5m",
            "Dahai 7p": "\u6253\u51fa 7p",
            "Reach": "\u7acb\u76f4",
            "Riichi \u8def discard 3s": "\u7acb\u76f4\uff08\u6253\u51fa 3s\uff09",
            "Chi": "\u5403", "Pon": "\u78b0",
            "Daiminkan": "\u6760", "Ankan": "\u6760", "Kakan": "\u6760",
            "Hora": "\u8363\u548c", "Ron": "\u8363\u548c", "Tsumo": "\u81ea\u6478",
            "Ryukyoku": "\u6d41\u5c40", "Skip": "\u8df3\u8fc7",
            "Pass / no action": "\u8df3\u8fc7",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(MODULE._translate_hud_action(source), expected)

    def test_mikiri_model_name_is_preserved_while_action_note_is_translated(self):
        row = MODULE.hud_row("Mikiri", {
            "type": "pon",
            "meta": {"show": {"items": [{"label": "Miai", "note": "Pon"}]}},
        })
        self.assertEqual(row["label"], "Miai")
        self.assertEqual(row["note"], "\u78b0")
        self.assertEqual(row["type"], "pon")

    def test_unavailable_models_are_not_merged_as_identical_actions(self):
        rows = [
            MODULE.hud_row("Mortal", None),
            MODULE.hud_row("Epsilon-Prism v2", {"type": "none"}),
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual([row["label"] for row in merged], ["Mortal", "Prism"])

    def test_identical_top_one_actions_are_merged(self):
        rows = [
            {"label": "Discard 5m", "models": ["Mortal"], "type": "dahai", "pais": ["5m"], "note": "Discard 5m", "value": "91%"},
            {"label": "Discard 5m", "models": ["Prism"], "type": "dahai", "pais": ["5m"], "note": "Discard 5m", "value": "88%"},
            {"label": "Discard 6m", "models": ["Miai"], "type": "dahai", "pais": ["6m"], "note": "Discard 6m", "value": "7%"},
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["label"], "Discard 5m")
        self.assertEqual(merged[0]["models"], ["Mortal", "Prism"])
        self.assertEqual(merged[0]["pais"], ["5m"])
        self.assertEqual(merged[1]["label"], "Discard 6m")
        self.assertEqual(merged[1]["models"], ["Miai"])

    def test_miai_has_priority_when_model_agreement_ties(self):
        rows = [
            {"label": "Action A", "models": ["Mortal", "Prism"], "type": "dahai", "pais": ["1m"]},
            {"label": "Action B", "models": ["Mortal", "Miai"], "type": "dahai", "pais": ["2m"]},
            {"label": "Action C", "models": ["Mortal", "Prism", "PxR"], "type": "dahai", "pais": ["3m"]},
            {"label": "Action D", "models": ["Prism"], "type": "dahai", "pais": ["4m"]},
            {"label": "Action E", "models": ["PxR"], "type": "dahai", "pais": ["5m"]},
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual(
            [row["label"] for row in merged],
            ["Action C", "Action B", "Action A", "Action D", "Action E"],
        )

    def test_same_tile_but_different_action_type_is_not_merged(self):
        rows = [
            {"label": "Mortal", "type": "dahai", "pais": ["5m"], "note": "Discard 5m"},
            {"label": "Mikiri", "type": "reach_dahai", "pais": ["5m"], "note": "Riichi 5m"},
        ]
        self.assertEqual(len(MODULE.merge_hud_rows(rows)), 2)

    def test_epsilon_command_can_be_configured_for_local_analysis(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"epsilon_local_selfplay": True, "epsilon_command": "epsilon-local-bridge"}
            self.assertEqual(MODULE.command_for("Epsilon-Prism v2", 4), "epsilon-local-bridge")
        finally:
            MODULE.CONFIG = previous

    def test_epsilon_is_disabled_without_local_selfplay_opt_in(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"epsilon_command": "epsilon-local-bridge"}
            self.assertEqual(MODULE.command_for("Epsilon-Prism v2", 4), "")
        finally:
            MODULE.CONFIG = previous

    def test_epsilon_bridge_is_auto_discovered_after_install(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        previous_config = MODULE.CONFIG
        previous_dir = MODULE.BOT_DIR
        try:
            with TemporaryDirectory() as temp:
                MODULE.CONFIG = {"epsilon_local_selfplay": True}
                MODULE.BOT_DIR = Path(temp)
                runtime = Path(temp) / "models" / "epsilon" / "runtime"
                runtime.mkdir(parents=True)
                (runtime / "epsilon-akagi-bridge-4p.jar").touch()
                (runtime / "epsilon-prism-4p-all.jar").touch()
                with patch.object(MODULE.shutil, "which", return_value="java"):
                    argv = MODULE.shlex.split(MODULE.command_for("Epsilon-Prism v2", 4))
                self.assertEqual(argv[0], "java")
                self.assertEqual(argv[1], "-cp")
                self.assertIn("epsilon-akagi-bridge-4p.jar", argv[2])
                self.assertEqual(argv[3], "com.epsilon.reviewer.AkagiMjaiBridge4p")
        finally:
            MODULE.CONFIG = previous_config
            MODULE.BOT_DIR = previous_dir

    def test_analysis_reply_never_returns_a_model_action(self):
        reply = MODULE.analysis_reply({
            "Mortal": {"type": "dahai", "pai": "5m"},
            "Epsilon-Prism v2": {"type": "dahai", "pai": "5m"},
            "Mikiri": {"type": "pon", "pai": "5m"},
            "PxR": {"type": "dahai", "pai": "5m"},
        })
        self.assertEqual(reply["type"], "none")
        rows = reply["meta"]["show"]["items"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["label"], "\u6253\u51fa 5m")
        self.assertEqual(rows[0]["models"], ["Mortal", "Prism", "PxR"])
        self.assertEqual(rows[1]["label"], "\u78b0")
        self.assertEqual(rows[1]["models"], ["Miai"])
        self.assertNotIn("2/3", reply["meta"]["show"]["title"])
        self.assertNotIn("consensus", reply["meta"]["show"]["title"].lower())


    def test_pxr_is_not_called_or_shown_in_sanma_even_if_configured(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"pxr_command": "pxr-bridge"}
            self.assertEqual(MODULE.command_for("PxR", 3), "")
            reply = MODULE.analysis_reply({}, players=3)
            labels = [row["label"] for row in reply["meta"]["show"]["items"]]
            self.assertNotIn("PxR", labels)
        finally:
            MODULE.CONFIG = previous

    def test_pxr_custom_command_is_used_for_four_player_games(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"pxr_command": "pxr-bridge"}
            self.assertEqual(MODULE.command_for("PxR", 4), "pxr-bridge")
        finally:
            MODULE.CONFIG = previous

    def test_backend_reader_times_out_without_blocking_worker_pool(self):
        release = threading.Event()

        class SlowStream:
            def readline(self):
                release.wait(timeout=1)
                return '{"type":"none"}\n'

        try:
            with self.assertRaises(TimeoutError):
                MODULE._readline_with_timeout(SlowStream(), timeout=0.01)
        finally:
            release.set()

    def test_backend_reader_returns_complete_line(self):
        from io import StringIO
        line = '{"type":"none"}\n'
        self.assertEqual(MODULE._readline_with_timeout(StringIO(line)), line)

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


    def test_mortal_default_command_discovers_installed_mode_specific_backend(self):
        from tempfile import TemporaryDirectory

        previous_config = MODULE.CONFIG
        previous_dir = MODULE.BOT_DIR
        previous_backends = MODULE.BACKEND_DIR
        try:
            with TemporaryDirectory() as temp:
                root = Path(temp)
                MODULE.CONFIG = {}
                MODULE.BOT_DIR = root
                MODULE.BACKEND_DIR = root / "backends"
                for mode in ("3p", "4p"):
                    folder = MODULE.BACKEND_DIR / f"mortal-{mode}"
                    python_dir = folder / ".venv" / ("Scripts" if MODULE.os.name == "nt" else "bin")
                    python_dir.mkdir(parents=True)
                    executable = python_dir / ("python.exe" if MODULE.os.name == "nt" else "python")
                    executable.touch()
                    (folder / "bot.py").touch()
                    command = MODULE.command_for("Mortal", 3 if mode == "3p" else 4)
                    self.assertIn(str(executable), command)
                    self.assertIn(str(folder / "bot.py"), command)
        finally:
            MODULE.CONFIG = previous_config
            MODULE.BOT_DIR = previous_dir
            MODULE.BACKEND_DIR = previous_backends


    def test_mortal_backend_receives_persistent_mjai_jsonl_and_returns_top_one(self):
        import json
        import shlex
        import sys
        from tempfile import TemporaryDirectory

        previous_config = MODULE.CONFIG
        try:
            with TemporaryDirectory() as temp:
                root = Path(temp)
                received = root / "received.jsonl"
                backend = root / "fake_mortal.py"
                backend.write_text(
                    f"""import json, sys
received = {str(received)!r}
for line in sys.stdin:
    events = json.loads(line)
    with open(received, 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(events) + "\\n")
    print(json.dumps({{
        'type': 'dahai',
        'pai': '5m',
        'meta': {{'show': {{'items': [{{
            'label': 'Discard 5m',
            'value': '91.0%',
            'type': 'dahai',
            'pais': ['5m'],
        }}]}}}},
    }}), flush=True)
""",
                    encoding="utf-8",
                )
                MODULE.CONFIG = {"mortal_command": (
                    MODULE.subprocess.list2cmdline([sys.executable, str(backend)])
                    if MODULE.os.name == "nt"
                    else shlex.join([sys.executable, str(backend)])
                )}
                first_events = [{"type": "start_game", "id": 0, "num_players": 4}]
                second_events = [{"type": "tsumo", "actor": 0, "pai": "6m"}]
                try:
                    first = MODULE.ask_backend("Mortal", first_events, 4)
                    second = MODULE.ask_backend("Mortal", second_events, 4)
                    self.assertEqual(first["meta"]["show"]["items"][0]["value"], "91.0%")
                    self.assertEqual(second["type"], "dahai")
                    lines = received.read_text(encoding="utf-8").splitlines()
                    self.assertEqual([json.loads(line) for line in lines], [first_events, second_events])
                finally:
                    with MODULE.LOCKS["Mortal"]:
                        MODULE.stop_backend("Mortal")
        finally:
            MODULE.CONFIG = previous_config


if __name__ == "__main__":
    unittest.main()
