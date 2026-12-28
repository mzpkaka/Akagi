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
    with LOCKS[name]:
        command = command_for(name, players)
        if not command:
            stop_backend(name)
            return None

        proc = PROCESSES[name]
        if proc is not None and proc.poll() is None and PROCESS_COMMANDS[name] != command:
            stop_backend(name)
            proc = None
        new_process = False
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
                PROCESSES[name] = proc
                PROCESS_COMMANDS[name] = command
                new_process = True
            except Exception as exc:
                print(f"[ensemble] start {name}: {exc}", file=sys.stderr)
                PROCESSES[name] = None
                PROCESS_COMMANDS[name] = None
                return None

        try:
            if proc.stdin is None or proc.stdout is None:
                raise RuntimeError("backend pipes are unavailable")
            proc.stdin.write(json.dumps(events, separators=(",", ":")) + "\n")
            proc.stdin.flush()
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
            response = _read_json_reply_with_timeout(
                proc.stdout,
                timeout=timeout,
            )
            if name == "Epsilon-Prism v2" and new_process:
                print(
                    f"[ensemble] Prism first response received "
                    f"(timeout={timeout:.1f}s)",
                    file=sys.stderr,
                )
            return response
        except Exception as exc:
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
    row = {
        "label": _translate_hud_action(first.get("label") or fallback),
        "value": first.get("value") or kind,
        "note": _translate_hud_action(first.get("note") or ""),
        "models": [{"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name)],
        "type": first.get("type") or kind,
    }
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


def analysis_reply(replies: dict[str, dict | None], players: int = 4) -> dict:
    """Build a HUD-only response; never return a model action to Akagi."""
    names = (name for name in NAMES if not (name == "PxR" and players == 3))
    model_rows = [hud_row(name, replies.get(name)) for name in names]
    return {
        "type": "none",
        "meta": {
            "show": {
                "title": "Model suggestions · matching top-1 merged",
                "items": merge_hud_rows(model_rows),
            }
        },
    }


def main() -> None:
    players = 4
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

            print(json.dumps(analysis_reply(replies, players), separators=(",", ":")), flush=True)
            if any(event.get("type") == "end_game" for event in events):
                break
    finally:
        for name in NAMES:
            with LOCKS[name]:
                stop_backend(name)


if __name__ == "__main__":
    main()
