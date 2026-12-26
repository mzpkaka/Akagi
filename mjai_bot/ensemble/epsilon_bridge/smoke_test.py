"""End-to-end CPU smoke test for the official 3P and 4P Epsilon bridges."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "models" / "epsilon" / "runtime"


def start_stdout_reader(process: subprocess.Popen[str]) -> queue.Queue[str]:
    if process.stdout is None:
        raise RuntimeError("Epsilon bridge stdout pipe is unavailable")
    lines: queue.Queue[str] = queue.Queue()

    def read_lines() -> None:
        for line in process.stdout:
            lines.put(line)

    threading.Thread(target=read_lines, name="epsilon-smoke-stdout", daemon=True).start()
    return lines


def exchange(
    process: subprocess.Popen[str],
    lines: queue.Queue[str],
    events: list[dict],
    timeout: float = 30.0,
) -> dict:
    assert process.stdin is not None
    process.stdin.write(json.dumps(events, separators=(",", ":")) + "\n")
    process.stdin.flush()
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Epsilon bridge did not return a JSON response")
        try:
            line = lines.get(timeout=remaining)
        except queue.Empty as failure:
            raise TimeoutError("Epsilon bridge did not return a JSON response") from failure
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            # Epsilon's logback appender may retain the original System.out.
            continue
        if isinstance(value, dict):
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
    env["PYTORCH_VERSION"] = "2.11.0"
    env["PYTORCH_FLAVOR"] = "cpu"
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
        "kyoku": 2,
        "honba": 0,
        "kyotaku": 0,
        "oya": 1,
        "scores": scores,
        "dora_marker": "9s",
        "tehais": hands,
    }
    opponent_discards = [
        event
        for actor in range(1, players)
        for event in (
            {"type": "tsumo", "actor": actor, "pai": "?"},
            {"type": "dahai", "actor": actor, "pai": ["E", "S", "W"][actor - 1], "tsumogiri": False},
        )
    ]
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
        errors="replace",
        bufsize=1,
    )
    lines = start_stdout_reader(process)
    deadline = time.monotonic() + 240
    try:
        exchange(process, lines, [start_game])
        while time.monotonic() < deadline:
            exchange(process, lines, [start_round])
            for public_event in opponent_discards:
                exchange(process, lines, [public_event])
            reply = exchange(process, lines, [draw])
            items = ((reply.get("meta") or {}).get("show") or {}).get("items") or []
            if items:
                message = f"Epsilon {mode} Top-1 smoke test passed: {items[0].get('label')}"
                print(message.encode("ascii", "backslashreplace").decode("ascii"))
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
