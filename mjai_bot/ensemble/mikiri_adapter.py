"""Translate Akagi batched MJAI into Mikiri's live analysis CLI."""
from __future__ import annotations
import json, os, re, shutil, subprocess, sys
from pathlib import Path

def load_config():
    p = os.environ.get("AKAGI_BOT_CONFIG")
    return json.loads(Path(p).read_text(encoding="utf-8")) if p else {}


def sanitize_json_value(value):
    """Replace isolated UTF-16 surrogate code points before sending JSON to Mikiri."""
    if isinstance(value, str):
        return "".join(
            "\ufffd" if 0xD800 <= ord(char) <= 0xDFFF else char
            for char in value
        )
    if isinstance(value, list):
        return [sanitize_json_value(item) for item in value]
    if isinstance(value, dict):
        return {
            sanitize_json_value(key): sanitize_json_value(item)
            for key, item in value.items()
        }
    return value

def _candidate_show_row(candidate, fallback_type="none"):
    if not isinstance(candidate, dict):
        return None
    prob = candidate.get("prob")
    value = f"{float(prob) * 100:.1f}%" if prob is not None else "Top"
    mjai = candidate.get("mjai") or {}
    if not isinstance(mjai, dict):
        mjai = {}
    candidate_label = str(candidate.get("label") or "Candidate")
    candidate_label = re.sub(r"\b(?:tedashi|tsumogiri)\b", "", candidate_label, flags=re.IGNORECASE)
    candidate_label = re.sub(r"\(\s*\)|\[\s*\]", "", candidate_label)
    candidate_label = " ".join(candidate_label.split()).strip(" -:;,")

    is_pass = (
        mjai.get("type") == "none"
        and candidate_label.strip().casefold() in {"pass", "skip"}
    )
    row = {
        "label": "Skip" if is_pass else "Miai",
        "models": ["Miai"],
        "value": value,
        "note": "" if is_pass else candidate_label,
        "type": mjai.get("type") or fallback_type or "none",
    }
    pai = mjai.get("pai")
    consumed = mjai.get("consumed") or []
    if not isinstance(consumed, (list, tuple)):
        consumed = []
    if pai or consumed:
        row["pais"] = ([pai] if pai else []) + list(consumed)
    if consumed:
        row["consumed"] = list(consumed)
    if mjai.get("target") is not None:
        row["target"] = mjai["target"]
    return row


def to_backend_reply(result):
    # A missing decision is not a recommendation.
    if not result.get("acted") or not result.get("reply"):
        return {"type": "none"}

    reply = dict(result["reply"])
    candidates = result.get("top_k") or []
    if isinstance(candidates, list):
        candidates = [
            candidate for candidate in candidates[:3]
            if isinstance(candidate, dict) and (
                not isinstance(candidate.get("prob"), (int, float))
                or candidate["prob"] >= 0.05
            )
        ]

    if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):
        rows = [
            row for row in (
                _candidate_show_row(candidate, reply.get("type", "none"))
                for candidate in candidates[:3]
            )
            if row is not None
        ]
        if rows:
            reply["meta"] = {
                "show": {
                    "title": "Miai Top 3",
                    "items": rows,
                },
                # Retain Top-2 as internal evidence for existing backend logic.
                "top2": rows[1] if len(rows) > 1 else None,
            }

    return reply

def has_hud_recommendation(reply):
    """Keep HUD-only recommendations even when the MJAI action is none."""
    meta = reply.get("meta") or {}
    show = meta.get("show") or {}
    items = show.get("items") or []
    return bool(items)


def read_cli_reply(stream):
    """Read the next MJAI JSON object, ignoring non-protocol CLI output."""
    while True:
        line = stream.readline()
        if not line:
            raise RuntimeError("Mikiri CLI exited without a reply")
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            print(f"[mikiri-adapter] ignored CLI output: {line.rstrip()}", file=sys.stderr)
            continue
        # In --analyze mode Mikiri emits a SessionStepResult (acted/reply/top_k),
        # not a bare MJAI event. Accept both that payload and direct MJAI replies;
        # otherwise a valid analysis result is skipped and the reader waits for EOF.
        if isinstance(value, dict) and (
            isinstance(value.get("type"), str)
            or (
                isinstance(value.get("acted"), bool)
                and ("reply" in value or "top_k" in value)
            )
        ):
            return value
        print(f"[mikiri-adapter] ignored non-protocol CLI output: {line.rstrip()}", file=sys.stderr)


def select_model(players, bot_id, model3, model4, model4_h):
    selected_bot_id = "B" if players == 3 and bot_id == "H" else bot_id
    model = model3 if players == 3 else (model4_h if bot_id == "H" else model4)
    return model, selected_bot_id


def main():
    try:
        cfg = load_config()
    except Exception as exc:
        print(f"[mikiri-adapter] config: {exc}", file=sys.stderr)
        cfg = {}
    root = Path(__file__).resolve().parent
    runtime = root / "models" / "mikiri" / "runtime"
    model_dir = root / "models" / "mikiri" / "models"
    executable = "mikiri-cli.exe" if os.name == "nt" else "mikiri-cli"
    cli_candidates = list(runtime.rglob(executable)) if runtime.exists() else []
    cli = str(cfg.get("mikiri_cli") or (cli_candidates[0] if cli_candidates else "")).strip()
    model4 = str(cfg.get("mikiri_model_4p") or (model_dir / "riichi-4p-2613.safetensors")).strip()
    model4_h = str(cfg.get("mikiri_model_4p_h") or (model_dir / "riichi-4p-H-2613.safetensors")).strip()
    model3 = str(cfg.get("mikiri_model_3p") or (model_dir / "riichi-3p-2613.safetensors")).strip()
    bot_id = str(cfg.get("mikiri_bot_id", "B")).strip().upper() or "B"
    if bot_id not in {"A", "B", "C", "H"}:
        print(f"[mikiri-adapter] invalid bot profile {bot_id!r}; using B", file=sys.stderr)
        bot_id = "B"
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
                proc.wait(timeout=1)
            except Exception:
                try: proc.kill()
                except Exception: pass
        proc = None
        current_seat = None
        current_model = None

    def start(seat, players):
        nonlocal proc, current_seat, current_model
        model, selected_bot_id = select_model(players, bot_id, model3, model4, model4_h)
        cli_path = Path(cli).expanduser()
        cli_executable = str(cli_path.resolve()) if cli_path.is_file() else shutil.which(cli)
        model_path = Path(model).expanduser()
        if not cli_executable:
            raise RuntimeError(
                f"Mikiri CLI not found: {cli}. Run install_all.py or configure mikiri_cli."
            )
        if not model_path.is_file():
            raise RuntimeError(
                f"Mikiri {players}-player model not found: {model_path}. "
                "Run install_all.py or configure the matching model path."
            )
        model = str(model_path.resolve())
        if proc is not None and proc.poll() is None and current_seat == seat and current_model == model:
            return
        stop()
        proc = subprocess.Popen(
            [cli_executable, "--model", model, "--seat", str(seat), "--bot", selected_bot_id,
             "--analyze", "--top-k", "3"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        current_seat, current_model = seat, model

    def send_event(event):
        if proc is None:
            return {"type": "none"}
        safe_event = sanitize_json_value(event)
        proc.stdin.write(json.dumps(safe_event, separators=(",", ":")) + "\n")
        proc.stdin.flush()
        return to_backend_reply(read_cli_reply(proc.stdout))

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
                    send_event(pending_start)
                    pending_start = None
                if proc is None:
                    continue
                reply = send_event(event)
                if reply.get("type") != "none" or has_hud_recommendation(reply):
                    answer = reply
                if kind == "end_game":
                    stop()
                    pending_start = None
            print(json.dumps(answer, separators=(",", ":")), flush=True)
        except Exception as exc:
            exit_code = proc.poll() if proc is not None else None
            print(f"[mikiri-adapter] {type(exc).__name__}: {exc}; Mikiri CLI exit code={exit_code}", file=sys.stderr)
            import traceback
            traceback.print_exc(file=sys.stderr)
            stop()
            pending_start = None
            print('{"type":"none"}', flush=True)
    stop()

if __name__ == "__main__":
    main()
