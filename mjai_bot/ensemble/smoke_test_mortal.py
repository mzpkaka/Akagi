"""Optional CPU smoke test for installed official Mortal 3P/4P models.

Run after install_all.py:
    python smoke_test_mortal.py
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKENDS = ROOT / "backends"


def _reader(process: subprocess.Popen[str]) -> queue.Queue[str]:
    if process.stdout is None:
        raise RuntimeError("Mortal stdout pipe is unavailable")
    lines: queue.Queue[str] = queue.Queue()

    def read() -> None:
        for line in process.stdout:
            lines.put(line)

    threading.Thread(target=read, name="mortal-smoke-stdout", daemon=True).start()
    return lines


def _exchange(
    process: subprocess.Popen[str],
    lines: queue.Queue[str],
    event: dict,
    timeout: float = 180.0,
) -> dict:
    if process.stdin is None:
        raise RuntimeError("Mortal stdin pipe is unavailable")
    process.stdin.write(json.dumps([event], separators=(",", ":")) + "\n")
    process.stdin.flush()
    try:
        line = lines.get(timeout=timeout)
    except queue.Empty as failure:
        raise TimeoutError(f"Mortal did not respond to {event.get('type')}") from failure
    try:
        value = json.loads(line)
    except json.JSONDecodeError as failure:
        raise RuntimeError(f"Mortal returned non-JSON stdout: {line.rstrip()}") from failure
    if not isinstance(value, dict):
        raise RuntimeError(f"Mortal returned a non-object response: {value!r}")
    return value


def _fixture(players: int) -> list[dict]:
    names = ["Akagi", "P1", "P2"] + (["P3"] if players == 4 else [])
    own_hand = (
        ["1p", "2p", "3p", "4p", "5pr", "6p", "7p", "8p", "9p", "1s", "2s", "3s", "4s"]
        if players == 3 else
        ["1m", "2m", "3m", "4m", "5mr", "6m", "7m", "8m", "9m", "1p", "2p", "3p", "4p"]
    )
    hidden_hand = ["?"] * 13
    scores = [35000] * 3 if players == 3 else [25000] * 4
    events = [
        {"type": "start_game", "names": names, "id": 0},
        {
            "type": "start_kyoku",
            "bakaze": "E",
            "kyoku": 2,
            "honba": 0,
            "kyotaku": 0,
            "oya": 1,
            "scores": scores,
            "dora_marker": "9s",
            "tehais": [own_hand] + [hidden_hand.copy() for _ in range(players - 1)],
        },
    ]
    for actor in range(1, players):
        events.extend((
            {"type": "tsumo", "actor": actor, "pai": "?"},
            {
                "type": "dahai",
                "actor": actor,
                "pai": ["E", "S", "W"][actor - 1],
                "tsumogiri": False,
            },
        ))
    events.append({"type": "tsumo", "actor": 0, "pai": "6s"})
    return events


def check_mode(mode: str) -> None:
    players = 3 if mode == "3p" else 4
    folder = BACKENDS / f"mortal-{mode}"
    python = folder / ".venv" / ("Scripts" if os.name == "nt" else "bin") / (
        "python.exe" if os.name == "nt" else "python"
    )
    bot = folder / "bot.py"
    if not python.is_file() or not bot.is_file():
        raise FileNotFoundError(f"Mortal {mode} is not installed; run install_all.py first")

    process = subprocess.Popen(
        [str(python), str(bot)],
        cwd=folder,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=None,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    lines = _reader(process)
    try:
        reply: dict = {"type": "none"}
        for event in _fixture(players):
            reply = _exchange(process, lines, event)
        if reply.get("type") in (None, "none"):
            raise RuntimeError(f"Mortal {mode} loaded but produced no action for the test draw")
        show = ((reply.get("meta") or {}).get("show") or {}).get("items") or []
        suggestion = show[0].get("label") if show else f"{reply.get('type')} {reply.get('pai', '')}".strip()
        print(f"Mortal {mode} inference passed: {suggestion}")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()


def main() -> int:
    modes = sys.argv[1:] or ["4p", "3p"]
    if any(mode not in ("3p", "4p") for mode in modes):
        raise SystemExit("Usage: python smoke_test_mortal.py [3p] [4p]")
    for mode in modes:
        check_mode(mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
