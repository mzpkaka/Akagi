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
    # RiichiEnv's Ankan MJAI action carries the kan kind in both `pai`
    # and all four `consumed` tiles; show the physical four only once.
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
        label, note = f"Riichi · discard {pai}" if pai else "Riichi", ""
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
    if action.get("target") is not None:
        row["target"] = action["target"]
    return {
        "type": "none",
        "meta": {"show": {"title": "PxR · top 1", "items": [row]}},
    }


def decision_events(obs):
    """Return this seat's complete MJAI delta from the observation itself."""
    return obs.new_events()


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
    action = player._act([(0, obs.player_id, obs, event_lines)])[0]

    result = action.to_mjai()
    result = dict(json.loads(result) if isinstance(result, str) else result)

    if int(action.action_type) == int(__import__("riichienv").ActionType.RIICHI):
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
            print(
                "[pxr-adapter] RIICHI action has no declaration tile",
                file=sys.stderr,
                flush=True,
            )

    print(
        f"[pxr-adapter] decision action_type={int(action.action_type)} "
        f"tile={action.tile!r} result_type={result.get('type')} "
        f"pai={result.get('pai')!r}",
        file=sys.stderr,
        flush=True,
    )

    result.setdefault("actor", obs.player_id)
    if result.get("type") == "dahai":
        result["tsumogiri"] = (
            obs.drawn_tile is not None and action.tile == obs.drawn_tile
        )
    return result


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
                        player = pxr.load(device=device, sample="deterministic")
                        print(
                            f"[pxr-adapter] loaded PxR: {player.describe()}",
                            file=sys.stderr,
                        )
                    from riichienv import GameRule, RiichiEnv
                    env = RiichiEnv(
                        game_mode="4p-red-half",
                        rule=GameRule.default_tenhou(),
                    )
                    # Akagi emits an integer seat id; riichienv expects a string here.
                    event = dict(event)
                    event["id"] = str(event.get("id", 0))
                    obs = env.observe_event(event, seat)
                elif kind == "end_game":
                    if env is not None and seat is not None:
                        env.observe_event(event, seat)
                    env = None
                    seat = None
                    continue
                elif env is not None and seat is not None and player_count == 4:
                    obs = env.observe_event(event, seat)
                else:
                    continue

                print(
                    f"[pxr-adapter] obs-check kind={kind!r} "
                    f"obs_none={obs is None} env_active={env is not None}",
                    file=sys.stderr,
                    flush=True,
                )
                if obs is not None:
                    # PxR expects this seat's complete event delta since its previous decision.
                    # RiichiEnv's global mjai_log is not the observation-lane contract and can
                    # split an ankan from its following rinshan tsumo.
                    history = decision_events(obs)
                    print(
                        f"[pxr-adapter] decision-events={len(history)} "
                        f"drawn_tile={obs.drawn_tile!r}",
                        file=sys.stderr,
                        flush=True,
                    )
                    suggestion = act_with_events(player, obs, history)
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
            print('{"type":"none"}', flush=True)


if __name__ == "__main__":
    main()
