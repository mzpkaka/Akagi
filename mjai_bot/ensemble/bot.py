"""Three-model MJAI ensemble host for Akagi."""
from __future__ import annotations
import concurrent.futures, json, os, shlex, subprocess, sys, threading
from pathlib import Path

NAMES = ("Mortal", "Epsilon-Prism v2", "Mikiri")
cfg_path = os.environ.get("AKAGI_BOT_CONFIG")
try:
    CONFIG = json.loads(Path(cfg_path).read_text(encoding="utf-8")) if cfg_path else {}
except Exception as exc:
    print(f"[ensemble] config error: {exc}", file=sys.stderr)
    CONFIG = {}
POOL = concurrent.futures.ThreadPoolExecutor(max_workers=6)
LOCKS = {name: threading.Lock() for name in NAMES}
PROCESSES = {name: None for name in NAMES}
COMMAND_KEYS = {"Mortal": "mortal_command", "Epsilon-Prism v2": "epsilon_command", "Mikiri": "mikiri_command"}

def ask_backend(name, events):
    with LOCKS[name]:
        command = str(CONFIG.get(COMMAND_KEYS[name], "")).strip()
        if not command:
            return None
        proc = PROCESSES[name]
        if proc is None or proc.poll() is not None:
            try:
                proc = subprocess.Popen(shlex.split(command), stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=None, text=True, encoding="utf-8", bufsize=1)
                PROCESSES[name] = proc
            except Exception as exc:
                print(f"[ensemble] start {name}: {exc}", file=sys.stderr)
                return None
        try:
            proc.stdin.write(json.dumps(events, separators=(",", ":")) + "\n")
            proc.stdin.flush()
            future = POOL.submit(proc.stdout.readline)
            line = future.result(timeout=4.0)
            if not line:
                raise RuntimeError("backend closed stdout")
            response = json.loads(line)
            if not isinstance(response, dict):
                raise ValueError("backend response must be an object")
            return response
        except Exception as exc:
            print(f"[ensemble] {name}: {exc}", file=sys.stderr)
            try: proc.kill()
            except Exception: pass
            PROCESSES[name] = None
            return None

def hud_row(name, response):
    if not response:
        return {"label": name, "value": "Unavailable", "note": "Backend not configured or no response"}
    action = {k:v for k,v in response.items() if k not in ("meta", "debug")}
    kind = action.get("type", "none")
    label = (f"Discard {action.get('pai')}" if kind == "dahai" else
             f"Riichi · discard {action.get('pai')}" if kind == "reach_dahai" else
             "Pass / no action" if kind == "none" else kind.replace("_", " ").title())
    show = (response.get("meta") or {}).get("show") or {}
    items = show.get("items") or []
    first = items[0] if items and isinstance(items[0], dict) else {}
    row = {"label": name, "value": first.get("value") or kind,
           "note": first.get("label") or label}
    if first.get("note"): row["note"] += " · " + str(first["note"])
    if first.get("pais"): row["pais"] = first["pais"]
    elif action.get("pai"): row["pais"] = [action["pai"]]
    row["type"] = kind
    return row

def main():
    players = 4
    for line in sys.stdin:
        line = line.strip()
        if not line: continue
        try:
            events = json.loads(line)
            if not isinstance(events, list): raise ValueError("expected event array")
            for event in events:
                if event.get("type") == "start_game" and isinstance(event.get("names"), list):
                    if len(event["names"]) in (3, 4): players = len(event["names"])
                elif event.get("type") == "start_kyoku":
                    for field in ("scores", "tehais"):
                        value = event.get(field)
                        if isinstance(value, list) and len(value) in (3, 4):
                            players = len(value)
                            break
        except Exception as exc:
            print(f"[ensemble] invalid input: {exc}", file=sys.stderr)
            print('{"type":"none"}', flush=True)
            continue
        futures = {n: POOL.submit(ask_backend, n, events, players) for n in NAMES}
        replies = {}
        for n, future in futures.items():
            try: replies[n] = future.result(timeout=4.5)
            except Exception as exc:
                print(f"[ensemble] {n} timed out: {exc}", file=sys.stderr)
                replies[n] = None
        mortal = replies.get("Mortal") or {"type":"none"}
        action = {k:v for k,v in mortal.items() if k != "meta"}
        action["meta"] = {"show": {"title":"Model suggestions · top 1 each",
            "items":[hud_row(n, replies.get(n)) for n in NAMES]}}
        print(json.dumps(action, separators=(",", ":")), flush=True)
        if any(e.get("type") == "end_game" for e in events): break
    for proc in PROCESSES.values():
        if proc is not None and proc.poll() is None:
            try: proc.terminate()
            except Exception: pass

if __name__ == "__main__": main()
