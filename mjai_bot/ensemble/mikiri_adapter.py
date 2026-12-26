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
    pending_start = None
    pending_seat = 0
    pending_players = None

    def stop():
        nonlocal proc, current_seat, current_model
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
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
        proc = subprocess.Popen(
            [cli, "--model", model, "--seat", str(seat), "--bot", bot_id],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
            text=True, encoding="utf-8", bufsize=1,
        )
        current_seat, current_model = seat, model

    def send_event(event):
        if proc is None:
            return {"type": "none"}
        proc.stdin.write(json.dumps(event, separators=(",", ":")) + "\n")
        proc.stdin.flush()
        reply_line = proc.stdout.readline()
        if not reply_line:
            raise RuntimeError("Mikiri CLI exited without a reply")
        return json.loads(reply_line)

    for line in sys.stdin:
        try:
            events = json.loads(line)
            if not isinstance(events, list):
                raise ValueError("expected Akagi event array")
            answer = {"type": "none"}
            for event in events:
                kind = event.get("type")
                if kind == "start_game":
                    stop()
                    pending_start = event
                    pending_seat = int(event.get("id", 0))
                    names = event.get("names")
                    pending_players = len(names) if isinstance(names, list) and names else None
                    continue
                if kind == "start_kyoku" and proc is None and pending_start is not None:
                    scores = event.get("scores")
                    tehais = event.get("tehais")
                    players = pending_players or (len(scores) if isinstance(scores, list) else None) or (len(tehais) if isinstance(tehais, list) else 4)
                    start(pending_seat, players)
                    start_reply = send_event(pending_start)
                    pending_start = None
                if proc is None:
                    continue
                reply = send_event(event)
                if reply.get("type") != "none":
                    answer = reply
                if kind == "end_game":
                    stop()
                    pending_start = None
            print(json.dumps(answer, separators=(",", ":")), flush=True)
        except Exception as exc:
            print(f"[mikiri-adapter] {exc}", file=sys.stderr)
            stop()
            pending_start = None
            print('{"type":"none"}', flush=True)
    stop()

if __name__ == "__main__":
    main()
