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
        self.assertEqual(row["label"], "\u6253\u51fa 5\u7b52")
        self.assertEqual(row["models"], ["Mortal"])
        self.assertEqual(row["value"], "91.0%")
        self.assertEqual(row["note"], "")
        self.assertEqual(row["pais"], ["5p"])

    def test_hud_action_labels_are_translated_to_chinese(self):
        cases = {
            "Discard 5m": "\u6253\u51fa 5\u4e07",
            "Dahai 7p": "\u6253\u51fa 7\u7b52",
            "Reach": "\u7acb\u76f4",
            "Riichi discard 3s": "\u7acb\u76f4\uff08\u6253\u51fa 3\u7d22\uff09",
            "Chi": "\u5403", "Pon": "\u78b0",
            "Pon E": "\u78b0 \u4e1c",
            "Chi 3m-4m-5m": "\u5403 3\u4e07-4\u4e07-5\u4e07",
            "Dahai 0p": "\u6253\u51fa \u7ea25\u7b52",
            "Daiminkan": "\u6760", "Ankan": "\u6760", "Kakan": "\u6760",
            "Hora": "\u8363\u548c", "Ron": "\u8363\u548c", "Tsumo": "\u81ea\u6478",
            "Ryukyoku": "\u6d41\u5c40", "Skip": "\u8df3\u8fc7",
            "Pass / no action": "\u8df3\u8fc7",
            "E S W N P F C": "\u4e1c \u5357 \u897f \u5317 \u767d \u53d1 \u4e2d",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(MODULE._translate_hud_action(source), expected)

    def test_miai_hora_target_equal_to_actor_is_normalized_to_tsumo(self):
        row = MODULE.hud_row("Mikiri", {
            "type": "none",
            "meta": {"show": {"items": [{
                "label": "Miai", "note": "tsumo 6s",
                "type": "hora", "pais": ["6s"], "target": 1,
            }]}},
        }, actor_id=1)
        self.assertEqual(row["type"], "tsumo")
        self.assertNotIn("target", row)
        self.assertEqual(row["pais"], ["6s"])

    def test_miai_hora_target_different_from_actor_remains_ron(self):
        row = MODULE.hud_row("Mikiri", {
            "type": "none",
            "meta": {"show": {"items": [{
                "label": "Miai", "note": "ron 6s",
                "type": "hora", "pais": ["6s"], "target": 1,
            }]}},
        }, actor_id=0)
        self.assertEqual(row["type"], "hora")
        self.assertEqual(row["target"], 1)

    def test_mikiri_model_name_is_preserved_while_action_note_is_translated(self):
        row = MODULE.hud_row("Mikiri", {
            "type": "pon",
            "meta": {"show": {"items": [{"label": "Miai", "note": "Pon"}]}},
        })
        self.assertEqual(row["label"], "\u78b0")
        self.assertEqual(row["note"], "")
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

    def test_pon_recommendations_from_all_four_models_merge_for_hud(self):
        rows = [
            {"label": "Pon", "models": ["Mortal"], "type": "pon", "pais": ["5m", "5m", "5m"], "target": 1},
            {"label": "Pon", "models": ["Prism"], "type": "pon", "tiles": "55m|5m", "target": 2},
            {"label": "Pon", "models": ["Miai"], "type": "pon", "pais": ["5m"], "target": 3},
            {"label": "Pon", "models": ["PxR"], "type": "pon", "pais": ["5m", "0m", "5m"], "target": 0},
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["models"], ["Mortal", "Prism", "Miai", "PxR"])
        self.assertEqual(merged[0]["type"], "pon")

    def test_pon_hud_merge_does_not_change_exact_action_key(self):
        first = {"type": "pon", "pais": ["5m", "5m", "5m"], "target": 1}
        second = {"type": "pon", "pais": ["5m", "0m", "5m"], "target": 2}
        self.assertNotEqual(MODULE._suggestion_key(first), MODULE._suggestion_key(second))
        self.assertEqual(MODULE._hud_merge_key(first), MODULE._hud_merge_key(second))

    def test_hora_recommendations_from_mortal_miai_and_pxr_merge_for_hud(self):
        rows = [
            {"label": "Ron", "models": ["Mortal"], "type": "hora", "pais": ["5m"], "target": 1},
            {"label": "Miai", "models": ["Miai"], "type": "hora", "pais": ["1p", "2p"], "target": 2},
            {"label": "Hora", "models": ["PxR"], "type": "hora", "pais": ["9s"], "target": 3},
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["models"], ["Mortal", "Miai", "PxR"])
        self.assertEqual(merged[0]["type"], "hora")
    def test_ron_and_hora_merge_but_tsumo_stays_separate(self):
        rows = [
            {"models": ["Mortal"], "type": "ron", "pais": ["4s"]},
            {"models": ["Prism"], "type": "ron", "pais": ["4s"], "target": 3},
            {"models": ["Miai"], "type": "hora", "pais": ["4s"], "target": 3},
            {"models": ["PxR"], "type": "hora", "pais": [], "target": None},
            {"models": ["Other"], "type": "tsumo"},
        ]
        merged = MODULE.merge_hud_rows(rows)
        ron_group = next(row for row in merged if set(row["models"]) >= {"Mortal"})
        tsumo_group = next(row for row in merged if row["type"] == "tsumo")
        self.assertEqual(set(ron_group["models"]), {"Mortal", "Prism", "Miai", "PxR"})
        self.assertEqual(tsumo_group["models"], ["Other"])
        self.assertNotEqual(
            MODULE._suggestion_key({"type": "ron", "pais": ["4s"]}),
            MODULE._suggestion_key({"type": "tsumo"}),
        )

    def test_ron_alias_matches_actual_hora_without_target(self):
        actual = MODULE._actual_action(
            {"type": "hora", "actor": 0, "target": 3},
            actor_id=0, reach_pending=False,
        )
        self.assertTrue(MODULE._matches_actual_action(
            {"type": "ron", "pais": ["4s"]}, actual
        ))
        self.assertTrue(MODULE._matches_actual_action(
            {"type": "hora", "pais": ["4s"], "target": 1}, actual
        ))
        self.assertFalse(MODULE._matches_actual_action(
            {"type": "tsumo"}, actual
        ))

    def test_reach_dahai_suggestion_key_normalizes_west_alias(self):
        west = {"type": "reach_dahai", "pais": ["W"]}
        west_3z = {"type": "reach_dahai", "pais": ["3z"]}
        south = {"type": "reach_dahai", "pais": ["S"]}
        self.assertEqual(MODULE._suggestion_key(west), MODULE._suggestion_key(west_3z))
        self.assertNotEqual(MODULE._suggestion_key(west), MODULE._suggestion_key(south))

    def test_honor_tile_aliases_merge_for_reach_dahai(self):
        rows = [
            {"label": "Riichi discard P", "models": ["Mortal"], "type": "reach_dahai", "pais": ["P"]},
            {"label": "Riichi discard 5z", "models": ["PxR"], "type": "reach_dahai", "pais": ["5z"]},
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["models"], ["Mortal", "PxR"])
        self.assertEqual(merged[0]["type"], "reach_dahai")

    def test_kakan_rows_with_different_pais_counts_merge(self):
        rows = [
            {"label": "Kakan", "models": ["Mortal"], "type": "kakan", "pais": ["P"]},
            {"label": "Kakan", "models": ["Miai"], "type": "kakan", "pais": ["P", "P", "P", "P"]},
            {"label": "Kakan", "models": ["PxR"], "type": "kakan", "pais": ["5z", "5z", "5z", "5z"]},
            {"label": "Kakan", "models": ["Prism"], "type": "kakan", "pais": ["P", "P", "P", "P"]},
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["models"], ["Mortal", "Miai", "PxR", "Prism"])

    def test_reach_and_reach_dahai_with_same_discard_are_merged(self):
        mortal = MODULE.hud_row("Mortal", {
            "type": "reach", "pai": "3s",
            "meta": {"show": {"items": [{"label": "Reach", "pais": ["3s"]}]}},
        })
        pxr = MODULE.hud_row("PxR", {
            "type": "reach_dahai", "pai": "3s",
            "meta": {"show": {"items": [{
                "label": "Riichi discard 3s", "type": "reach_dahai", "pais": ["3s"],
            }]}},
        })
        self.assertEqual(mortal["type"], "reach_dahai")
        self.assertEqual(MODULE._suggestion_key(mortal), MODULE._suggestion_key(pxr))
        merged = MODULE.merge_hud_rows([mortal, pxr])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["models"], ["Mortal", "PxR"])

    def test_reach_actions_with_different_discards_are_not_merged(self):
        rows = [
            MODULE.hud_row("Mortal", {
                "type": "reach", "pai": "3s",
                "meta": {"show": {"items": [{"label": "Reach", "pais": ["3s"]}]}},
            }),
            MODULE.hud_row("PxR", {
                "type": "reach_dahai", "pai": "4s",
                "meta": {"show": {"items": [{
                    "label": "Riichi discard 4s", "type": "reach_dahai", "pais": ["4s"],
                }]}},
            }),
        ]
        merged = MODULE.merge_hud_rows(rows)
        self.assertEqual(len(merged), 2)
        self.assertNotEqual(
            MODULE._suggestion_key(merged[0]),
            MODULE._suggestion_key(merged[1]),
        )

    def test_tied_model_agreement_preserves_input_order(self):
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
            ["Action C", "Action A", "Action B", "Action D", "Action E"],
        )

    def test_same_action_tiles_have_same_suggestion_key(self):
        first = {"type": "chi", "tiles": "12m|3m"}
        second = {"type": "chi", "tiles": "12m|3m"}
        self.assertEqual(
            MODULE._suggestion_key(first),
            MODULE._suggestion_key(second),
        )

    def test_different_action_tiles_have_different_suggestion_keys(self):
        first = {"type": "chi", "tiles": "12m|3m"}
        second = {"type": "chi", "tiles": "23m|1m"}
        self.assertNotEqual(
            MODULE._suggestion_key(first),
            MODULE._suggestion_key(second),
        )

    def test_chi_hud_merges_same_consumed_pair_even_with_different_targets(self):
        first = {"type": "chi", "consumed": ["6m", "7m"], "target": 1}
        second = {"type": "chi", "consumed": ["7m", "6m"], "target": 2}
        self.assertEqual(MODULE._hud_merge_key(first), MODULE._hud_merge_key(second))
        self.assertNotEqual(MODULE._suggestion_key(first), MODULE._suggestion_key(second))

    def test_chi_hud_merges_red_five_spellings(self):
        cases = [
            (["5mr", "6m"], ["0m", "6m"]),
            (["5pr", "6p"], ["6p", "0p"]),
            (["5sr", "6s"], ["0s", "6s"]),
        ]
        for mortal_pair, mjai_pair in cases:
            with self.subTest(mortal_pair=mortal_pair, mjai_pair=mjai_pair):
                first = {"type": "chi", "consumed": mortal_pair}
                second = {"type": "chi", "consumed": mjai_pair}
                self.assertEqual(
                    MODULE._hud_merge_key(first),
                    MODULE._hud_merge_key(second),
                )

        plain_five = {"type": "chi", "consumed": ["5m", "6m"]}
        red_five = {"type": "chi", "consumed": ["0m", "6m"]}
        self.assertNotEqual(
            MODULE._hud_merge_key(plain_five),
            MODULE._hud_merge_key(red_five),
        )

    def test_chi_hud_does_not_merge_different_consumed_pairs(self):
        first = {"type": "chi", "consumed": ["6m", "7m"], "target": 1}
        second = {"type": "chi", "consumed": ["5m", "7m"], "target": 1}
        self.assertNotEqual(MODULE._hud_merge_key(first), MODULE._hud_merge_key(second))

    def test_chi_without_consumed_pair_does_not_get_generic_merge_key(self):
        first = {"type": "chi", "pais": ["5m", "6m", "7m"], "target": 1}
        second = {"type": "chi", "pais": ["5m", "7m", "8m"], "target": 1}
        self.assertNotEqual(MODULE._hud_merge_key(first), MODULE._hud_merge_key(second))

    def test_chi_top1_keys_and_hud_merge_unify_mortal_miai_pxr(self):
        mortal = {
            "label": "Chi", "models": ["Mortal"], "type": "chi",
            "pais": ["4m"], "tiles": "35m|4m", "consumed": ["3m", "5m"],
        }
        miai = {
            "label": "Chi", "models": ["Miai"], "type": "chi",
            "pais": ["4m", "3m", "5m"], "consumed": ["3m", "5m"],
            "target": 2,
        }
        pxr = {
            "label": "Chi", "models": ["PxR"], "type": "chi",
            "pais": ["4m", "3m", "5m"],
        }
        keys = [MODULE._suggestion_key(row) for row in (mortal, miai, pxr)]
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(keys[1], keys[2])
        merged = MODULE.merge_hud_rows([mortal, miai, pxr])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["models"], ["Mortal", "Miai", "PxR"])

    def test_chi_actual_action_matches_all_three_model_encodings(self):
        actual = {"type": "chi", "pais": ["3m", "4m", "5m"], "target": 1}
        rows = [
            {"type": "chi", "pais": ["4m"], "tiles": "35m|4m",
             "consumed": ["3m", "5m"], "target": None},
            {"type": "chi", "pais": ["4m", "3m", "5m"],
             "consumed": ["3m", "5m"], "target": 2},
            {"type": "chi", "pais": ["5m", "4m", "3m"]},
        ]
        for row in rows:
            self.assertTrue(MODULE._matches_actual_action(row, actual))

    def test_kan_action_encodings_match_actual_action(self):
        cases = [
            (
                {"type": "daiminkan", "tiles": "555m|5m", "target": 2},
                {"type": "daiminkan", "pais": ["5m"] * 4, "target": 2},
            ),
            (
                {"type": "ankan", "pais": ["P"]},
                {"type": "ankan", "pais": ["5z"] * 4},
            ),
            (
                {"type": "kakan", "pais": ["W"], "target": 1},
                {"type": "kakan", "pais": ["3z"] * 4, "target": 1},
            ),
        ]
        for suggestion, actual in cases:
            with self.subTest(action=suggestion["type"]):
                self.assertEqual(
                    MODULE._hud_merge_key(suggestion),
                    MODULE._hud_merge_key(actual),
                )
                self.assertTrue(
                    MODULE._matches_actual_action(suggestion, actual)
                )

    def test_epsilon_prism_v4_chi_uses_explicit_called_tile(self):
        cases = [
            (["3s", "4s", "5sr"], "5sr", ["3s", "4s"]),
            (["5p", "6p", "7p"], "7p", ["5p", "6p"]),
            (["6s", "7s", "8s"], "7s", ["6s", "8s"]),
        ]
        for pais, called, consumed in cases:
            with self.subTest(pais=pais, called=called):
                prism = MODULE.hud_row("Epsilon-Prism v2", {
                    "type": "chi",
                    "meta": {"show": {"items": [{
                        "type": "chi", "pais": pais, "pai": called, "target": 0,
                    }]}},
                })
                miai = {
                    "type": "chi", "pais": pais,
                    "consumed": consumed, "models": ["Miai"],
                }
                self.assertEqual(prism.get("pai"), called)
                self.assertEqual(
                    MODULE._suggestion_key(prism),
                    MODULE._suggestion_key(miai),
                )

    def test_prism_chi_without_called_tile_does_not_guess_first_pais(self):
        prism = {
            "type": "chi", "pais": ["3s", "4s", "5sr"],
            "models": ["Prism"],
        }
        self.assertIsNone(MODULE._suggestion_key(prism)[2])

    def test_hud_row_preserves_consumed_pair(self):
        row = MODULE.hud_row("Miai", {
            "type": "chi",
            "meta": {"show": {"items": [{
                "label": "Miai", "type": "chi",
                "pais": ["5m", "6m", "7m"], "consumed": ["6m", "7m"],
            }]}},
        })
        self.assertEqual(row["consumed"], ["6m", "7m"])

    def test_top2_unique_support_overrides_history_choice(self):
        state = MODULE.new_consensus_state()
        state["stats"]["Mortal"] = {"match": 9, "total": 10}
        state["stats"]["PxR"] = {"match": 0, "total": 10}
        rows = [
            {"label": "A", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["PxR"], "type": "dahai", "pais": ["6m"]},
        ]
        top2 = [
            {"label": "A2", "models": ["Miai"], "type": "dahai", "pais": ["5m"]},
        ]
        selected, key, decisive = MODULE.choose_consensus(rows, state, top2)
        self.assertIsNone(selected)
        self.assertIsNone(key)
        self.assertFalse(decisive)

    def test_top2_pon_is_ignored_for_decision(self):
        state = MODULE.new_consensus_state()
        state["stats"]["Mortal"] = {"match": 9, "total": 10}
        state["stats"]["PxR"] = {"match": 0, "total": 10}
        rows = [
            {"label": "A", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["PxR"], "type": "dahai", "pais": ["6m"]},
        ]
        top2 = [
            {"label": "A2", "models": ["Miai"], "type": "pon", "pais": ["5m"]},
        ]
        selected, key, decisive = MODULE.choose_consensus(rows, state, top2)

        self.assertIsNone(selected)
        self.assertIsNone(key)
        self.assertFalse(decisive)
    def test_prism_does_not_break_three_model_top1_tie(self):
        rows = [
            {"label": "A", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["Miai"], "type": "dahai", "pais": ["6m"]},
            {"label": "C", "models": ["PxR"], "type": "dahai", "pais": ["7m"]},
        ]
        prism = {"label": "Prism", "models": ["Prism"], "type": "dahai", "pais": ["6m"]}
        selected, key, decisive = MODULE.choose_consensus(
            rows, MODULE.new_consensus_state(), None, prism
        )
        self.assertIsNone(selected)
        self.assertIsNone(key)
        self.assertFalse(decisive)

    def test_prism_unique_top1_does_not_break_three_model_tie(self):
        rows = [
            {"label": "A", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["Miai"], "type": "dahai", "pais": ["6m"]},
            {"label": "C", "models": ["PxR"], "type": "dahai", "pais": ["7m"]},
        ]
        prism = {"label": "D", "models": ["Prism"], "type": "dahai", "pais": ["8m"]}
        selected, key, decisive = MODULE.choose_consensus(
            rows, MODULE.new_consensus_state(), None, prism
        )
        self.assertIsNone(selected)
        self.assertIsNone(key)
        self.assertFalse(decisive)

    def test_prism_cannot_override_a_base_model_majority(self):
        rows = [
            {"label": "A", "models": ["Mortal", "Miai"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["PxR"], "type": "dahai", "pais": ["6m"]},
        ]
        prism = {"label": "B", "models": ["Prism"], "type": "dahai", "pais": ["6m"]}
        selected, key, decisive = MODULE.choose_consensus(
            rows, MODULE.new_consensus_state(), None, prism
        )
        self.assertEqual(key, MODULE._suggestion_key(rows[0]))
        self.assertEqual(selected["pais"], ["5m"])
        self.assertFalse(decisive)

    def test_two_top1_votes_win_without_history_override(self):
        state = MODULE.new_consensus_state()
        state["stats"]["Mortal"] = {"match": 10, "total": 10}
        state["stats"]["Miai"] = {"match": 10, "total": 10}
        state["stats"]["PxR"] = {"match": 0, "total": 10}
        rows = [
            {"label": "A", "models": ["Mortal", "Miai"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["PxR"], "type": "dahai", "pais": ["6m"]},
        ]
        selected, key, decisive = MODULE.choose_consensus(rows, state)
        self.assertEqual(key, MODULE._suggestion_key(rows[0]))
        self.assertEqual(selected["pais"], ["5m"])
        self.assertFalse(decisive)

    def test_top2_is_ignored_when_top1_leads_by_two_votes(self):
        state = MODULE.new_consensus_state()
        rows = [
            {"label": "A", "models": ["Mortal", "Prism", "PxR"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["Miai"], "type": "dahai", "pais": ["6m"]},
        ]
        top2 = [
            {"label": "B2", "models": ["Mortal"], "type": "dahai", "pais": ["6m"]},
            {"label": "B2", "models": ["Miai"], "type": "dahai", "pais": ["6m"]},
        ]
        selected, key, decisive = MODULE.choose_consensus(rows, state, top2)
        self.assertEqual(key, MODULE._suggestion_key(rows[0]))
        self.assertEqual(selected["pais"], ["5m"])
        self.assertFalse(decisive)

    def test_top2_tie_falls_back_to_history_choice(self):
        state = MODULE.new_consensus_state()
        state["stats"]["Mortal"] = {"match": 9, "total": 10}
        state["stats"]["PxR"] = {"match": 0, "total": 10}
        rows = [
            {"label": "A", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["PxR"], "type": "dahai", "pais": ["6m"]},
        ]
        top2 = [
            {"label": "A2", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B2", "models": ["Miai"], "type": "dahai", "pais": ["6m"]},
        ]
        selected, key, decisive = MODULE.choose_consensus(rows, state, top2)

        self.assertIsNone(selected)
        self.assertIsNone(key)
        self.assertFalse(decisive)
    def test_pxr_top2_does_not_support_a_candidate(self):
        state = MODULE.new_consensus_state()
        state["stats"]["Mortal"] = {"match": 9, "total": 10}
        state["stats"]["PxR"] = {"match": 0, "total": 10}
        rows = [
            {"label": "A", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["PxR"], "type": "dahai", "pais": ["6m"]},
        ]
        top2 = [
            {"label": "A2", "models": ["PxR"], "type": "dahai", "pais": ["5m"]},
        ]
        selected, key, decisive = MODULE.choose_consensus(rows, state, top2)

        self.assertIsNone(selected)
        self.assertIsNone(key)
        self.assertFalse(decisive)
    def test_top2_rows_are_not_included_in_consistency_statistics(self):
        state = MODULE.new_consensus_state()
        rows = [
            {"label": "A", "models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"label": "B", "models": ["PxR"], "type": "dahai", "pais": ["6m"]},
        ]
        top2 = [
            {"label": "C", "models": ["Miai"], "type": "dahai", "pais": ["7m"]},
        ]
        selected_key = MODULE._suggestion_key(rows[0])
        MODULE.update_consensus_stats(rows, selected_key, state)
        self.assertEqual(state["stats"]["Mortal"], {"match": 1, "total": 1})
        self.assertEqual(state["stats"]["PxR"], {"match": 0, "total": 1})
        self.assertEqual(state["stats"]["Miai"], {"match": 0, "total": 0})

    def test_same_tile_but_different_action_type_is_not_merged(self):
        rows = [
            {"label": "Mortal", "type": "dahai", "pais": ["5m"], "note": "Discard 5m"},
            {"label": "Mikiri", "type": "reach_dahai", "pais": ["5m"], "note": "Riichi 5m"},
        ]
        self.assertEqual(len(MODULE.merge_hud_rows(rows)), 2)

    def test_epsilon_command_can_be_configured_for_local_analysis(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"enable_prism": True, "epsilon_local_selfplay": True, "epsilon_command": "epsilon-local-bridge"}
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
                MODULE.CONFIG = {"enable_prism": True, "epsilon_local_selfplay": True}
                MODULE.BOT_DIR = Path(temp)
                runtime = Path(temp) / "models" / "epsilon" / "runtime"
                runtime.mkdir(parents=True)
                (runtime / "epsilon-akagi-bridge-4p-v4.jar").touch()
                (runtime / "epsilon-prism-v4.0-all.jar").touch()
                with patch.object(MODULE.shutil, "which", return_value="java"):
                    argv = MODULE.shlex.split(MODULE.command_for("Epsilon-Prism v2", 4))
                self.assertEqual(argv[0], "java")
                self.assertEqual(argv[1], "-cp")
                self.assertIn("epsilon-akagi-bridge-4p-v4.jar", argv[2])
                self.assertIn("epsilon-prism-v4.0-all.jar", argv[2])
                self.assertEqual(argv[3], "com.epsilon.reviewer.AkagiMjaiBridge4pV4")
        finally:
            MODULE.CONFIG = previous_config
            MODULE.BOT_DIR = previous_dir

    def test_analysis_reply_never_returns_a_model_action(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {"enable_prism": True}
            reply = MODULE.analysis_reply({
                "Mortal": {"type": "dahai", "pai": "5m"},
                "Epsilon-Prism v2": {"type": "dahai", "pai": "5m"},
                "Mikiri": {"type": "pon", "pai": "5m"},
                "PxR": {"type": "dahai", "pai": "5m"},
            })
            self.assertEqual(reply["type"], "none")
            rows = reply["meta"]["show"]["items"]
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]["label"], "\u6253\u51fa 5\u4e07")
            self.assertEqual(rows[0]["models"], ["Mortal", "PxR"])
            self.assertEqual(rows[1]["label"], "碰")
            self.assertEqual(rows[1]["models"], ["Miai"])
            self.assertEqual(rows[2]["label"], "Prism")
            self.assertEqual(rows[2]["value"], "Unavailable")
            self.assertNotIn("models", rows[2])
            self.assertNotIn("2/3", reply["meta"]["show"]["title"])
            self.assertNotIn("consensus", reply["meta"]["show"]["title"].lower())
        finally:
            MODULE.CONFIG = previous


    def test_analysis_reply_merges_prism_into_unified_top1(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {
                "enable_mortal": True, "enable_miai": True,
                "enable_pxr": True, "enable_prism": True,
                "epsilon_local_selfplay": True,
            }
            replies = {
                "Mortal": {"type": "dahai", "pai": "5m"},
                "Mikiri": {"type": "dahai", "pai": "6m"},
                "PxR": {"type": "dahai", "pai": "7m"},
            }
            prism = {"type": "dahai", "pai": "6m"}
            reply = MODULE.analysis_reply(replies, prism_reply=prism)
            show = reply["meta"]["show"]
            self.assertEqual(reply["type"], "none")
            rows = {tuple(row.get("pais") or []): row for row in show["items"]}
            self.assertEqual(rows[("6m",)]["models"], ["Prism", "Miai"])
            self.assertNotIn("prism_top1", show)
            self.assertNotIn("algorithm", show)
        finally:
            MODULE.CONFIG = previous
    def test_analysis_reply_merges_prism_with_pxr_in_unified_top1(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {
                "enable_mortal": True, "enable_miai": True,
                "enable_pxr": True, "enable_prism": True,
                "epsilon_local_selfplay": True,
            }
            replies = {
                "Mortal": {"type": "dahai", "pai": "5m"},
                "Mikiri": {"type": "dahai", "pai": "5m"},
                "PxR": {"type": "dahai", "pai": "6m"},
            }
            prism = {"type": "dahai", "pai": "6m"}
            show = MODULE.analysis_reply(replies, prism_reply=prism)["meta"]["show"]
            rows = {tuple(row.get("pais") or []): row for row in show["items"]}
            self.assertEqual(rows[("5m",)]["models"], ["Mortal", "Miai"])
            self.assertEqual(rows[("6m",)]["models"], ["Prism", "PxR"])
            self.assertNotIn("prism_top1", show)
            self.assertNotIn("algorithm", show)
        finally:
            MODULE.CONFIG = previous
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


    def test_actual_action_stats_are_independent_per_model(self):
        state = MODULE.new_consensus_state()
        rows = [
            {"models": ["Mortal"], "type": "dahai", "pais": ["5m"]},
            {"models": ["Prism"], "type": "dahai", "pais": ["6m"]},
            {"models": ["Miai"], "type": "dahai", "pais": ["5m"]},
            {"models": ["PxR"], "type": "dahai", "pais": ["7m"]},
        ]
        actual = {"type": "dahai", "pais": ["5m"], "target": None}
        MODULE.update_actual_action_stats(rows, actual, state)
        stats = state["actual_stats"]
        self.assertEqual(stats["Mortal"], {"match": 1, "total": 1})
        self.assertEqual(stats["Prism"], {"match": 0, "total": 1})
        self.assertEqual(stats["Miai"], {"match": 1, "total": 1})
        self.assertEqual(stats["PxR"], {"match": 0, "total": 1})
        self.assertEqual(state["stats"]["Mortal"], {"match": 0, "total": 0})

    def test_hora_target_distinguishes_tsumo_from_ron(self):
        tsumo = MODULE._actual_action(
            {"type": "hora", "actor": 0}, actor_id=0, reach_pending=False
        )
        ron = MODULE._actual_action(
            {"type": "hora", "actor": 0, "target": 1},
            actor_id=0, reach_pending=False,
        )
        self.assertEqual(tsumo["type"], "tsumo")
        self.assertEqual(ron["type"], "hora")
        self.assertFalse(MODULE._matches_actual_action(
            {"type": "hora"}, tsumo
        ))
        self.assertFalse(MODULE._matches_actual_action(
            {"type": "tsumo"}, ron
        ))

    def test_actual_action_stats_do_not_mix_tsumo_and_ron(self):
        state = MODULE.new_consensus_state()
        rows = [
            {"models": ["Prism"], "type": "hora"},
            {"models": ["PxR"], "type": "tsumo"},
            {"models": ["Miai"], "type": "hora"},
        ]
        actual = MODULE._actual_action(
            {"type": "hora", "actor": 0}, actor_id=0, reach_pending=False
        )
        MODULE.update_actual_action_stats(rows, actual, state)
        stats = state["actual_stats"]
        self.assertEqual(stats["Prism"], {"match": 0, "total": 1})
        self.assertEqual(stats["PxR"], {"match": 1, "total": 1})
        self.assertEqual(stats["Miai"], {"match": 0, "total": 1})

    def test_uncomparable_actual_action_does_not_enter_denominator(self):
        state = MODULE.new_consensus_state()
        rows = [
            {"models": ["Mortal"], "type": "chi", "pais": ["3m"]},
            {"models": ["Prism"], "type": "dahai", "pais": ["6m"]},
        ]
        actual = {"type": "chi", "pais": ["3m", "4m", "5m"], "target": 1}
        MODULE.update_actual_action_stats(rows, actual, state)
        self.assertEqual(
            state["actual_stats"]["Mortal"], {"match": 0, "total": 0}
        )
        self.assertEqual(
            state["actual_stats"]["Prism"], {"match": 0, "total": 1}
        )

    def test_actual_action_display_hides_disabled_models_and_pxr_in_sanma(self):
        previous = MODULE.CONFIG
        try:
            MODULE.CONFIG = {
                "enable_mortal": False,
                "enable_prism": True,
                "enable_miai": True,
                "enable_pxr": True,
            }
            state = MODULE.new_consensus_state()
            state["actual_stats"]["Prism"] = {"match": 3, "total": 4}
            state["actual_stats"]["Miai"] = {"match": 2, "total": 5}
            display = MODULE.actual_action_display(state, players=3)
            self.assertEqual([item["model"] for item in display], ["Prism", "Miai"])
            self.assertEqual(display[0]["value"], "75.0% (3/4)")
            self.assertEqual(display[1]["value"], "40.0% (2/5)")
        finally:
            MODULE.CONFIG = previous


    def test_low_consistency_keeps_unique_top1_plurality(self):
        rows = [
            {"models": ["Mortal"], "type": "dahai", "pais": ["1m"]},
            {"models": ["Prism"], "type": "dahai", "pais": ["1m"]},
            {"models": ["Miai"], "type": "dahai", "pais": ["1m"]},
            {"models": ["PxR"], "type": "dahai", "pais": ["2m"]},
        ]
        state = MODULE.new_consensus_state()
        state["actual_stats"]["Miai"] = {"match": 99, "total": 100}
        chosen = MODULE.choose_low_consistency(rows, state)
        self.assertEqual(chosen["item"]["pais"], ["1m"])
        self.assertEqual(chosen["votes"], 3)

    def test_low_consistency_2_to_1_to_1_does_not_balance(self):
        rows = [
            {"models": ["Mortal", "Prism"], "type": "dahai", "pais": ["1m"]},
            {"models": ["Miai"], "type": "dahai", "pais": ["2m"]},
            {"models": ["PxR"], "type": "dahai", "pais": ["3m"]},
        ]
        chosen = MODULE.choose_low_consistency(rows, MODULE.new_consensus_state())
        self.assertEqual(chosen["item"]["pais"], ["1m"])
        self.assertEqual(chosen["votes"], 2)

    def test_low_consistency_2_to_2_only_selects_top1_candidates(self):
        rows = [
            {"models": ["Mortal", "Prism"], "type": "dahai", "pais": ["1m"]},
            {"models": ["Miai", "PxR"], "type": "dahai", "pais": ["2m"]},
        ]
        state = MODULE.new_consensus_state()
        state["actual_stats"]["Miai"] = {"match": 90, "total": 100}
        chosen = MODULE.choose_low_consistency(
            rows, state,
            [
                {"type": "dahai", "pais": ["2m"], "value": "60.0%"},
                {"type": "dahai", "pais": ["1m"], "value": "55.0%"},
                {"type": "dahai", "pais": ["9m"], "value": "40.0%"},
            ],
        )
        self.assertEqual(chosen["item"]["pais"], ["1m"])
        self.assertNotEqual(chosen["item"]["pais"], ["9m"])
        self.assertEqual(chosen["votes"], 2)
        self.assertEqual(chosen["miai_balance_rank"], 1)

    def test_low_consistency_1111_uses_only_four_top1_candidates(self):
        rows = [
            {"models": ["Mortal"], "type": "dahai", "pais": ["1m"]},
            {"models": ["Prism"], "type": "dahai", "pais": ["2m"]},
            {"models": ["Miai"], "type": "dahai", "pais": ["3m"]},
            {"models": ["PxR"], "type": "dahai", "pais": ["4m"]},
        ]
        chosen = MODULE.choose_low_consistency(
            rows, MODULE.new_consensus_state(),
            [
                {"type": "dahai", "pais": ["3m"], "value": "60.0%"},
                {"type": "dahai", "pais": ["1m"], "value": "55.0%"},
                {"type": "dahai", "pais": ["2m"], "value": "40.0%"},
            ],
        )
        self.assertEqual(chosen["item"]["pais"], ["1m"])
        self.assertEqual(chosen["votes"], 1)
        self.assertEqual(chosen["miai_balance_rank"], 1)

    def test_low_consistency_requires_all_four_models(self):
        rows = [
            {"models": ["Mortal"], "type": "dahai", "pais": ["1m"]},
            {"models": ["Prism"], "type": "dahai", "pais": ["2m"]},
            {"models": ["Miai"], "type": "dahai", "pais": ["3m"]},
        ]
        self.assertIsNone(MODULE.choose_low_consistency(rows, MODULE.new_consensus_state()))


if __name__ == "__main__":
    unittest.main()
