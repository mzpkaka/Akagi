#!/usr/bin/env python3
"""Scan reproducible 4-player riichienv games for ankan events.

Run:
  python pxr_4p_ankan_scanner.py --start 0 --count 10000 --out pxr_ankan_cases

Uses only game_mode="4p-red-half" and four RandomAgent seats.
"""
from __future__ import annotations
import argparse
import json
import sys
import traceback
from pathlib import Path
from typing import Any


def plain(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if hasattr(value, "to_json"):
        try:
            return plain(value.to_json())
        except Exception:
            pass
    if hasattr(value, "__dict__"):
        try:
            return plain(vars(value))
        except Exception:
            pass
    return repr(value)


def event_type(event: Any) -> str | None:
    if isinstance(event, str):
        try:
            event = json.loads(event)
        except Exception:
            return None
    if isinstance(event, dict):
        return event.get("type")
    return getattr(event, "type", None)


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan 4P riichienv games for ankan.")
    parser.add_argument("--start", type=int, default=0, help="first seed, inclusive")
    parser.add_argument("--count", type=int, default=1000, help="number of seeds")
    parser.add_argument("--out", type=Path, default=Path("pxr_ankan_cases"))
    parser.add_argument("--max-steps", type=int, default=2500)
    parser.add_argument("--progress-every", type=int, default=25)
    args = parser.parse_args()

    try:
        from riichienv import RiichiEnv
        from riichienv.agents import RandomAgent
    except Exception as exc:
        print(f"[FATAL] riichienv import failed: {exc}", file=sys.stderr)
        return 2

    args.out.mkdir(parents=True, exist_ok=True)
    summary_path = args.out / "summary.jsonl"
    scanned = found = errors = 0

    print("[INFO] 4P-only scanner; no 3P games or settings are accessed.")
    print(f"[INFO] seeds={args.start}..{args.start + args.count - 1}")
    print(f"[INFO] output={args.out.resolve()}")

    with summary_path.open("a", encoding="utf-8") as summary:
        for seed in range(args.start, args.start + args.count):
            try:
                env = RiichiEnv(game_mode="4p-red-half", seed=seed)
                observations = env.reset(seed=seed)
                agents = {pid: RandomAgent(seed=seed * 10 + pid) for pid in range(4)}
                steps = 0

                while not env.done() and steps < args.max_steps:
                    # riichienv 0.4.8 API: reset/step return the observations
                    # for the players who must act; step accepts {player_id: Action}.
                    actions = {
                        pid: agents[pid].act(obs)
                        for pid, obs in observations.items()
                    }
                    if not actions:
                        raise RuntimeError(
                            "step returned no actionable observations before game end"
                        )
                    observations = env.step(actions)
                    steps += 1

                log = list(getattr(env, "mjai_log", []) or [])
                ankan_indices = [
                    i for i, event in enumerate(log)
                    if event_type(event) == "ankan"
                ]
                status = "done" if env.done() else "step_limit"
                scanned += 1

                if ankan_indices:
                    found += 1
                    case_path = args.out / f"seed_{seed}_ankan.json"
                    case = {
                        "seed": seed,
                        "game_mode": "4p-red-half",
                        "status": status,
                        "steps": steps,
                        "ankan_log_indices": ankan_indices,
                        "ankan_events": [plain(log[i]) for i in ankan_indices],
                        "mjai_log": plain(log),
                    }
                    case_path.write_text(
                        json.dumps(case, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    row = {
                        "seed": seed,
                        "steps": steps,
                        "ankan_count": len(ankan_indices),
                        "file": case_path.name,
                    }
                    print(
                        f"[FOUND] seed={seed} steps={steps} "
                        f"ankan={len(ankan_indices)} file={case_path.name}"
                    )
                    summary.write(json.dumps(row, ensure_ascii=False) + "\n")
                    summary.flush()

                if scanned % args.progress_every == 0:
                    print(
                        f"[PROGRESS] scanned={scanned} found={found} "
                        f"errors={errors} last_seed={seed}"
                    )

            except KeyboardInterrupt:
                print("\n[STOP] interrupted.")
                break
            except Exception as exc:
                scanned += 1
                errors += 1
                print(f"[ERROR] seed={seed}: {type(exc).__name__}: {exc}", file=sys.stderr)
                if errors == 1:
                    traceback.print_exc()
                summary.write(json.dumps({
                    "seed": seed,
                    "error": f"{type(exc).__name__}: {exc}",
                }, ensure_ascii=False) + "\n")
                summary.flush()

    print(f"[DONE] scanned={scanned} found={found} errors={errors}")
    print(f"[OUT] {args.out.resolve()}")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
