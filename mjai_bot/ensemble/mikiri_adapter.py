"""Translate Akagi's batched MJAI JSONL protocol to Mikiri's event-per-line CLI."""
from __future__ import annotations
import json, os, subprocess, sys
from pathlib import Path

def load_config():
    p = os.environ.get("AKAGI_BOT_CONFIG")
    return json.loads(Path(p).read_text(encoding="utf-8")) if p else {}

def main():
    try:
        cfg = load_config()
    except Exception as exc:
        print(f"[mikiri-adapter] config: {exc}", file=sys.stderr)
        cfg = {}
    cli = str(cfg.get("mikiri_cli", "")).strip()
    model4 = str(cfg.get("mikiri_model_4p", "")).strip()
    model3 = str(cfg.get("mikiri_model_3p", "")).strip()
    bot_id = str(cfg.get("mikiri_bot_id", "B")).strip() or "B"
    proc = None
    current_seat = None
    current_model = None

    def stop():
        nonlocal proc, current_seat, current_model
        if proc is not None and proc.poll() is None:
            try: proc.terminate()
            except Exception: pass
        proc = None
        current_seat = None
        current_model = None

    def start(seat, players):
        nonlocal proc, current_seat, current_model
        model = model3 if players == 3 else model4
        if not cli or not model:
            raise RuntimeError("Set Mikiri CLI and matching 3p/4p model path in Ensemble settings")
        if proc is not None and proc.poll() is None and current_seat == seat and current_model == model:
            return
        stop()
        proc = subprocess.Popen([cli, "--model", model, "--seat", str(seat), "--bot", bot_id],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None, text=True,
            encoding="utf-8", bufsize=1)
        current_seat, current_model = seat, model

    for line in sys.stdin:
        try:
            events = json.loads(line)
            if not isinstance(events, list):
                raise ValueError("expected Akagi event array")
            answer = {"type": "none"}
            for event in events:
                kind = event.get("type")
                if kind == "start_game":
                    players = len(event.get("names", [])) or 4
                    start(int(event.get("id", 0)), players)
                if proc is None:
                    # Akagi may send an empty pre-game batch.
                    continue
                proc.stdin.write(json.dumps(event, separators=(",", ":")) + "\\n")
                proc.stdin.flush()
                reply_line = proc.stdout.readline()
                if not reply_line:
                    raise RuntimeError("Mikiri CLI exited without a reply")
                reply = json.loads(reply_line)
                if reply.get("type") != "none":
                    answer = reply
                if kind == "end_game":
                    stop()
            print(json.dumps(answer, separators=(",", ":")), flush=True)
        except Exception as exc:
            print(f"[mikiri-adapter] {exc}", file=sys.stderr)
            stop()
            print('{"type":"none"}', flush=True)
    stop()

if __name__ == "__main__":
    main()
