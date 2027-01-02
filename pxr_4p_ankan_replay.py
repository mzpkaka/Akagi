#!/usr/bin/env python3
"""Replay a saved 4P riichienv MJAI log through PxR using two event paths.

Path A mirrors Akagi: accumulate env.mjai_log deltas between this seat's
observations and pass them to player._act().
Path B uses Observation.new_events(), PxR's normal public/default path.

This script is diagnostic only. It does not edit Akagi source/configuration.
"""
from __future__ import annotations
import argparse
import json
import traceback
from pathlib import Path


def as_line(event):
    if isinstance(event, str):
        try:
            decoded = json.loads(event)
        except Exception:
            decoded = None
        return decoded if isinstance(decoded, str) else event
    return json.dumps(event, ensure_ascii=False, separators=(",", ":"))


def read_obs_events(obs):
    value = obs.new_events()
    if value is None:
        return []
    return list(value)


def compact_obs(obs):
    hand = [int(x) for x in obs.hand]
    drawn = None if obs.drawn_tile is None else int(obs.drawn_tile)
    counts = [sum(1 for tile in hand if tile // 4 == k) for k in range(34)]
    return {
        "player_id": int(obs.player_id),
        "hand_len": len(hand),
        "hand_ids": hand,
        "hand_counts_34": counts,
        "drawn_tile_id": drawn,
        "drawn_kind": None if drawn is None else drawn // 4,
        "legal_actions": repr(obs.legal_actions()),
        "melds": repr(obs.melds[int(obs.player_id)]),
    }


def run_path(path_name, log, seat, model_name, device):
    from riichienv import GameRule, RiichiEnv
    import pxr_mahjong as pxr

    print(f"\n=== {path_name} ===", flush=True)
    env = RiichiEnv(game_mode="4p-red-half", rule=GameRule.default_tenhou())
    player = pxr.load(device=device, sample="deterministic")
    print(f"[MODEL] {player.describe()}", flush=True)

    last_len = 0
    pending = []
    decisions = 0
    for log_index, raw_event in enumerate(log):
        event = dict(raw_event) if isinstance(raw_event, dict) else raw_event
        if isinstance(event, dict) and event.get("type") == "start_game":
            event["id"] = str(event.get("id", 0))
        obs = env.observe_event(event, seat)

        current_log = list(env.mjai_log)
        if len(current_log) < last_len:
            pending.clear()
            last_len = 0
        pending.extend(
            item for item in current_log[last_len:]
            if not (isinstance(item, dict) and item.get("type") == "start_game")
        )
        last_len = len(current_log)

        if obs is None:
            continue

        decisions += 1
        delta_lines = [as_line(item) for item in pending]
        official_lines = [as_line(item) for item in read_obs_events(obs)]
        is_after_ankan = any(
            json.loads(line).get("type") == "ankan"
            for line in delta_lines
            if isinstance(json.loads(line), dict)
        )
        if is_after_ankan:
            print(f"[ANKAN-DECISION] log_index={log_index}", flush=True)
            print("[OBS]", json.dumps(compact_obs(obs), ensure_ascii=False), flush=True)
            print("[AKAGI-DELTA]", json.dumps(
                [json.loads(x) for x in delta_lines], ensure_ascii=False
            ), flush=True)
            print("[OFFICIAL-NEW-EVENTS]", json.dumps(
                [json.loads(x) for x in official_lines], ensure_ascii=False
            ), flush=True)

        selected_lines = delta_lines if path_name == "AKAGI_DELTA" else official_lines
        try:
            action = player._act([(0, obs.player_id, obs, selected_lines)])[0]
            if is_after_ankan:
                print("[PX R ACTION]", action.to_mjai(), flush=True)
                print("[RESULT] no panic", flush=True)
        except Exception as exc:
            print(
                f"[PANIC/ERROR] path={path_name} log_index={log_index} "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
            traceback.print_exc()
            return False
        pending.clear()

    print(f"[DONE] path={path_name} decisions={decisions}", flush=True)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="pxr_ankan_cases/seed_3_ankan.json")
    ap.add_argument("--seat", type=int, default=2)
    ap.add_argument("--device", default="auto")
    args = ap.parse_args()
    if args.device and args.device.strip().lower() == "auto":
        args.device = None

    data = json.loads(Path(args.case).read_text(encoding="utf-8"))
    log = data["mjai_log"]
    print(
        f"[CASE] seed={data.get('seed')} events={len(log)} "
        f"ankan_indices={data.get('ankan_log_indices')} seat={args.seat}",
        flush=True,
    )
    ok_a = run_path("AKAGI_DELTA", log, args.seat, "PxR", args.device)
    ok_b = run_path("OFFICIAL_NEW_EVENTS", log, args.seat, "PxR", args.device)
    print(f"\n[SUMMARY] akagi_delta_ok={ok_a} official_events_ok={ok_b}", flush=True)
    return 0 if ok_a and ok_b else 1


if __name__ == "__main__":
    raise SystemExit(main())
