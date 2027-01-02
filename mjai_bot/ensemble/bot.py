"""Four-model MJAI ensemble host for Akagi."""
from __future__ import annotations

import concurrent.futures
import json
import os
import queue
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

NAMES = ("Mortal", "Epsilon-Prism v2", "Mikiri", "PxR")
COMMAND_KEYS = {
    "Mortal": "mortal_command",
    "Epsilon-Prism v2": "epsilon_command",
    "Mikiri": "mikiri_command",
    "PxR": "pxr_command",
}
try:
    config_path = os.environ.get("AKAGI_BOT_CONFIG")
    CONFIG = json.loads(Path(config_path).read_text(encoding="utf-8")) if config_path else {}
except Exception as exc:
    print(f"[ensemble] config error: {exc}", file=sys.stderr)
    CONFIG = {}

POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4)
LOCKS = {name: threading.Lock() for name in NAMES}
PROCESSES: dict[str, subprocess.Popen[str] | None] = {name: None for name in NAMES}
PROCESS_COMMANDS: dict[str, str | None] = {name: None for name in NAMES}

# Mortal may need extra time for its first Python/model initialization.
MORTAL_STARTUP_TIMEOUT_SECONDS = 12.0
# Prism may need extra time for its first JVM/model initialization.
EPSILON_STARTUP_TIMEOUT_SECONDS = 12.0
PXR_STARTUP_TIMEOUT_SECONDS = 300.0
PXR_RESPONSE_TIMEOUT_SECONDS = 30.0
BACKEND_RESPONSE_TIMEOUT_SECONDS = 4.0
ENSEMBLE_RESPONSE_TIMEOUT_SECONDS = 16.0


BOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BOT_DIR / "backends"
MIKIRI_DIR = BOT_DIR / "models" / "mikiri"


def _default_pxr_command() -> str:
    """Find the optional dedicated PxR Conda environment without bundling it."""
    executable = "python.exe" if os.name == "nt" else "python"
    candidates = [
        Path.home() / ".conda" / "envs" / "pxr-mahjong" / executable,
        Path.home() / "miniconda3" / "envs" / "pxr-mahjong" / executable,
        BOT_DIR / "models" / "pxr" / "runtime" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"),
        Path("C:/ProgramData/miniconda3/envs/pxr-mahjong/python.exe"),
    ]
    configured = str(CONFIG.get("pxr_python") or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return subprocess.list2cmdline([str(candidate), str(BOT_DIR / "pxr_adapter.py")])
    python = next((p for p in candidates if p.is_file()), None)
    if python is None:
        return ""
    return subprocess.list2cmdline([str(python), str(BOT_DIR / "pxr_adapter.py")])


def _default_mortal_command(players: int) -> str:
    folder = BACKEND_DIR / f"mortal-{'3p' if players == 3 else '4p'}"
    python = folder / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    script = folder / "bot.py"
    if python.is_file() and script.is_file():
        return subprocess.list2cmdline([str(python), str(script)])
    return ""


def _default_epsilon_command(players: int) -> str:
    runtime = BOT_DIR / "models" / "epsilon" / "runtime"
    jdk_root = runtime / "jdk"
    bundled_java = next(jdk_root.rglob("java.exe" if os.name == "nt" else "java"), None) if jdk_root.is_dir() else None
    java = str(bundled_java) if bundled_java is not None else shutil.which("java")
    mode = "3p" if players == 3 else "4p"
    bridge = runtime / f"epsilon-akagi-bridge-{mode}.jar"
    epsilon = runtime / f"epsilon-prism-{mode}-all.jar"
    if not java or not bridge.is_file() or not epsilon.is_file():
        return ""
    classpath = os.pathsep.join((str(bridge), str(epsilon)))
    main_class = (
        "com.epsilon.reviewer.AkagiMjaiBridge3p"
        if players == 3 else "com.epsilon.reviewer.AkagiMjaiBridge4p"
    )
    command = [java, "-cp", classpath, main_class]
    return subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)


def command_for(name: str, players: int) -> str:
    base = COMMAND_KEYS[name]
    suffix = "3p" if players == 3 else "4p"
    configured = str(CONFIG.get(f"{base}_{suffix}") or CONFIG.get(base, "")).strip()
    if name == "Epsilon-Prism v2":
        if not CONFIG.get("epsilon_local_selfplay", False):
            return ""
        return configured or _default_epsilon_command(players)
    if name == "PxR":
        if players != 4:
            return ""
        return configured or _default_pxr_command()
    if configured:
        return configured
    if name == "Mortal":
        return _default_mortal_command(players)
    if name == "Mikiri":
        return f'"{sys.executable}" "{BOT_DIR / "mikiri_adapter.py"}"'
    return ""


def stop_backend(name: str) -> None:
    proc = PROCESSES[name]
    if proc is not None:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1)
                except Exception:
                    pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
    PROCESSES[name] = None
    PROCESS_COMMANDS[name] = None


def _readline_with_timeout(stream, timeout: float = 4.0) -> str:
    """Read one response without occupying the shared backend worker pool."""
    result: queue.Queue[tuple[bool, object]] = queue.Queue(maxsize=1)

    def read() -> None:
        try:
            result.put((True, stream.readline()))
        except BaseException as exc:
            result.put((False, exc))

    threading.Thread(target=read, name="ensemble-stdout-reader", daemon=True).start()
    try:
        ok, value = result.get(timeout=timeout)
    except queue.Empty as exc:
        raise TimeoutError("backend response timed out") from exc
    if not ok:
        raise value  # type: ignore[misc]
    return str(value)


def _read_json_reply_with_timeout(stream, timeout: float = 4.0) -> dict:
    """Skip non-protocol log lines and return the next JSON object."""
    result: queue.Queue[tuple[bool, object]] = queue.Queue(maxsize=1)

    def read() -> None:
        try:
            while True:
                line = stream.readline()
                if not line:
                    raise EOFError("backend closed stdout")
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    # Some upstream Epsilon release jars log to the original stdout
                    # stream even after System.setOut(System.err).
                    continue
                if isinstance(value, dict):
                    result.put((True, value))
                    return
        except BaseException as exc:
            result.put((False, exc))

    threading.Thread(target=read, name="ensemble-json-reader", daemon=True).start()
    try:
        ok, value = result.get(timeout=timeout)
    except queue.Empty as exc:
        raise TimeoutError("backend response timed out") from exc
    if not ok:
        raise value  # type: ignore[misc]
    return value  # type: ignore[return-value]


def ask_backend(name: str, events: list[dict], players: int) -> dict | None:
    # 4P-only diagnostics. These measurements do not alter backend behavior.
    request_started = time.perf_counter()
    spawn_ms = 0.0
    write_ms = 0.0
    read_ms = 0.0
    new_process = False
    with LOCKS[name]:
        command = command_for(name, players)
        if not command:
            stop_backend(name)
            return None

        proc = PROCESSES[name]
        if proc is not None and proc.poll() is None and PROCESS_COMMANDS[name] != command:
            stop_backend(name)
            proc = None
        if proc is None or proc.poll() is not None:
            try:
                if os.name == "nt":
                    argv = shlex.split(command, posix=False)
                    argv = [
                        arg[1:-1]
                        if len(arg) >= 2 and arg[0] == arg[-1] == '"'
                        else arg
                        for arg in argv
                    ]
                else:
                    argv = shlex.split(command)
                if name != "PxR" and argv and argv[0].lower() in ("python", "python3"):
                    argv[0] = sys.executable
                child_env = None
                child_cwd = None
                if name == "Mortal":
                    # Match the official smoke test's working directory for
                    # auto-discovered Mortal installs. Do not override cwd for
                    # a user-supplied custom command.
                    mode = "3p" if players == 3 else "4p"
                    mortal_folder = BACKEND_DIR / f"mortal-{mode}"
                    has_custom_command = bool(
                        CONFIG.get(f"mortal_command_{mode}") or CONFIG.get("mortal_command")
                    )
                    if not has_custom_command and mortal_folder.is_dir():
                        child_cwd = str(mortal_folder)
                if name == "Epsilon-Prism v2":
                    child_env = os.environ.copy()
                    config_path = child_env.get("AKAGI_BOT_CONFIG")
                    if config_path:
                        child_env["AKAGI_BOT_CONFIG"] = str(Path(config_path).resolve())
                    child_env.setdefault("PYTORCH_VERSION", "2.11.0")
                    child_env.setdefault("PYTORCH_FLAVOR", "cpu")
                    child_cwd = str(BOT_DIR)
                spawn_started = time.perf_counter()
                proc = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=None,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    cwd=child_cwd,
                    env=child_env,
                )
                spawn_ms = (time.perf_counter() - spawn_started) * 1000
                PROCESSES[name] = proc
                PROCESS_COMMANDS[name] = command
                new_process = True
            except Exception as exc:
                if players == 4:
                    elapsed = (time.perf_counter() - request_started) * 1000
                    print(
                        f"[ensemble-timing] model={name} result=spawn_failed "
                        f"spawn_ms={spawn_ms:.1f} total_ms={elapsed:.1f}",
                        file=sys.stderr, flush=True,
                    )
                print(f"[ensemble] start {name}: {exc}", file=sys.stderr)
                PROCESSES[name] = None
                PROCESS_COMMANDS[name] = None
                return None

        try:
            if proc.stdin is None or proc.stdout is None:
                raise RuntimeError("backend pipes are unavailable")
            write_started = time.perf_counter()
            proc.stdin.write(json.dumps(events, separators=(",", ":")) + "\n")
            proc.stdin.flush()
            write_ms = (time.perf_counter() - write_started) * 1000
            timeout = (
                MORTAL_STARTUP_TIMEOUT_SECONDS
                if name == "Mortal" and new_process
                else EPSILON_STARTUP_TIMEOUT_SECONDS
                if name == "Epsilon-Prism v2" and new_process
                else PXR_STARTUP_TIMEOUT_SECONDS
                if name == "PxR" and new_process
                else PXR_RESPONSE_TIMEOUT_SECONDS
                if name == "PxR"
                else BACKEND_RESPONSE_TIMEOUT_SECONDS
            )
            read_started = time.perf_counter()
            response = _read_json_reply_with_timeout(
                proc.stdout,
                timeout=timeout,
            )
            read_ms = (time.perf_counter() - read_started) * 1000
            if players == 4:
                total_ms = (time.perf_counter() - request_started) * 1000
                print(
                    f"[ensemble-timing] model={name} new_process={str(new_process).lower()} "
                    f"spawn_ms={spawn_ms:.1f} write_ms={write_ms:.1f} "
                    f"wait_first_reply_ms={read_ms:.1f} total_ms={total_ms:.1f} "
                    f"timeout_s={timeout:.1f}",
                    file=sys.stderr, flush=True,
                )
            if name == "Epsilon-Prism v2" and new_process:
                print(
                    f"[ensemble] Prism first response received "
                    f"(timeout={timeout:.1f}s)",
                    file=sys.stderr,
                )
            return response
        except Exception as exc:
            if players == 4:
                total_ms = (time.perf_counter() - request_started) * 1000
                print(
                    f"[ensemble-timing] model={name} new_process={str(new_process).lower()} "
                    f"spawn_ms={spawn_ms:.1f} write_ms={write_ms:.1f} "
                    f"wait_first_reply_ms={read_ms:.1f} total_ms={total_ms:.1f} "
                    f"result=error:{type(exc).__name__}",
                    file=sys.stderr, flush=True,
                )
            print(f"[ensemble] {name}: {exc}", file=sys.stderr)
            stop_backend(name)
            return None


def _translate_hud_action(text: str) -> str:
    """Translate action wording for display without changing MJAI data."""
    raw = str(text or "").strip()
    if not raw:
        return raw

    normalized = raw.casefold().replace("_", " ").strip()
    exact = {
        "chi": "\u5403", "pon": "\u78b0",
        "kan": "\u6760", "daiminkan": "\u6760",
        "ankan": "\u6760", "kakan": "\u6760", "kan select": "\u6760",
        "hora": "\u8363\u548c", "ron": "\u8363\u548c",
        "tsumo": "\u81ea\u6478",
        "ryukyoku": "\u6d41\u5c40",
        "reach": "\u7acb\u76f4", "riichi": "\u7acb\u76f4",
        "skip": "\u8df3\u8fc7", "pass": "\u8df3\u8fc7",
        "pass / no action": "\u8df3\u8fc7",
        "nukidora": "\u62d4\u5317",
    }
    if normalized in exact:
        return exact[normalized]

    for prefix in ("discard ", "dahai "):
        if normalized.startswith(prefix):
            tile = raw[len(prefix):].strip()
            return f"\u6253\u51fa {tile}" if tile else "\u6253\u51fa"

    for prefix in ("riichi", "reach"):
        if normalized.startswith(prefix):
            remainder = raw[len(prefix):].strip()
            lowered = remainder.casefold()
            for discard_prefix in ("\u8def discard ", "discard ", "dahai "):
                if lowered.startswith(discard_prefix):
                    tile = remainder[len(discard_prefix):].strip()
                    return f"\u7acb\u76f4\uff08\u6253\u51fa {tile}\uff09" if tile else "\u7acb\u76f4"
            return "\u7acb\u76f4"

    return raw


def hud_row(name: str, response: dict | None) -> dict:
    if not response:
        return {
            "label": {"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name),
            "value": "Unavailable",
            "note": (
                (
                    "Epsilon runtime is currently supported on Windows x64 only"
                    if sys.platform != "win32"
                    else (
                        "Bridge unavailable; run install_epsilon.py"
                        if CONFIG.get("epsilon_local_selfplay", False)
                        else "Enable local self-play analysis in bot settings"
                    )
                )
                if name == "Epsilon-Prism v2"
                else (
                    "Configure pxr_python or install pxr-mahjong in the pxr-mahjong Conda environment"
                    if name == "PxR"
                    else "Backend not configured or no response"
                )
            ),
        }
    action = {key: value for key, value in response.items() if key not in ("meta", "debug")}
    kind = action.get("type", "none")
    fallback = (
        f"\u6253\u51fa {action.get('pai')}" if kind == "dahai" else
        f"\u7acb\u76f4\uff08\u6253\u51fa {action.get('pai')}\uff09" if kind == "reach_dahai" else
        "\u8df3\u8fc7" if kind == "none" else
        _translate_hud_action(kind.replace("_", " ").title())
    )
    show = (response.get("meta") or {}).get("show") or {}
    items = show.get("items") or []
    if kind == "none" and not items:
        return {
            "label": {"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name),
            "value": "\u2014",
            "note": "No recommendation for this event",
        }
    first = items[0] if items and isinstance(items[0], dict) else {}
    raw_label = str(first.get("label") or "")
    row_type = first.get("type") or kind
    if not row_type or row_type == "none":
        label_key = raw_label.strip().lower()
        if label_key.startswith("dahai "):
            row_type = "dahai"
        elif label_key.startswith("reach"):
            row_type = "reach_dahai"
        elif label_key.startswith("chi"):
            row_type = "chi"
        elif label_key == "pon":
            row_type = "pon"
        elif label_key in ("daiminkan", "ankan", "kakan"):
            row_type = label_key
        elif label_key in ("ron", "tsumo", "hora"):
            row_type = "hora"
    row = {
        "label": _translate_hud_action(raw_label or fallback),
        "value": first.get("value") or kind,
        "note": _translate_hud_action(first.get("note") or ""),
        "models": [{"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name)],
        "type": row_type,
    }
    if first.get("tiles"):
        row["tiles"] = first["tiles"]
    if first.get("pais"):
        row["pais"] = first["pais"]
    elif first.get("pai"):
        row["pais"] = [first["pai"]]
    elif action.get("pai"):
        row["pais"] = [action["pai"]]
    if first.get("target") is not None:
        row["target"] = first["target"]
    return row


def _suggestion_key(row: dict) -> tuple:
    """Stable identity for a top-1 action, independent of model-specific wording."""
    kind = str(row.get("type") or "").lower()
    tiles = row.get("pais") or ([row["pai"]] if row.get("pai") else [])
    if isinstance(tiles, str):
        tiles = [tiles]
    normalized_tiles = tuple(sorted(str(tile) for tile in tiles))
    target = row.get("target")
    if kind or normalized_tiles or target is not None:
        return kind, normalized_tiles, target
    # Some backends expose only a human-readable top-1 label.
    note = unicodedata.normalize("NFKC", str(row.get("note") or "")).casefold()
    return ("label", " ".join(note.split()))


def merge_hud_rows(rows: list[dict]) -> list[dict]:
    """Merge identical top-1 recommendations and rank by model agreement."""
    merged: list[dict] = []
    positions: dict[tuple, int] = {}

    for row in rows:
        # Unavailable/no-recommendation rows are informational, not votes.
        if not row.get("models"):
            merged.append(dict(row))
            continue

        key = _suggestion_key(row)
        if key in positions:
            current = merged[positions[key]]
            current.setdefault("models", []).extend(row.get("models", []))
            if current.get("value") in (None, "", "Top 1") and row.get("value"):
                current["value"] = row["value"]
        else:
            positions[key] = len(merged)
            merged.append(dict(row))

    # Rank by model agreement; break ties in PxR > Prism > Miai > Mortal order.
    priority = {"PxR": 0, "Prism": 1, "Miai": 2, "Mortal": 3}
    merged.sort(
        key=lambda item: (
            -len(item.get("models", [])),
            min(
                (priority.get(model, 4) for model in item.get("models", [])),
                default=4,
            ),
        )
    )
    return merged


def player_count(events: list[dict], current: int) -> int:
    players = current
    for event in events:
        kind = event.get("type")
        if kind == "start_game" and isinstance(event.get("names"), list):
            count = len(event["names"])
            if count in (3, 4):
                players = count
        elif kind == "start_kyoku":
            for field in ("scores", "tehais"):
                value = event.get(field)
                if isinstance(value, list) and len(value) in (3, 4):
                    players = len(value)
                    break
    return players


CONSENSUS_PRIORITY = {"PxR": 0, "Prism": 1, "Miai": 2, "Mortal": 3}


def new_consensus_state() -> dict:
    models = ("Mortal", "Prism", "Miai", "PxR")
    return {
        "stats": {
            model: {"match": 0, "total": 0}
            for model in models
        },
        "low_stats": {
            model: {"match": 0, "total": 0}
            for model in models
        },
    }

def choose_consensus(model_rows: list[dict], state: dict) -> tuple[dict | None, tuple | None]:
    groups = {}
    for row in model_rows:
        models = row.get("models") or []
        if not models:
            continue
        key = _suggestion_key(row)
        group = groups.setdefault(key, {"row": row, "models": []})
        group["models"].extend(models)

    if not groups:
        return None, None

    ranked = sorted(
        groups.items(),
        key=lambda item: (
            -len(item[1]["models"]),
            min((CONSENSUS_PRIORITY.get(m, 9) for m in item[1]["models"]), default=9),
        ),
    )
    best_key, best_group = ranked[0]

    if len(ranked) == 1 or len(best_group["models"]) - len(ranked[1][1]["models"]) >= 2:
        return dict(best_group["row"]), best_key

    stats = state["stats"]

    def score(group):
        rates = []
        for model in group["models"]:
            record = stats.setdefault(model, {"match": 0, "total": 0})
            rate = (record["match"] + 1) / (record["total"] + 2)
            rates.append(rate)
        average_rate = sum(rates) / len(rates) if rates else 1.0
        priority = min(
            (CONSENSUS_PRIORITY.get(m, 9) for m in group["models"]),
            default=9,
        )
        return average_rate, priority

    selected_key, selected_group = min(ranked, key=lambda item: score(item[1]))
    return dict(selected_group["row"]), selected_key


def update_consensus_stats(model_rows: list[dict], selected_key: tuple | None, state: dict) -> None:
    for row in model_rows:
        for model in row.get("models") or []:
            record = state["stats"].setdefault(model, {"match": 0, "total": 0})
            record["total"] += 1
            if selected_key is not None and _suggestion_key(row) == selected_key:
                record["match"] += 1


def consensus_display(state: dict, players: int = 4) -> list[dict]:
    result = []
    for model in ("Mortal", "Prism", "Miai", "PxR"):
        if model == "PxR" and players == 3:
            continue
        record = state["stats"].setdefault(model, {"match": 0, "total": 0})
        match, total = record["match"], record["total"]
        result.append({
            "model": model,
            "match": match,
            "total": total,
            "value": f"{round(match * 100 / total)}% ({match}/{total})" if total else "\u2014",
        })
    return result


def _smoothed_rate(record: dict) -> float:
    return (record["match"] + 1) / (record["total"] + 2)


def _low_consistency_metrics(stats: dict, models: tuple[str, ...]) -> tuple[float, float]:
    rates = [
        _smoothed_rate(stats.setdefault(model, {"match": 0, "total": 0}))
        for model in models
    ]
    if not rates:
        return 1.0, 0.0
    return sum(rates) / len(rates), max(rates) - min(rates)


def choose_low_consistency(
    model_rows: list[dict], state: dict
) -> tuple[dict | None, tuple | None]:
    """Prefer candidates that reduce the number and degree of per-model rates
    at or above 80%, while balancing rates and favoring shared recommendations.
    """
    groups = {}
    for row in model_rows:
        models = row.get("models") or []
        if not models:
            continue
        key = _suggestion_key(row)
        group = groups.setdefault(key, {"row": row, "models": []})
        group["models"].extend(models)

    if not groups:
        return None, None

    stats = state["low_stats"]
    all_models = ("Mortal", "Prism", "Miai", "PxR")
    active_models = tuple(
        model for model in all_models
        if any(model in (row.get("models") or []) for row in model_rows)
    )

    def score(item):
        key, group = item
        selected_models = set(group["models"])
        projected = {
            model: dict(stats.setdefault(model, {"match": 0, "total": 0}))
            for model in all_models
        }

        for model in active_models:
            record = projected[model]
            record["total"] += 1
            if model in selected_models:
                record["match"] += 1

        rates = {
            model: _smoothed_rate(projected[model])
            for model in all_models
        }
        overages = [max(0.0, rate - 0.80) for rate in rates.values()]
        over_count = sum(rate >= 0.80 for rate in rates.values())
        max_over = max(overages, default=0.0)
        total_over = sum(overages)
        spread = max(rates.values()) - min(rates.values())

        priority = min(
            (CONSENSUS_PRIORITY.get(model, 9) for model in selected_models),
            default=9,
        )

        return (
            over_count,
            max_over,
            total_over,
            spread,
            -len(selected_models),
            priority,
        )

    selected_key, selected_group = min(groups.items(), key=score)
    return dict(selected_group["row"]), selected_key
def update_low_consistency_stats(
    model_rows: list[dict], selected_key: tuple | None, state: dict
) -> None:
    for row in model_rows:
        for model in row.get("models") or []:
            record = state["low_stats"].setdefault(
                model, {"match": 0, "total": 0}
            )
            record["total"] += 1
            if selected_key is not None and _suggestion_key(row) == selected_key:
                record["match"] += 1


def low_consistency_display(state: dict, players: int = 4) -> dict:
    models = ("Mortal", "Prism", "Miai", "PxR")
    if players == 3:
        models = tuple(model for model in models if model != "PxR")
    stats = state["low_stats"]
    rows = []
    for model in models:
        record = stats.setdefault(model, {"match": 0, "total": 0})
        match, total = record["match"], record["total"]
        rows.append({
            "model": model,
            "match": match,
            "total": total,
            "value": (
                f"{round(match * 100 / total)}% ({match}/{total})"
                if total else "?"
            ),
        })
    overall, spread = _low_consistency_metrics(stats, models)
    return {
        "models": rows,
        "overall": f"{round(overall * 100)}%",
        "spread": f"{round(spread * 100)}%",
        "target": "80%",
    }


def _actual_action(event: dict, actor_id: int | None, reach_pending: bool):
    """Return the normalized action actually performed by our own seat."""
    if actor_id is None or event.get("actor") != actor_id:
        return None

    kind = event.get("type")
    if kind == "reach":
        return None

    if kind == "dahai":
        return {
            "type": "reach_dahai" if reach_pending else "dahai",
            "pais": [str(event.get("pai"))] if event.get("pai") else [],
            "target": None,
        }

    if kind in ("chi", "pon", "daiminkan", "kakan"):
        tiles = ([event["pai"]] if event.get("pai") else []) + list(event.get("consumed") or [])
        return {
            "type": kind,
            "pais": sorted(str(tile) for tile in tiles),
            "target": event.get("target"),
        }

    if kind == "ankan":
        return {
            "type": kind,
            "pais": sorted(str(tile) for tile in (event.get("consumed") or [])),
            "target": None,
        }

    if kind == "hora":
        return {"type": "hora", "pais": [], "target": event.get("target")}

    return None


def _row_action_tiles(row: dict) -> list[str]:
    tiles = row.get("pais") or row.get("tiles") or (
        [row["pai"]] if row.get("pai") else []
    )
    if isinstance(tiles, str):
        tiles = [tiles]
    return sorted(str(tile) for tile in tiles)


def _matches_actual_action(row: dict, actual: dict) -> bool | None:
    """Return True/False when comparable, or None when data is insufficient."""
    kind = str(row.get("type") or "").lower()
    label = str(row.get("label") or "").strip().lower()

    if not kind or kind == "none":
        if label.startswith("dahai "):
            kind = "dahai"
        elif label.startswith("reach"):
            kind = "reach_dahai"
        elif label.startswith("chi"):
            kind = "chi"
        elif label == "pon":
            kind = "pon"
        elif label == "daiminkan":
            kind = "daiminkan"
        elif label == "ankan":
            kind = "ankan"
        elif label == "kakan":
            kind = "kakan"
        elif label == "ron" or label == "tsumo" or label == "hora":
            kind = "hora"

    aliases = {
        "discard": "dahai",
        "riichi_dahai": "reach_dahai",
        "riichi": "reach_dahai",
    }
    kind = aliases.get(kind, kind)
    actual_kind = actual["type"]

    if kind not in {
        "dahai", "reach_dahai", "chi", "pon",
        "daiminkan", "ankan", "kakan", "hora",
    }:
        return None
    if kind != actual_kind:
        return False

    # Hora is identified by action type and target, not by a single winning tile.
    if kind != "hora":
        tiles = _row_action_tiles(row)
        expected_count = {
            "dahai": 1,
            "reach_dahai": 1,
            "chi": 3,
            "pon": 3,
            "daiminkan": 4,
            "ankan": 4,
            "kakan": 4,
        }[kind]
        if len(tiles) != expected_count:
            return None
        if tiles != actual["pais"]:
            return False

    target = row.get("target")
    actual_target = actual.get("target")
    if target is not None and actual_target is not None:
        try:
            if int(target) != int(actual_target):
                return False
        except (TypeError, ValueError):
            if str(target) != str(actual_target):
                return False
    elif target is not None or actual_target is not None:
        return None
    return True

def update_actual_action_stats(
    model_rows: list[dict], actual: dict, state: dict
) -> None:
    """Update each available model once against the user's confirmed action."""
    seen = set()
    for row in model_rows:
        matched = _matches_actual_action(row, actual)
        if matched is None:
            continue
        for model in row.get("models") or []:
            if model in seen:
                continue
            seen.add(model)
            for bucket in ("stats", "low_stats"):
                record = state[bucket].setdefault(
                    model, {"match": 0, "total": 0}
                )
                record["total"] += 1
                if matched:
                    record["match"] += 1


def analysis_reply(
    replies: dict[str, dict | None],
    players: int = 4,
    consensus_state: dict | None = None,
) -> dict:
    """Build a HUD-only response; never return a model action to Akagi."""
    state = consensus_state if consensus_state is not None else new_consensus_state()
    names = (name for name in NAMES if not (name == "PxR" and players == 3))
    model_rows = [hud_row(name, replies.get(name)) for name in names]

    algorithm, selected_key = choose_consensus(model_rows, state)
    low_algorithm, low_selected_key = choose_low_consistency(model_rows, state)

    if low_algorithm is not None:
        low_algorithm["value"] = "低一致率推荐"
        low_algorithm["note"] = (
            (low_algorithm.get("note", "") + " ? " if low_algorithm.get("note") else "")
            + "优先降低四模型总体一致率并兼顾均衡"
        )

    if algorithm is not None:
        algorithm["value"] = "算法推荐"
        algorithm["note"] = (
            (algorithm.get("note", "") + " \u00b7 " if algorithm.get("note") else "")
            + "分歧时参考历史一致率"
        )

    return {
        "type": "none",
        "meta": {
            "show": {
                "title": "模型推荐 · 相同 Top-1 已合并",
                "items": merge_hud_rows(model_rows),
                "algorithm": algorithm,
                "consistency": consensus_display(state, players),
                "low_algorithm": low_algorithm,
                "low_consistency": low_consistency_display(state, players),
            }
        },
    }


def main() -> None:
    players = 4
    consensus_state = new_consensus_state()
    try:
        actor_id = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("AKAGI_PLAYER_ID", ""))
    except (TypeError, ValueError):
        actor_id = None
    pending_model_rows = None
    reach_pending = False
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                events = json.loads(line)
                if not isinstance(events, list):
                    raise ValueError("expected event array")
                players = player_count(events, players)
                for event in events:
                    kind = event.get("type")

                    if kind == "start_game":
                        if event.get("id") is not None:
                            actor_id = event["id"]
                        consensus_state = new_consensus_state()
                        pending_model_rows = None
                        reach_pending = False
                        continue

                    if kind == "start_kyoku":
                        pending_model_rows = None
                        reach_pending = False
                        continue

                    if kind == "end_game":
                        pending_model_rows = None
                        reach_pending = False
                        continue

                    if kind == "reach" and event.get("actor") == actor_id:
                        reach_pending = True
                        continue

                    actual = _actual_action(event, actor_id, reach_pending)
                    if actual is not None:
                        if pending_model_rows:
                            update_actual_action_stats(
                                pending_model_rows, actual, consensus_state
                            )
                            pending_model_rows = None
                        reach_pending = False
            except Exception as exc:
                print(f"[ensemble] invalid input: {exc}", file=sys.stderr)
                print('{"type":"none"}', flush=True)
                continue

            futures = {
                name: POOL.submit(ask_backend, name, events, players)
                for name in NAMES
            }
            replies = {}
            done, not_done = concurrent.futures.wait(
                futures.values(),
                timeout=ENSEMBLE_RESPONSE_TIMEOUT_SECONDS,
            )

            for name, future in futures.items():
                if future not in done:
                    print(
                        f"[ensemble] {name} timed out after "
                        f"{ENSEMBLE_RESPONSE_TIMEOUT_SECONDS:.1f}s",
                        file=sys.stderr,
                    )
                    replies[name] = None
                    continue

                try:
                    replies[name] = future.result()
                except Exception as exc:
                    print(f"[ensemble] {name} failed: {exc}", file=sys.stderr)
                    replies[name] = None

            response = analysis_reply(replies, players, consensus_state)
            pending_model_rows = [
                hud_row(name, replies.get(name))
                for name in NAMES
                if not (name == "PxR" and players == 3)
            ]
            pending_model_rows = [
                row for row in pending_model_rows if row.get("models")
            ]
            print(json.dumps(response, separators=(",", ":")), flush=True)
            if any(event.get("type") == "end_game" for event in events):
                break
    finally:
        for name in NAMES:
            with LOCKS[name]:
                stop_backend(name)


if __name__ == "__main__":
    main()
