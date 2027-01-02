"""Analysis-only MJAI bridge for PxR, using its dedicated Python environment."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _clean_unicode(value):
    """Replace lone UTF-16 surrogates before passing events to Rust JSON."""
    if isinstance(value, str):
        result = []
        index = 0
        while index < len(value):
            code = ord(value[index])
            if 0xD800 <= code <= 0xDBFF:
                if index + 1 < len(value):
                    low = ord(value[index + 1])
                    if 0xDC00 <= low <= 0xDFFF:
                        result.append(chr(
                            0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                        ))
                        index += 2
                        continue
                result.append(chr(0xFFFD))
            elif 0xDC00 <= code <= 0xDFFF:
                result.append(chr(0xFFFD))
            else:
                result.append(value[index])
            index += 1
        return "".join(result)
    if isinstance(value, list):
        return [_clean_unicode(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_clean_unicode(item) for item in value)
    if isinstance(value, dict):
        return {
            _clean_unicode(key) if isinstance(key, str) else key:
            _clean_unicode(item)
            for key, item in value.items()
        }
    return value


def load_config() -> dict:
    path = os.environ.get("AKAGI_BOT_CONFIG")
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else {}


def format_suggestion(action: dict) -> dict:
    """Convert PxR's top-1 MJAI action into HUD metadata, never an executable reply."""
    kind = str(action.get("type") or "none")
    pai = action.get("pai")
    consumed = action.get("consumed") or []
    if kind == "chi" and not consumed:
        full_tiles = action.get("pais") or action.get("tiles") or []
        if isinstance(full_tiles, (list, tuple)) and len(full_tiles) == 3:
            remaining = [str(tile) for tile in full_tiles]
            called = str(pai) if pai is not None else ""
            if called in remaining:
                remaining.remove(called)
                consumed = remaining
    # Ankan's pai identifies the kan kind; consumed already contains
    # the four physical tiles. Do not display the kind tile a fifth time.
    tiles = (
        [str(tile) for tile in consumed]
        if kind == "ankan"
        else ([str(pai)] if pai else []) + [str(tile) for tile in consumed]
    )

    if kind == "none":
        label, note = "Skip", "Pass"
    elif kind == "dahai":
        label, note = f"Discard {pai}" if pai else "Discard", ""
    elif kind == "reach_dahai":
        label, note = f"Riichi discard {pai}" if pai else "Riichi", ""
    elif kind in ("chi", "pon", "daiminkan", "ankan", "kakan"):
        label, note = kind.replace("_", " ").title(), ""
    else:
        label, note = kind.replace("_", " ").title(), " ".join(tiles)

    row = {
        "label": label,
        "value": "Top 1",
        "note": note,
        "type": kind,
    }
    if tiles:
        row["pais"] = tiles
    if consumed:
        row["consumed"] = [str(tile) for tile in consumed]
    if action.get("target") is not None:
        row["target"] = action["target"]
    return {
        "type": "none",
        "meta": {"show": {"title": "PxR · top 1", "items": [row]}},
    }


def act_with_events(player, obs, events: list[dict]) -> dict:
    """Run PxR with the observation events since this seat last acted."""
    # The Rust Seats binding expects raw MJAI JSON lines (each line must
    # decode to an Event object). Some RiichiEnv history paths yield a
    # JSON-encoded string instead, so unwrap exactly that extra layer.
    event_lines = []
    for event in events:
        if isinstance(event, str):
            line = event
            try:
                decoded = json.loads(line)
            except json.JSONDecodeError:
                decoded = None
            if isinstance(decoded, str):
                line = decoded
            event_lines.append(line)
        else:
            event_lines.append(
                json.dumps(event, ensure_ascii=False, separators=(",", ":"))
            )
    # Use the selected legal action's tile directly for riichi.
    chosen_indices = []
    original_choose = getattr(player, "_choose", None)
    if callable(original_choose):
        def capture_choose(n):
            indices = original_choose(n)
            chosen_indices.extend(int(index) for index in indices)
            return indices
        player._choose = capture_choose
    # Temporary 4P ankan diagnostics: log inputs immediately before Rust.
    ankan_events = []
    for line in event_lines:
        try:
            event = json.loads(line)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(event, dict) and event.get("type") == "ankan":
            ankan_events.append(event)

    if ankan_events:
        hand_ids = [int(x) for x in obs.hand]
        hand_counts = [sum(1 for x in hand_ids if x // 4 == k) for k in range(34)]
        drawn_id = None if obs.drawn_tile is None else int(obs.drawn_tile)
        legal = obs.legal_actions()
        print(
            "[pxr-adapter] ANKAN-INPUT "
            + json.dumps({
                "seat": int(obs.player_id),
                "hand_len": len(hand_ids),
                "hand_ids": hand_ids,
                "hand_counts_34": hand_counts,
                "drawn_tile_id": drawn_id,
                "own_melds": repr(obs.melds[int(obs.player_id)]),
                "legal_actions": repr(legal),
                "ankan_events": ankan_events,
            }, ensure_ascii=False, separators=(",", ":")),
            file=sys.stderr,
            flush=True,
        )

    try:
        action = player._act([(0, obs.player_id, obs, event_lines)])[0]
    finally:
        if callable(original_choose):
            player._choose = original_choose

    result = action.to_mjai()
    result = dict(json.loads(result) if isinstance(result, str) else result)

    action_types = __import__("riichienv").ActionType
    if int(action.action_type) == int(action_types.TSUMO):
        result["type"] = "tsumo"
    elif int(action.action_type) == int(action_types.RON):
        result["type"] = "hora"

    if int(action.action_type) == int(action_types.RIICHI):
        if action.tile is not None:
            from pxr_mahjong.game.tiles import kind_name

            tile_id = int(action.tile)
            result["type"] = "reach_dahai"
            tile_name = kind_name(
                tile_id // 4,
                tile_id in (16, 52, 88),
            )
            result["pai"] = {
                "E": "1z", "S": "2z", "W": "3z", "N": "4z",
                "P": "5z", "F": "6z", "C": "7z",
            }.get(tile_name, tile_name)
        else:
            from pxr_mahjong.game.actions import KAN0, RIICHI0, discard_of

            if chosen_indices and RIICHI0 <= chosen_indices[0] < KAN0:
                declaration = discard_of(
                    obs.legal_actions(),
                    chosen_indices[0] - RIICHI0,
                    obs.drawn_tile,
                )
                tile_id = int(declaration.tile)
                from pxr_mahjong.game.tiles import kind_name

                result["type"] = "reach_dahai"
                tile_name = kind_name(tile_id // 4, tile_id in (16, 52, 88))
                result["pai"] = {
                    "E": "1z", "S": "2z", "W": "3z", "N": "4z",
                    "P": "5z", "F": "6z", "C": "7z",
                }.get(tile_name, tile_name)
            else:
                print(
                    "[pxr-adapter] RIICHI declaration tile could not be recovered",
                    file=sys.stderr,
                    flush=True,
                )

    print(
        f"[pxr-adapter] decision action_type={int(action.action_type)} "
        f"tile={action.tile!r} result_type={result.get('type')} "
        f"pai={result.get('pai')!r} "
        f"consumed={result.get('consumed')!r} "
        f"target={result.get('target')!r}",
        file=sys.stderr,
        flush=True,
    )

    result.setdefault("actor", obs.player_id)
    if result.get("type") == "dahai":
        result["tsumogiri"] = (
            obs.drawn_tile is not None and action.tile == obs.drawn_tile
        )
    return result


def decision_events(obs) -> list:
    """Return the incremental MJAI events belonging to this observation."""
    getter = getattr(obs, "new_events", None)
    if not callable(getter):
        return []
    events = getter()
    return list(events) if events else []


def main() -> None:
    try:
        cfg = load_config()
    except Exception as exc:
        print(f"[pxr-adapter] config: {type(exc).__name__}: {exc}", file=sys.stderr)
        cfg = {}

    player = None
    env = None
    seat = None
    player_count = 4
    pending_events = []
    last_log_len = 0
    device = str(cfg.get("pxr_device") or "auto").strip().lower()
    if device == "auto":
        device = None

    for line in sys.stdin:
        try:
            events = _clean_unicode(json.loads(line))
            if not isinstance(events, list):
                raise ValueError("expected Akagi event array")

            answer = {"type": "none"}
            for event in events:
                if not isinstance(event, dict):
                    continue
                kind = event.get("type")

                if kind == "start_game":
                    names = event.get("names")
                    player_count = len(names) if isinstance(names, list) and names else 4
                    seat = int(event.get("id", 0))
                    env = None
                    if player_count != 4:
                        continue
                    if player is None:
                        import pxr_mahjong as pxr
                        player = pxr.load(weights="pxr_7M_v1.3", device=device, sample="deterministic")
                        print(
                            f"[pxr-adapter] loaded PxR: {player.describe()}",
                            file=sys.stderr,
                        )
                    from riichienv import GameRule, RiichiEnv
                    env = RiichiEnv(
                        game_mode="4p-red-half",
                        rule=GameRule.default_tenhou(),
                    )
                    pending_events.clear()
                    last_log_len = 0
                    # Akagi emits an integer seat id; riichienv expects a string here.
                    event = dict(event)
                    event["id"] = str(event.get("id", 0))
                    obs = env.observe_event(event, seat)
                elif kind == "end_game":
                    if env is not None and seat is not None:
                        env.observe_event(event, seat)
                    env = None
                    seat = None
                    pending_events.clear()
                    last_log_len = 0
                    continue
                elif env is not None and seat is not None and player_count == 4:
                    obs = env.observe_event(event, seat)
                else:
                    continue

                if env is not None:
                    current_log = list(env.mjai_log)
                    if len(current_log) < last_log_len:
                        pending_events.clear()
                        last_log_len = 0
                    pending_events.extend(
                        item for item in current_log[last_log_len:]
                        if not (isinstance(item, dict) and item.get("type") == "start_game")
                    )
                    last_log_len = len(current_log)

                print(
                    f"[pxr-adapter] obs-check kind={kind!r} "
                    f"obs_none={obs is None} env_active={env is not None} "
                    f"history_len={len(pending_events)}",
                    file=sys.stderr,
                    flush=True,
                )
                if obs is not None:
                    history = list(pending_events)
                    suggestion = act_with_events(player, obs, history)
                    pending_events.clear()
                    answer = format_suggestion(suggestion)

            print(json.dumps(answer, ensure_ascii=False, separators=(",", ":")), flush=True)
        except Exception as exc:
            print(
                f"[pxr-adapter] {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            import traceback
            traceback.print_exc(file=sys.stderr)
            env = None
            seat = None
            pending_events.clear()
            last_log_len = 0
            print('{"type":"none"}', flush=True)


if __name__ == "__main__":
    main()
