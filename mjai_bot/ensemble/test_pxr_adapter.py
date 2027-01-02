"""Unit tests for the PxR HUD-only MJAI adapter."""
import importlib.util
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).with_name("pxr_adapter.py")
SPEC = importlib.util.spec_from_file_location("pxr_adapter", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class PxrAdapterTests(unittest.TestCase):
    def test_discard_becomes_hud_metadata_only(self):
        reply = MODULE.format_suggestion({"type": "dahai", "pai": "5m", "actor": 0})
        self.assertEqual(reply["type"], "none")
        item = reply["meta"]["show"]["items"][0]
        self.assertEqual(item["label"], "Discard 5m")
        self.assertEqual(item["type"], "dahai")
        self.assertEqual(item["pais"], ["5m"])
        self.assertNotIn("pai", reply)

    def test_riichi_discard_is_distinguished(self):
        item = MODULE.format_suggestion({"type": "reach_dahai", "pai": "4p"})["meta"]["show"]["items"][0]
        self.assertEqual(item["label"], "Riichi discard 4p")

    def test_call_includes_consumed_tiles_for_matching(self):
        item = MODULE.format_suggestion({
            "type": "pon", "pai": "5m", "consumed": ["5m", "5m"], "target": 2
        })["meta"]["show"]["items"][0]
        self.assertEqual(item["type"], "pon")
        self.assertEqual(item["pais"], ["5m", "5m", "5m"])
        self.assertEqual(item["target"], 2)

    def test_pass_is_displayed_as_skip(self):
        item = MODULE.format_suggestion({"type": "none"})["meta"]["show"]["items"][0]
        self.assertEqual(item["label"], "Skip")
        self.assertEqual(item["note"], "Pass")

    def test_riichi_action_preserves_declaration_tile(self):
        class Action:
            action_type = 5
            tile = 132

            def to_mjai(self):
                return '{"actor":1,"type":"reach"}'

        class Player:
            def _act(self, turns):
                return [Action()]

        class Obs:
            player_id = 1
            drawn_tile = None

        result = MODULE.act_with_events(Player(), Obs(), [])
        self.assertEqual(result["type"], "reach_dahai")
        self.assertEqual(result["pai"], "7z")

    def test_riichi_without_action_tile_recovers_discard_from_policy_index(self):
        class RiichiAction:
            action_type = 5
            tile = None

            def to_mjai(self):
                return '{"actor":1,"type":"reach"}'

        class DiscardAction:
            action_type = 0
            tile = 17

        class Player:
            def _choose(self, n):
                return [41]

            def _act(self, turns):
                self.turns = turns
                self._choose(None)
                return [RiichiAction()]

        class Obs:
            player_id = 1
            drawn_tile = None

            def legal_actions(self):
                return [DiscardAction()]

        player = Player()
        result = MODULE.act_with_events(player, Obs(), [])
        self.assertEqual(result["type"], "reach_dahai")
        self.assertEqual(result["pai"], "5m")
        self.assertTrue(callable(player._choose))

    def test_act_with_events_preserves_mjai_json_lines(self):
        class Action:
            action_type = 0
            tile = None

            def to_mjai(self):
                return '{"type":"none"}'

        class Player:
            def _act(self, turns):
                self.turns = turns
                return [Action()]

        class Obs:
            player_id = 1
            drawn_tile = None

        player = Player()
        events = ['{"type":"tsumo","actor":1,"pai":"8p"}']
        MODULE.act_with_events(player, Obs(), events)

        passed_events = player.turns[0][3]
        self.assertEqual(
            passed_events,
            ['{"type":"tsumo","actor":1,"pai":"8p"}'],
        )
        self.assertIsInstance(passed_events[0], str)

    def test_act_with_events_unwraps_double_encoded_json_line(self):
        class Action:
            action_type = 0
            tile = None

            def to_mjai(self):
                return '{"type":"none"}'

        class Player:
            def _act(self, turns):
                self.turns = turns
                return [Action()]

        class Obs:
            player_id = 1
            drawn_tile = None

        player = Player()
        events = ['"{\\"type\\":\\"tsumo\\",\\"actor\\":1,\\"pai\\":\\"8p\\"}"']
        MODULE.act_with_events(player, Obs(), events)
        self.assertEqual(
            player.turns[0][3],
            ['{"type":"tsumo","actor":1,"pai":"8p"}'],
        )

    def test_act_with_events_encodes_dict_events_once(self):
        class Action:
            action_type = 0
            tile = None

            def to_mjai(self):
                return '{"type":"none"}'

        class Player:
            def _act(self, turns):
                self.turns = turns
                return [Action()]

        class Obs:
            player_id = 1
            drawn_tile = None

        player = Player()
        MODULE.act_with_events(player, Obs(), [{"type": "tsumo", "actor": 1, "pai": "8p"}])
        self.assertEqual(
            player.turns[0][3],
            ['{"type":"tsumo","actor":1,"pai":"8p"}'],
        )


    def test_ankan_hud_does_not_duplicate_the_kan_tile(self):
        item = MODULE.format_suggestion({
            "type": "ankan", "pai": "3s",
            "consumed": ["3s", "3s", "3s", "3s"],
        })["meta"]["show"]["items"][0]
        self.assertEqual(item["pais"], ["3s", "3s", "3s", "3s"])

    def test_decision_events_keeps_ankan_and_rinshan_tsumo_in_same_delta(self):
        class Obs:
            def new_events(self):
                return [
                    '{"type":"ankan","actor":0,"consumed":["3s","3s","3s","3s"]}',
                    '{"type":"tsumo","actor":0,"pai":"6p"}',
                ]

        events = MODULE.decision_events(Obs())
        self.assertEqual(len(events), 2)
        self.assertIn('"type":"ankan"', events[0])
        self.assertIn('"type":"tsumo"', events[1])



if __name__ == "__main__":
    unittest.main()
