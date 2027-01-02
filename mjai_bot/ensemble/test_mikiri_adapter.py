"""Unit tests for the Mikiri analysis-to-MJAI HUD bridge."""
import importlib.util
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).with_name("mikiri_adapter.py")
SPEC = importlib.util.spec_from_file_location("mikiri_adapter", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class MikiriAdapterTests(unittest.TestCase):
    def test_profile_model_selection_for_4p_and_3p(self):
        cases = [
            (4, "A", "model-3p", "model-4p", "model-4p-h", "model-4p", "A"),
            (4, "B", "model-3p", "model-4p", "model-4p-h", "model-4p", "B"),
            (4, "C", "model-3p", "model-4p", "model-4p-h", "model-4p", "C"),
            (4, "H", "model-3p", "model-4p", "model-4p-h", "model-4p-h", "H"),
            (3, "A", "model-3p", "model-4p", "model-4p-h", "model-3p", "A"),
            (3, "B", "model-3p", "model-4p", "model-4p-h", "model-3p", "B"),
            (3, "C", "model-3p", "model-4p", "model-4p-h", "model-3p", "C"),
            (3, "H", "model-3p", "model-4p", "model-4p-h", "model-3p", "B"),
        ]
        for players, profile, model3, model4, model4_h, expected_model, expected_bot in cases:
            with self.subTest(players=players, profile=profile):
                model, selected_bot = MODULE.select_model(
                    players, profile, model3, model4, model4_h
                )
                self.assertEqual(model, expected_model)
                self.assertEqual(selected_bot, expected_bot)

    def test_json_sanitizer_replaces_isolated_surrogates_recursively(self):
        value = {
            "names": ["Player\udc00", "正常な名前", "😀"],
            "nested": [{"\udc01": "value\udfff"}],
        }
        sanitized = MODULE.sanitize_json_value(value)

        self.assertEqual(sanitized["names"], ["Player\ufffd", "正常な名前", "😀"])
        self.assertEqual(sanitized["nested"], [{"\ufffd": "value\ufffd"}])

    def test_sanitized_event_can_be_encoded_as_json(self):
        import json
        event = MODULE.sanitize_json_value({"names": ["Player\udc00", "😀"]})
        encoded = json.dumps(event, separators=(",", ":"))
        self.assertEqual(json.loads(encoded), {"names": ["Player\ufffd", "😀"]})

    def test_cli_reader_skips_non_protocol_stdout_lines(self):
        import io
        reply = MODULE.read_cli_reply(io.StringIO(
            "Mikiri runtime initialized\n"
            '{"type":"none"}\n'
        ))
        self.assertEqual(reply, {"type": "none"})

    def test_cli_reader_ignores_json_diagnostics_without_mjai_type(self):
        import io
        reply = MODULE.read_cli_reply(io.StringIO(
            '{"message":"starting model"}\n'
            '{"type":"none"}\n'
        ))
        self.assertEqual(reply, {"type": "none"})

    def test_cli_reader_accepts_mikiri_analysis_session_result(self):
        import io
        import json
        result = {
            "acted": True,
            "reply": {"type": "dahai", "pai": "5p"},
            "top_k": [{"prob": 0.73, "mjai": {"type": "dahai", "pai": "5p"}}],
        }
        reply = MODULE.read_cli_reply(io.StringIO(
            '{"message":"starting model"}\n' + json.dumps(result) + "\n"
        ))
        self.assertEqual(reply, result)

    def test_top_three_candidates_are_exposed_with_probabilities(self):
        response = MODULE.to_backend_reply({
            "acted": True,
            "reply": {"type": "dahai", "actor": 0, "pai": "5p"},
            "top_k": [
                {"prob": 0.73, "label": "Discard 5p", "mjai": {"type": "dahai", "pai": "5p"}},
                {"prob": 0.19, "label": "Discard 6p", "mjai": {"type": "dahai", "pai": "6p"}},
            ],
        })
        self.assertEqual(response["type"], "dahai")
        show = response["meta"]["show"]
        items = show["items"]
        self.assertEqual(show["title"], "Miai Top 3")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["label"], "Miai")
        self.assertEqual(items[0]["value"], "73.0%")
        self.assertEqual(items[0]["note"], "Discard 5p")
        self.assertEqual(items[0]["pais"], ["5p"])
        self.assertEqual(items[1]["label"], "Miai")
        self.assertEqual(items[1]["value"], "19.0%")
        self.assertEqual(items[1]["note"], "Discard 6p")
        self.assertEqual(items[1]["pais"], ["6p"])
        self.assertEqual(response["meta"]["top2"]["pais"], ["6p"])
        self.assertEqual(response["meta"]["top2"]["note"], "Discard 6p")
    def test_pon_candidate_preserves_consumed_tiles_and_target(self):
        response = MODULE.to_backend_reply({
            "acted": True,
            "reply": {"type": "pon", "pai": "5m", "target": 2},
            "top_k": [{
                "prob": 0.82,
                "label": "Pon 5m",
                "mjai": {
                    "type": "pon",
                    "pai": "5m",
                    "consumed": ["5m", "0m"],
                    "target": 2,
                },
            }],
        })
        item = response["meta"]["show"]["items"][0]
        self.assertEqual(item["type"], "pon")
        self.assertEqual(item["pais"], ["5m", "5m", "0m"])
        self.assertEqual(item["target"], 2)

    def test_pass_candidate_is_exposed_as_skip_without_changing_mjai_action(self):
        response = MODULE.to_backend_reply({
            "acted": True,
            "reply": {"type": "none"},
            "top_k": [{
                "prob": 0.81,
                "label": "pass",
                "mjai": {"type": "none"},
            }],
        })

        self.assertEqual(response["type"], "none")
        items = response["meta"]["show"]["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["label"], "Skip")
        self.assertEqual(items[0]["value"], "81.0%")
        self.assertEqual(items[0]["note"], "")
        self.assertEqual(items[0]["type"], "none")
        self.assertTrue(MODULE.has_hud_recommendation(response))

    def test_none_without_hud_items_is_not_a_recommendation(self):
        self.assertFalse(MODULE.has_hud_recommendation({"type": "none"}))
    def test_non_decision_returns_none(self):
        self.assertEqual(MODULE.to_backend_reply({"acted": False, "reply": None}), {"type": "none"})

    def test_decision_without_candidates_keeps_valid_reply(self):
        reply = {"type": "pon", "actor": 0, "pai": "E"}
        self.assertEqual(MODULE.to_backend_reply({"acted": True, "reply": reply, "top_k": []}), reply)


if __name__ == "__main__":
    unittest.main()
