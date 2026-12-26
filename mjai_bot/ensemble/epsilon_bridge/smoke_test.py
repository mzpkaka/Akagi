"""End-to-end CPU smoke test for the official 3P and 4P Epsilon bridges."""
from __future__ import annotations

import json
import os
import select
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "models" / "epsilon" / "runtime"


def exchange(process: subprocess.Popen[str], events: list[dict], timeout: float = 30.0) -> dict:
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(json.dumps(events, separators=(",", ":")) + "\n")
    process.stdin.flush()
    ready, _, _ = select.select([process.stdout], [], [], timeout)
    if not ready:
        raise TimeoutError("Epsilon bridge did not answer within the smoke-test timeout")
    line = process.stdout.readline()
    if not line:
        raise RuntimeError(f"Epsilon bridge exited with code {process.poll()}")
    try:
        value = json.loads(line)
    except json.JSONDecodeError as failure:
        raise RuntimeError(f"Bridge stdout was not one JSON line: {line!r}") from failure
    if not isinstance(value, dict):
        raise ValueError("Epsilon bridge returned a non-object response")
    return value


def check_mode(mode: str) -> None:
    players = 3 if mode == "3p" else 4
    bridge = RUNTIME / f"epsilon-akagi-bridge-{mode}.jar"
    runtime = RUNTIME / f"epsilon-prism-{mode}-all.jar"
    if not bridge.is_file() or not runtime.is_file():
        raise FileNotFoundError(f"Epsilon {mode} runtime has not been installed")
    main_class = (
        "com.epsilon.reviewer.AkagiMjaiBridge3p"
        if mode == "3p" else "com.epsilon.reviewer.AkagiMjaiBridge4p"
    )
    classpath = os.pathsep.join((str(bridge), str(runtime)))
    env = os.environ.copy()
    env["AKAGI_PLAYER_ID"] = "0"
    names = ["Akagi", "P1", "P2"] + (["P3"] if players == 4 else [])
    scores = [35000, 35000, 35000] if players == 3 else [25000] * 4
    own_hand = (
        ["1p", "2p", "3p", "4p", "5pr", "6p", "7p", "8p", "9p", "1s", "2s", "3s", "4s"]
        if players == 3 else
        ["1m", "2m", "3m", "4m", "5mr", "6m", "7m", "8m", "9m", "1p", "2p", "3p", "4p"]
    )
    hands = [own_hand] + [[] for _ in range(players - 1)]
    start_game = {"type": "start_game", "id": 0, "num_players": players, "names": names}
    start_round = {
        "type": "start_kyoku",
        "bakaze": "E",
        "kyoku": 1,
        "honba": 0,
        "kyotaku": 0,
        "oya": 0,
        "scores": scores,
        "dora_marker": "9s",
        "tehais": hands,
    }
    draw = {"type": "tsumo", "actor": 0, "pai": "6s"}

    process = subprocess.Popen(
        ["java", "-cp", classpath, main_class],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=None,
        text=True,
        encoding="utf-8",
        bufsize=1,
    )
    deadline = time.monotonic() + 240
    try:
        exchange(process, [start_game])
        while time.monotonic() < deadline:
            exchange(process, [start_round])
            reply = exchange(process, [draw])
            items = ((reply.get("meta") or {}).get("show") or {}).get("items") or []
            if items:
                print(f"Epsilon {mode} Top-1 smoke test passed: {items[0].get('label')}")
                return
            time.sleep(1)
        raise TimeoutError(f"Epsilon {mode} model did not produce a Top-1 suggestion within 240 seconds")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)


def main() -> None:
    check_mode("4p")
    check_mode("3p")


if __name__ == "__main__":
    main()
