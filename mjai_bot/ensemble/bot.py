"""Four-model MJAI ensemble host for Akagi."""
from __future__ import annotations

import concurrent.futures
import json
import os
import queue
import re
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
ENABLE_KEYS = {
    "Mortal": "enable_mortal",
    "Epsilon-Prism v2": "enable_prism",
    "Mikiri": "enable_miai",
    "PxR": "enable_pxr",
}
ENABLE_DEFAULTS = {
    "Mortal": True,
    "Epsilon-Prism v2": True,
    "Mikiri": True,
    "PxR": True,
}

def model_enabled(name: str) -> bool:
    return bool(CONFIG.get(ENABLE_KEYS[name], ENABLE_DEFAULTS[name]))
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
# Successful/in-flight 4P event batches, kept independently per backend.
BACKEND_HISTORY: dict[str, list[list[dict]]] = {name: [] for name in NAMES}
# Per-model 4P restart backoff after spawn or response failures.
BACKEND_FAILURES: dict[str, int] = {name: 0 for name in NAMES}
BACKEND_RETRY_AFTER: dict[str, float] = {name: 0.0 for name in NAMES}
GAME_ACTIVE = False
GAME_PLAYERS = 4
WATCH_IN_FLIGHT: set[str] = set()
WATCH_LOCK = threading.Lock()
WATCH_STOP = threading.Event()
NOTIFY_PREFIX = "@@AKAGI_NOTIFY@@ "


def notify_model(name: str, status: str, detail: str = "") -> None:
    labels = {
        "Mortal": "Mortal",
        "Epsilon-Prism v2": "Prism",
        "Mikiri": "Miai",
        "PxR": "PxR",
    }
    messages = {
        "restarting": ("info", "\u6b63\u5728\u6062\u590d"),
        "ready": ("success", "\u5df2\u6062\u590d"),
        "failed": ("error", "\u6062\u590d\u5931\u8d25"),
        "waiting": ("warn", "\u7b49\u5f85\u91cd\u8bd5"),
    }
    level, text = messages.get(status, ("info", status))
    payload = {
        "level": level,
        "title": f"{labels.get(name, name)} \u00b7 {text}",
        "body": detail or None,
        "sticky": True,
        "id": f"ensemble-model-{labels.get(name, name)}",
    }
    print(NOTIFY_PREFIX + json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
          file=sys.stderr, flush=True)


def _recover_model(name: str) -> None:
    try:
        notify_model(name, "restarting")
        result = ask_backend(name, None, 4)
        if result is not None:
            notify_model(name, "ready", "\u5386\u53f2\u4e8b\u4ef6\u5df2\u5b8c\u6574\u56de\u653e")
        else:
            notify_model(name, "waiting", "\u6062\u590d\u672a\u5b8c\u6210\uff0c\u5c06\u6309\u9000\u907f\u7b56\u7565\u91cd\u8bd5")
    except Exception as exc:
        notify_model(name, "failed", str(exc))
    finally:
        with WATCH_LOCK:
            WATCH_IN_FLIGHT.discard(name)


def _model_watchdog() -> None:
    while not WATCH_STOP.is_set():
        if GAME_ACTIVE and GAME_PLAYERS == 4:
            for name in NAMES:
                if not model_enabled(name) or not command_for(name, 4):
                    continue
                proc = PROCESSES[name]
                if proc is not None and proc.poll() is None:
                    continue
                if time.monotonic() < BACKEND_RETRY_AFTER[name]:
                    continue
                with WATCH_LOCK:
                    if name in WATCH_IN_FLIGHT:
                        continue
                    WATCH_IN_FLIGHT.add(name)
                threading.Thread(
                    target=_recover_model,
                    args=(name,),
                    name=f"ensemble-recover-{name}",
                    daemon=True,
                ).start()
        WATCH_STOP.wait(1.0)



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

    if players == 3:
        # Keep the existing 3P v2 runtime untouched.
        bridge = runtime / "epsilon-akagi-bridge-3p.jar"
        epsilon = runtime / "epsilon-prism-3p-all.jar"
        main_class = "com.epsilon.reviewer.AkagiMjaiBridge3p"
    else:
        # 4P uses the isolated official v4 runtime and bridge.
        bridge = runtime / "epsilon-akagi-bridge-4p-v4.jar"
        epsilon = runtime / "epsilon-prism-v4.0-all.jar"
        main_class = "com.epsilon.reviewer.AkagiMjaiBridge4pV4"

    if not java or not bridge.is_file() or not epsilon.is_file():
        return ""
    classpath = os.pathsep.join((str(bridge), str(epsilon)))
    command = [java, "-cp", classpath, main_class]
    return subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)


def command_for(name: str, players: int) -> str:
    if not model_enabled(name):
        return ""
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


def ask_backend(name: str, events: list[dict] | None, players: int) -> dict | None:
    request_started = time.perf_counter()
    spawn_ms = 0.0
    write_ms = 0.0
    read_ms = 0.0
    with LOCKS[name]:
        if players == 4 and time.monotonic() < BACKEND_RETRY_AFTER[name]:
            return None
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
                if players == 4:
                    BACKEND_FAILURES[name] += 1
                    delay = min(2 ** BACKEND_FAILURES[name], 30)
                    BACKEND_RETRY_AFTER[name] = time.monotonic() + delay
                    print(
                        f"[ensemble] {name} retry in {delay}s "
                        f"(failure {BACKEND_FAILURES[name]})",
                        file=sys.stderr, flush=True,
                    )
                return None

        try:
            if proc.stdin is None or proc.stdout is None:
                raise RuntimeError("backend pipes are unavailable")
            # A fresh 4P process must rebuild its state before seeing the current batch.
            if new_process and players == 4:
                history = BACKEND_HISTORY[name]
                replay_started = time.perf_counter()
                replay_total = len(history)
                if replay_total:
                    print(
                        f"[ensemble-replay] model={name} start batches={replay_total}",
                        file=sys.stderr, flush=True,
                    )
                for replay_index, old_batch in enumerate(history, 1):
                    proc.stdin.write(json.dumps(old_batch, separators=(",", ":")) + "\n")
                    proc.stdin.flush()
                    replay_timeout = (
                        120.0 if name == "Epsilon-Prism v2"
                        else PXR_RESPONSE_TIMEOUT_SECONDS if name == "PxR"
                        else BACKEND_RESPONSE_TIMEOUT_SECONDS
                    )
                    _read_json_reply_with_timeout(
                        proc.stdout,
                        timeout=replay_timeout,
                    )
                    replay_elapsed = time.perf_counter() - replay_started
                    print(
                        f"[ensemble-replay] model={name} "
                        f"batch={replay_index}/{replay_total} "
                        f"elapsed_s={replay_elapsed:.1f}",
                        file=sys.stderr, flush=True,
                    )
                if replay_total:
                    print(
                        f"[ensemble-replay] model={name} complete "
                        f"batches={replay_total} "
                        f"total_s={time.perf_counter() - replay_started:.1f}",
                        file=sys.stderr, flush=True,
                    )
            if events is None:
                if players == 4:
                    BACKEND_FAILURES[name] = 0
                    BACKEND_RETRY_AFTER[name] = 0.0
                return {"type": "none"}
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
                BACKEND_HISTORY[name].append(json.loads(json.dumps(events)))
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
            if players == 4:
                BACKEND_FAILURES[name] = 0
                BACKEND_RETRY_AFTER[name] = 0.0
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
            if players == 4:
                BACKEND_FAILURES[name] += 1
                delay = min(2 ** BACKEND_FAILURES[name], 30)
                BACKEND_RETRY_AFTER[name] = time.monotonic() + delay
                print(
                    f"[ensemble] {name} retry in {delay}s "
                    f"(failure {BACKEND_FAILURES[name]})",
                    file=sys.stderr, flush=True,
                )
            return None


def _translate_hud_action(text: str) -> str:
    """Translate HUD action wording and tile names without changing MJAI data."""
    raw = str(text or "").strip()
    if not raw:
        return raw

    tile_names = {
        "E": "\u4e1c", "S": "\u5357", "W": "\u897f", "N": "\u5317",
        "P": "\u767d", "F": "\u53d1", "C": "\u4e2d",
        "1z": "\u4e1c", "2z": "\u5357", "3z": "\u897f", "4z": "\u5317",
        "5z": "\u767d", "6z": "\u53d1", "7z": "\u4e2d",
    }
    suits = {"m": "\u4e07", "p": "\u7b52", "s": "\u7d22"}

    def tile_replace(match):
        token = match.group(0)
        upper = token.upper()
        if upper in tile_names:
            return tile_names[upper]
        lower = token.lower()
        if lower.endswith("z"):
            return tile_names.get(lower, token)
        if lower.endswith(("m", "p", "s")):
            number, suit = lower[:-1], lower[-1]
            if number == "0":
                return "\u7ea2" + "5" + suits[suit]
            return number + suits[suit]
        return token

    def translate_tiles(value):
        return re.sub(
            r"(?<![A-Za-z0-9])(?:[0-9][mps]|[1-7]z|[ESWNPFC])(?![A-Za-z0-9])",
            tile_replace, value, flags=re.IGNORECASE
        )

    normalized = raw.casefold().replace("_", " ").strip()
    exact = {
        "chi": "\u5403", "pon": "\u78b0",
        "kan": "\u6760", "daiminkan": "\u6760",
        "ankan": "\u6760", "kakan": "\u6760", "kan select": "\u6760",
        "hora": "\u8363\u548c", "ron": "\u8363\u548c",
        "tsumo": "\u81ea\u6478", "ryukyoku": "\u6d41\u5c40",
        "reach": "\u7acb\u76f4", "riichi": "\u7acb\u76f4",
        "skip": "\u8df3\u8fc7", "pass": "\u8df3\u8fc7",
        "pass / no action": "\u8df3\u8fc7",
        "nukidora": "\u62d4\u5317",
    }
    if normalized in exact:
        return exact[normalized]

    for prefix in ("discard ", "dahai "):
        if normalized.startswith(prefix):
            tile = translate_tiles(raw[len(prefix):].strip())
            return "\u6253\u51fa " + tile if tile else "\u6253\u51fa"

    for prefix in ("riichi", "reach"):
        if normalized.startswith(prefix):
            remainder = raw[len(prefix):].strip()
            lowered = remainder.casefold()
            for discard_prefix in ("discard ", "dahai "):
                if lowered.startswith(discard_prefix):
                    tile = translate_tiles(remainder[len(discard_prefix):].strip())
                    return "\u7acb\u76f4\uff08\u6253\u51fa " + tile + "\uff09" if tile else "\u7acb\u76f4"
            return "\u7acb\u76f4"

    translated = re.sub(
        r"(?<![A-Za-z])(?:chi|pon|daiminkan|ankan|kakan|kan|hora|ron|tsumo|"
        r"ryukyoku|reach|riichi|skip|pass|nukidora)(?![A-Za-z])",
        lambda m: exact.get(m.group(0).casefold(), m.group(0)),
        raw, flags=re.IGNORECASE
    )
    return translate_tiles(translated)


def hud_row(name: str, response: dict | None, actor_id: int | None = None) -> dict:
    if not response:
        return {
            "label": {"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name),
            "model": {"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name),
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
            "model": {"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name),
            "value": "\u2014",
            "note": "No recommendation for this event",
        }
    first = items[0] if items and isinstance(items[0], dict) else {}
    raw_label = str(first.get("label") or "")
    row_type = first.get("type") or kind
    label_key = raw_label.strip().lower().replace("_", " ").replace("-", " ")
    if label_key in ("ron", "tsumo"):
        row_type = label_key
    elif str(row_type).lower() in ("reach", "riichi", "riichi dahai"):
        row_type = "reach_dahai"
    elif not row_type or str(row_type).lower() == "none":
        if label_key.startswith(("reach", "riichi")):
            row_type = "reach_dahai"
        elif label_key.startswith("dahai "):
            row_type = "dahai"
        elif label_key.startswith("chi"):
            row_type = "chi"
        elif label_key.startswith("pon"):
            row_type = "pon"
        elif label_key in ("daiminkan", "ankan", "kakan", "ron", "tsumo", "hora"):
            row_type = label_key
    translated_note = _translate_hud_action(first.get("note") or "")
    miai_placeholder = name == "Mikiri" and raw_label.strip().casefold() in ("miai", "mikiri")
    row = {
        "label": translated_note if miai_placeholder and translated_note else _translate_hud_action(raw_label or fallback),
        "value": first.get("value") or kind,
        "note": "" if miai_placeholder else translated_note,
        "models": [{"Epsilon-Prism v2": "Prism", "Mikiri": "Miai"}.get(name, name)],
        "type": row_type,
    }
    called_pai = first.get("pai") or action.get("pai")
    if called_pai:
        row["pai"] = called_pai
    if first.get("tiles"):
        row["tiles"] = first["tiles"]
    if first.get("pais"):
        row["pais"] = first["pais"]
    elif first.get("pai"):
        row["pais"] = [first["pai"]]
    elif action.get("pai"):
        row["pais"] = [action["pai"]]
    consumed = first.get("consumed")
    if not isinstance(consumed, (list, tuple)):
        consumed = action.get("consumed")
    if isinstance(consumed, (list, tuple)) and consumed:
        row["consumed"] = list(consumed)
    elif str(row_type).lower() == "chi":
        full_tiles = row.get("pais")
        called = action.get("pai") or first.get("pai")
        if isinstance(full_tiles, (list, tuple)) and len(full_tiles) == 3 and called:
            remaining = [str(tile) for tile in full_tiles]
            called = str(called)
            if called in remaining:
                remaining.remove(called)
                row["consumed"] = remaining
    if first.get("target") is not None:
        row["target"] = first["target"]

    # Mikiri encodes tsumo as hora with target equal to the acting player's seat.
    if name == "Mikiri" and str(row_type).lower() == "hora" and actor_id is not None:
        try:
            is_own_tsumo = int(row.get("target")) == int(actor_id)
        except (TypeError, ValueError):
            is_own_tsumo = False
        if is_own_tsumo:
            row["type"] = "tsumo"
            row.pop("target", None)

    return row


def top2_hud_row(name: str, response: dict | None) -> dict | None:
    """Extract Mortal/Miai Top-2 as internal evidence, never as a HUD row."""
    if name not in ("Mortal", "Mikiri") or not isinstance(response, dict):
        return None
    meta = response.get("meta") or {}
    if name == "Mikiri":
        candidate = meta.get("top2")
    else:
        items = ((meta.get("show") or {}).get("items") or [])
        candidate = items[1] if len(items) > 1 else None
    if not isinstance(candidate, dict):
        return None
    cloned = dict(response)
    cloned["type"] = "none"
    cloned.pop("pai", None)
    cloned_meta = dict(meta)
    cloned_show = dict(meta.get("show") or {})
    cloned_show["items"] = [candidate]
    cloned_meta["show"] = cloned_show
    cloned["meta"] = cloned_meta
    row = hud_row(name, cloned)
    return row if row.get("models") and row.get("type") == "dahai" else None


def _suggestion_key(row: dict) -> tuple:
    """Stable identity for a top-1 action, independent of model-specific wording."""
    kind = str(row.get("type") or "").lower()
    if kind in ("ron", "hora"):
        return ("hora",)
    if kind in ("reach", "riichi", "riichi_dahai", "reach_dahai"):
        tiles = row.get("pais") or ([row["pai"]] if row.get("pai") else [])
        if isinstance(tiles, str):
            tiles = [tiles]
        normalized = tuple(sorted(_hud_tile_key(tile) for tile in tiles))
        return ("reach_dahai", normalized)
    if kind == "chi":
        chi_tiles = _chi_action_tiles(row)
        if len(chi_tiles) == 3:
            called = _hud_tile_key(row["pai"]) if row.get("pai") else None
            raw = row.get("tiles")
            if called is None and isinstance(raw, str) and "|" in raw:
                last = raw.lower().split("|")[-1].strip()
                if len(last) == 2 and last[0].isdigit() and last[1] in "mps":
                    called = _hud_tile_key(last)
            pais = row.get("pais") or []
            if isinstance(pais, str):
                pais = [pais]
            consumed = row.get("consumed")
            if called is None and isinstance(consumed, (list, tuple)) and len(consumed) == 2:
                remaining = list(chi_tiles)
                for tile in consumed:
                    normalized = _hud_tile_key(tile)
                    if normalized in remaining:
                        remaining.remove(normalized)
                if len(remaining) == 1:
                    called = remaining[0]
            if called is None and len(pais) == 3 and "Prism" not in (row.get("models") or []):
                called = _hud_tile_key(pais[0])
            return kind, tuple(chi_tiles), called
    tiles = row.get("pais") or ([row["pai"]] if row.get("pai") else [])
    if isinstance(tiles, str):
        tiles = [tiles]
    normalized_tiles = tuple(sorted(str(tile) for tile in tiles))
    meld_tiles = str(row.get("tiles") or "").strip()
    if meld_tiles:
        normalized_tiles = ("tiles:" + meld_tiles, *normalized_tiles)
    target = row.get("target")
    if kind or normalized_tiles or target is not None:
        return kind, normalized_tiles, target
    # Some backends expose only a human-readable top-1 label.
    note = unicodedata.normalize("NFKC", str(row.get("note") or "")).casefold()
    return ("label", " ".join(note.split()))


def _hud_chi_tile_key(tile: object) -> str:
    """Canonicalize red-five spellings for HUD Chi comparison only."""
    value = str(tile).strip().lower()
    if len(value) == 2 and value[0] == "0" and value[1] in "mps":
        return "5" + value[1] + "r"
    return value


def _hud_tile_key(tile: object) -> str:
    """Canonicalize honor aliases and red fives for HUD display only."""
    value = str(tile).strip()
    honors = {
        "E": "1z", "S": "2z", "W": "3z", "N": "4z",
        "P": "5z", "F": "6z", "C": "7z",
    }
    if value in honors:
        return honors[value]
    value = value.lower()
    if len(value) == 2 and value[0] == "0" and value[1] in "mps":
        return "5" + value[1] + "r"
    return value


def _chi_action_tiles(row: dict) -> list[str]:
    """Return the complete, order-independent Chi combination when available."""
    raw = row.get("tiles")
    if isinstance(raw, str) and raw.strip():
        expanded = []
        for part in raw.lower().split("|"):
            part = part.strip()
            if len(part) >= 2 and part[-1] in "mps" and part[:-1].isdigit():
                expanded.extend(digit + part[-1] for digit in part[:-1])
            elif part:
                expanded.append(part)
        if len(expanded) == 3:
            return sorted(_hud_tile_key(tile) for tile in expanded)

    pais = row.get("pais") or []
    if isinstance(pais, str):
        pais = [pais]
    if len(pais) == 3:
        return sorted(_hud_tile_key(tile) for tile in pais)

    consumed = row.get("consumed")
    if isinstance(consumed, (list, tuple)) and len(consumed) == 2:
        called = row.get("pai")
        if not called and len(pais) == 1:
            called = pais[0]
        if called:
            return sorted(
                [_hud_tile_key(tile) for tile in consumed]
                + [_hud_tile_key(called)]
            )
        return sorted(_hud_tile_key(tile) for tile in consumed)

    return []


def _hud_expand_meld_tiles(value) -> list[str]:
    """Expand mahgen meld DSL such as 555m|5m or 5z5z5z|5z."""
    if isinstance(value, (list, tuple)):
        return [str(tile) for tile in value]
    raw = str(value or "").strip().lower()
    expanded = []
    for part in raw.split("|"):
        digits = ""
        found = False
        for char in part.strip():
            if char.isdigit():
                digits += char
            elif char in "mpsz" and digits:
                expanded.extend(digit + char for digit in digits)
                digits = ""
                found = True
        if digits or not found:
            expanded.append(part.strip())
    return [tile for tile in expanded if tile]


def _hud_merge_key(row: dict) -> tuple:
    """Merge equivalent calls/wins for HUD display only; preserve exact stats keys."""
    kind = str(row.get("type") or "").lower()
    aliases = {
        "reach": "reach_dahai",
        "riichi": "reach_dahai",
        "riichi_dahai": "reach_dahai",
    }
    kind = aliases.get(kind, kind)

    if kind == "pon":
        tiles = row.get("pais") or row.get("tiles") or []
        if isinstance(tiles, str):
            raw = tiles.strip().lower()
            # Prism may encode a triplet as "55m|5m".
            if "|" in raw:
                parts = raw.split("|")
                expanded = []
                for part in parts:
                    part = part.strip()
                    if len(part) >= 2 and part[:-1].isdigit() and part[-1] in "mps":
                        expanded.extend(digit + part[-1] for digit in part[:-1])
                tiles = expanded
            elif len(raw) == 3 and raw[:2].isdigit() and raw[2] in "mps":
                tiles = [raw[2] + raw[2]] * int(raw[:2])
            else:
                tiles = [raw]

        # A single tile on a Pon row identifies the triplet's tile value.
        normalized_tiles = [
            _hud_tile_key(tile).removesuffix("r")
            for tile in tiles
        ]
        if len(normalized_tiles) == 1 and normalized_tiles[0]:
            normalized_tiles *= 3
        normalized = tuple(sorted(normalized_tiles))
        if len(normalized) == 3 and all(normalized):
            return ("hud-action", "pon", normalized)

    if kind in ("daiminkan", "ankan"):
        tiles = row.get("pais") or row.get("tiles") or (
            [row["pai"]] if row.get("pai") else []
        )
        tiles = _hud_expand_meld_tiles(tiles)
        normalized_tiles = [
            _hud_tile_key(tile).removesuffix("r") for tile in tiles
        ]
        if len(normalized_tiles) == 1 and normalized_tiles[0]:
            normalized_tiles *= 4
        if len(normalized_tiles) == 4 and all(normalized_tiles):
            if len(set(normalized_tiles)) == 1:
                key = ("hud-action", kind, normalized_tiles[0])
                if kind == "daiminkan":
                    return (*key, row.get("target"))
                return key

    if kind == "kakan":
        tiles = row.get("pais") or ([row["pai"]] if row.get("pai") else [])
        if isinstance(tiles, str):
            tiles = [tiles]
        normalized = tuple(sorted(set(_hud_tile_key(tile) for tile in tiles)))
        if normalized:
            return ("hud-action", "kakan", normalized, row.get("target"))

    if kind in ("ron", "hora"):
        return ("hud-action", "hora")
    if kind == "tsumo":
        return ("hud-action", "tsumo")

    if kind == "chi":
        chi_tiles = _chi_action_tiles(row)
        if len(chi_tiles) == 3:
            return _suggestion_key(row)
        consumed = row.get("consumed")
        if isinstance(consumed, (list, tuple)) and len(consumed) == 2:
            pair = tuple(sorted(_hud_tile_key(tile) for tile in consumed))
            if all(pair):
                return ("hud-action", "chi", pair)
        return _suggestion_key(row)

    tiles = row.get("pais") or ([row["pai"]] if row.get("pai") else [])
    if isinstance(tiles, str):
        tiles = [tiles]
    normalized_tiles = tuple(sorted(_hud_tile_key(tile) for tile in tiles))
    meld_tiles = str(row.get("tiles") or "").strip()
    if meld_tiles:
        normalized_tiles = ("tiles:" + meld_tiles, *normalized_tiles)
    target = row.get("target")
    if kind or normalized_tiles or target is not None:
        return kind, normalized_tiles, target
    return _suggestion_key(row)


def merge_hud_rows(rows: list[dict]) -> list[dict]:
    """Merge HUD recommendations and rank by model agreement."""
    merged: list[dict] = []
    positions: dict[tuple, int] = {}

    for row in rows:
        # Unavailable/no-recommendation rows are informational, not votes.
        if not row.get("models"):
            merged.append(dict(row))
            continue

        key = _hud_merge_key(row)
        if key in positions:
            current = merged[positions[key]]
            current.setdefault("models", []).extend(row.get("models", []))
            if current.get("value") in (None, "", "Top 1") and row.get("value"):
                current["value"] = row["value"]
        else:
            positions[key] = len(merged)
            merged.append(dict(row))

    # Rank only by model agreement; preserve candidate order on ties.
    merged.sort(key=lambda item: -len(item.get("models", [])))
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
        "actual_stats": {
            model: {"match": 0, "total": 0}
            for model in models
        },
    }

def _has_top1_tie(model_rows: list[dict]) -> bool:
    counts = {}
    for row in model_rows:
        models = row.get("models") or []
        if not models:
            continue
        key = _suggestion_key(row)
        counts[key] = counts.get(key, 0) + len(models)
    if len(counts) < 2:
        return False
    highest = max(counts.values())
    return sum(value == highest for value in counts.values()) > 1


def choose_consensus(
    model_rows: list[dict],
    state: dict,
    top2_rows: list[dict] | None = None,
    prism_row: dict | None = None,
) -> tuple[dict | None, tuple | None, bool]:
    groups = {}
    for row in model_rows:
        models = row.get("models") or []
        if not models:
            continue
        key = _suggestion_key(row)
        group = groups.setdefault(key, {"row": row, "models": []})
        group["models"].extend(models)

    if not groups:
        return None, None, False

    ranked = sorted(groups.items(), key=lambda item: -len(item[1]["models"]))
    best_key, best_group = ranked[0]
    total_votes = sum(len(group["models"]) for _, group in ranked)

    if len(ranked) == 1 or len(best_group["models"]) > total_votes / 2:
        return dict(best_group["row"]), best_key, False

    tied = [
        (key, group) for key, group in ranked
        if len(group["models"]) == len(best_group["models"])
    ]
    return None, None, False

def update_consensus_stats(model_rows: list[dict], selected_key: tuple | None, state: dict) -> None:
    for row in model_rows:
        for model in row.get("models") or []:
            record = state["stats"].setdefault(model, {"match": 0, "total": 0})
            record["total"] += 1
            if selected_key is not None and _suggestion_key(row) == selected_key:
                record["match"] += 1


def consensus_display(state: dict, players: int = 4) -> list[dict]:
    result = []
    for model in ("Mortal", "Miai", "PxR"):
        source_name = {"Miai": "Mikiri"}.get(model, model)
        if not model_enabled(source_name):
            continue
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
    model_rows: list[dict],
    state: dict,
    miai_top3: list[dict] | None = None,
) -> dict | None:
    """Balance historical actual-action rates only for 2:2 or 1:1:1:1."""
    expected = {"Mortal", "Prism", "Miai", "PxR"}
    votes = {}
    seen_models = set()

    for row in model_rows:
        for model in row.get("models") or []:
            if model not in expected or model in seen_models:
                continue
            seen_models.add(model)
            key = _hud_merge_key(row)
            group = votes.setdefault(key, {"row": dict(row), "models": []})
            group["models"].append(model)

    if seen_models != expected or not votes:
        print(
            "[lowdiag] early-return=" + repr({
                "seen_models": sorted(seen_models),
                "expected": sorted(expected),
                "vote_keys": list(votes.keys()),
                "input_rows": [
                    {"models": row.get("models"), "key": _hud_merge_key(row)}
                    for row in model_rows
                ],
            }),
            file=sys.stderr,
            flush=True,
        )
        return None

    ranked = sorted(votes.items(), key=lambda pair: len(pair[1]["models"]), reverse=True)
    counts = sorted((len(group["models"]) for _, group in ranked), reverse=True)
    highest = counts[0]

    # Unique highest vote always wins: 4:0, 3:1, 2:1:1, etc.
    if len(ranked) == 1 or sum(value == highest for value in counts) == 1:
        key, group = ranked[0]
        return {
            "item": dict(group["row"]),
            "votes": len(group["models"]),
            "vote_total": 4,
            "models": list(group["models"]),
        }

    if counts not in ([2, 2], [1, 1, 1, 1]):
        key, group = ranked[0]
        return {
            "item": dict(group["row"]),
            "votes": len(group["models"]),
            "vote_total": 4,
            "models": list(group["models"]),
        }

    stats = state.setdefault("actual_stats", {})
    active_models = ("Mortal", "Prism", "Miai", "PxR")
    miai_rank = {}
    miai_probability = {}
    for index, row in enumerate((miai_top3 or [])[:3]):
        key = _hud_merge_key(row)
        miai_rank.setdefault(key, index)
        raw_value = row.get("value")
        try:
            probability = float(str(raw_value).strip().removesuffix("%"))
        except (TypeError, ValueError):
            probability = None
        if probability is not None:
            miai_probability.setdefault(key, probability)

    # In a tie, only consider other models' Top-1 actions that are also
    # Miai Top-2/Top-3 and within 10 percentage points of Miai Top-1.
    miai_top1_key = next(
        (key for key, rank in miai_rank.items() if rank == 0), None
    )
    miai_top1_probability = (
        miai_probability.get(miai_top1_key)
        if miai_top1_key is not None else None
    )
    eligible_ranked = []
    if miai_top1_probability is not None:
        for entry in ranked:
            key, group = entry
            rank = miai_rank.get(key, 99)
            probability = miai_probability.get(key)
            has_other_model_top1 = any(
                model != "Miai" for model in group["models"]
            )
            if (
                rank in (1, 2)
                and probability is not None
                and abs(probability - miai_top1_probability) <= 10.0
                and has_other_model_top1
            ):
                eligible_ranked.append(entry)

    print(
        "[lowdiag] balance-check=" + repr({
            "miai_rank": [
                {"key": key, "rank": rank, "probability": miai_probability.get(key)}
                for key, rank in miai_rank.items()
            ],
            "miai_top1_key": miai_top1_key,
            "miai_top1_probability": miai_top1_probability,
            "top1_groups": [
                {
                    "key": key,
                    "models": group["models"],
                    "miai_rank": miai_rank.get(key, 99),
                    "miai_probability": miai_probability.get(key),
                    "eligible": any(
                        model != "Miai" for model in group["models"]
                    )
                    and miai_rank.get(key, 99) in (1, 2)
                    and miai_probability.get(key) is not None
                    and miai_top1_probability is not None
                    and abs(
                        miai_probability.get(key) - miai_top1_probability
                    ) <= 10.0,
                }
                for key, group in ranked
            ],
            "eligible_count": len(eligible_ranked),
        }),
        file=sys.stderr,
    )
    used_miai_balance = bool(eligible_ranked)
    if not eligible_ranked:
        # No qualified Miai Top-2/Top-3 balance candidate:
        # fall back to all original Top-1 vote groups and apply the same
        # historical low-consistency scoring algorithm.
        eligible_ranked = ranked

    def score(entry):
        key, group = entry
        selected = set(group["models"])
        projected = {}
        for model in active_models:
            record = stats.get(model, {"match": 0, "total": 0})
            match = int(record.get("match", 0)) + (1 if model in selected else 0)
            total = int(record.get("total", 0)) + 1
            projected[model] = (match + 1) / (total + 2)

        overages = [max(0.0, rate - 0.80) for rate in projected.values()]
        over_count = sum(rate >= 0.80 for rate in projected.values())
        spread = max(projected.values()) - min(projected.values())
        return (
            over_count,
            max(overages),
            sum(overages),
            spread,
            miai_rank.get(key, 99),
        )

    key, group = min(eligible_ranked, key=score)
    return {
        "item": dict(group["row"]),
        "votes": len(group["models"]),
        "vote_total": 4,
        "models": list(group["models"]),
        "miai_balance_rank": miai_rank.get(key) if used_miai_balance else None,
    }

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
    models = tuple(
        model for model in ("Mortal", "Prism", "Miai", "PxR")
        if model_enabled({
            "Prism": "Epsilon-Prism v2",
            "Miai": "Mikiri",
        }.get(model, model))
        and not (model == "PxR" and players == 3)
    )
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
        return {
            "type": "hora" if event.get("target") is not None else "tsumo",
            "pais": [],
            "target": event.get("target"),
        }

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
        elif label == "ron":
            kind = "hora"
        elif label == "tsumo":
            kind = "tsumo"
        elif label == "hora":
            kind = "hora"

    aliases = {
        "discard": "dahai",
        "reach": "reach_dahai",
        "riichi_dahai": "reach_dahai",
        "riichi": "reach_dahai",
        "ron": "hora",
    }
    kind = aliases.get(kind, kind)
    actual_kind = actual["type"]

    if kind not in {
        "dahai", "reach_dahai", "chi", "pon",
        "daiminkan", "ankan", "kakan", "hora", "ron", "tsumo",
    }:
        return None
    if kind != actual_kind:
        return False

    # Meld identity follows the HUD merge rule so alternate model encodings
    # represent the same action in both recommendations and actual-action stats.
    if kind in ("pon", "daiminkan", "ankan", "kakan"):
        return _hud_merge_key(row) == _hud_merge_key(actual)

    # Hora is identified by action type and target, not by a single winning tile.
    if kind not in ("hora", "tsumo"):
        tiles = (
            _chi_action_tiles(row)
            if kind == "chi"
            else _row_action_tiles(row)
        )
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
        if kind in ("dahai", "reach_dahai"):
            tiles = sorted(_hud_tile_key(tile) for tile in tiles)
            actual_tiles = sorted(
                _hud_tile_key(tile) for tile in actual.get("pais", [])
            )
        else:
            actual_tiles = actual["pais"]
        if tiles != actual_tiles:
            return False

    if kind in ("chi", "hora"):
        return True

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
            record = state.setdefault("actual_stats", {}).setdefault(
                model, {"match": 0, "total": 0}
            )
            record["total"] += 1
            if matched:
                record["match"] += 1


def actual_action_display(state: dict, players: int = 4) -> list[dict]:
    """Return independent Top-1 agreement rates for enabled models."""
    result = []
    sources = (
        ("Mortal", "Mortal"),
        ("Prism", "Epsilon-Prism v2"),
        ("Miai", "Mikiri"),
        ("PxR", "PxR"),
    )
    stats = state.setdefault("actual_stats", {})
    for model, source in sources:
        if not model_enabled(source):
            continue
        if model == "PxR" and players == 3:
            continue
        record = stats.setdefault(model, {"match": 0, "total": 0})
        match, total = record["match"], record["total"]
        value = f"{match * 100 / total:.1f}% ({match}/{total})" if total else "? (0/0)"
        result.append({
            "model": model,
            "match": match,
            "total": total,
            "value": value,
        })
    return result


def analysis_reply(
    replies: dict[str, dict | None],
    players: int = 4,
    consensus_state: dict | None = None,
    prism_reply: dict | None = None,
    actor_id: int | None = None,
) -> dict:
    """Build independent analysis-only HUD recommendation and statistics sections."""
    base_names = ("Mortal", "Epsilon-Prism v2", "Mikiri", "PxR")
    base_rows = []
    for name in base_names:
        if not model_enabled(name) or (name == "PxR" and players == 3):
            continue
        model_response = prism_reply if name == "Epsilon-Prism v2" else replies.get(name)
        base_rows.append(hud_row(name, model_response, actor_id if name == "Mikiri" else None))

    miai_top3 = []
    miai_reply = replies.get("Mikiri")
    if isinstance(miai_reply, dict):
        miai_show = ((miai_reply.get("meta") or {}).get("show") or {})
        candidates = miai_show.get("items") or []
        if isinstance(candidates, list):
            miai_top3 = [
                dict(row) for row in candidates[:3] if isinstance(row, dict)
            ]

    if miai_top3:
        print("[lowdiag] Miai raw Top-3=" + repr(miai_top3), file=sys.stderr)
        for index, candidate in enumerate(miai_top3):
            cloned = dict(miai_reply)
            cloned["type"] = "none"
            cloned.pop("pai", None)
            cloned_meta = dict(miai_reply.get("meta") or {})
            cloned_show = dict(cloned_meta.get("show") or {})
            cloned_show["items"] = [candidate]
            cloned_meta["show"] = cloned_show
            cloned["meta"] = cloned_meta
            normalized = hud_row("Mikiri", cloned)
            print(
                f"[lowdiag] Miai Top-{index + 1} normalized="
                + repr({
                    "type": normalized.get("type"),
                    "pais": normalized.get("pais"),
                    "tiles": normalized.get("tiles"),
                    "target": normalized.get("target"),
                    "value": normalized.get("value"),
                    "key": _suggestion_key(normalized),
                }),
                file=sys.stderr,
            )

    low_model_rows = [dict(row) for row in base_rows if row.get("models")]
    low_consistency = choose_low_consistency(
        low_model_rows,
        consensus_state if consensus_state is not None else new_consensus_state(),
        miai_top3,
    )
    print(
        "[lowdiag] rows=" + repr([
            {
                "models": row.get("models"),
                "type": row.get("type"),
                "pais": row.get("pais"),
                "tiles": row.get("tiles"),
                "consumed": row.get("consumed"),
                "target": row.get("target"),
                "key": _suggestion_key(row),
            }
            for row in low_model_rows
        ]) + " result=" + repr(low_consistency),
        file=sys.stderr,
        flush=True,
    )

    merged_items = merge_hud_rows(base_rows)
    print("[top1diag] final_items=" + repr([
        {"models": row.get("models"), "type": row.get("type"),
         "pais": row.get("pais"), "tiles": row.get("tiles"),
         "label": row.get("label")}
        for row in merged_items
    ]), file=sys.stderr, flush=True)

    return {
        "type": "none",
        "meta": {
            "show": {
                "title": "模型推荐",
                "items": merged_items,
                "miai_top3": miai_top3,
                "low_consistency": low_consistency,
                "actual_consistency": actual_action_display(
                    consensus_state if consensus_state is not None else new_consensus_state(),
                    players,
                ),
            }
        },
    }


def main() -> None:
    global GAME_ACTIVE, GAME_PLAYERS
    players = 4
    GAME_ACTIVE = False
    GAME_PLAYERS = 4
    WATCH_STOP.clear()
    watchdog = threading.Thread(target=_model_watchdog, name="ensemble-model-watchdog", daemon=True)
    watchdog.start()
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
                message = json.loads(line)
                if isinstance(message, dict) and message.get("kind") == "control":
                    command = message.get("command")
                    requested = str(message.get("model", "")).strip()
                    aliases = {
                        "Mortal": "Mortal",
                        "Prism": "Epsilon-Prism v2",
                        "Epsilon-Prism v2": "Epsilon-Prism v2",
                        "Miai": "Mikiri",
                        "Mikiri": "Mikiri",
                        "PxR": "PxR",
                    }
                    model_name = aliases.get(requested)
                    if command != "restart_model" or model_name is None:
                        ack = {"kind": "control_ack", "ok": False, "error": "invalid command or model"}
                    elif players != 4:
                        ack = {"kind": "control_ack", "ok": False, "error": "single-model restart is available in 4P only"}
                    elif not model_enabled(model_name) or not command_for(model_name, 4):
                        ack = {"kind": "control_ack", "ok": False, "error": "model is unavailable or disabled"}
                    else:
                        with LOCKS[model_name]:
                            stop_backend(model_name)
                            BACKEND_FAILURES[model_name] = 0
                            BACKEND_RETRY_AFTER[model_name] = 0.0
                        ack = {"kind": "control_ack", "ok": True, "model": requested, "status": "restart_queued"}
                        print(f"[ensemble] manual restart queued for {model_name}", file=sys.stderr, flush=True)
                    print(json.dumps(ack, separators=(",", ":")), flush=True)
                    continue
                events = message
                if not isinstance(events, list):
                    raise ValueError("expected event array or control object")
                players = player_count(events, players)
                GAME_PLAYERS = players
                for event in events:
                    kind = event.get("type")

                    if kind == "start_game":
                        GAME_ACTIVE = True
                        GAME_PLAYERS = players
                        if players == 4:
                            for model_name in NAMES:
                                BACKEND_HISTORY[model_name].clear()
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
                        GAME_ACTIVE = False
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

            base_names = ("Mortal", "Mikiri", "PxR")
            request_names = tuple(
                name for name in base_names
                if model_enabled(name) and not (name == "PxR" and players == 3)
            )
            if model_enabled("Epsilon-Prism v2"):
                request_names += ("Epsilon-Prism v2",)

            futures = {
                name: POOL.submit(ask_backend, name, events, players)
                for name in request_names
            }
            replies = {}
            prism_reply = None
            done, _ = concurrent.futures.wait(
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
                    result = None
                else:
                    try:
                        result = future.result()
                    except Exception as exc:
                        print(f"[ensemble] {name} failed: {exc}", file=sys.stderr)
                        result = None

                if name == "Epsilon-Prism v2":
                    prism_reply = result
                else:
                    replies[name] = result

            base_rows = [
                hud_row(name, replies.get(name))
                for name in base_names
                if model_enabled(name) and not (name == "PxR" and players == 3)
            ]
            base_rows = [row for row in base_rows if row.get("models")]

            response = analysis_reply(
                replies, players, consensus_state, prism_reply, actor_id
            )
            pending_model_rows = list(base_rows)
            if model_enabled("Epsilon-Prism v2"):
                prism_row = hud_row("Epsilon-Prism v2", prism_reply)
                if prism_row.get("models"):
                    pending_model_rows.append(prism_row)
            print(json.dumps(response, separators=(",", ":")), flush=True)
            if any(event.get("type") == "end_game" for event in events):
                if players == 4:
                    for model_name in NAMES:
                        BACKEND_HISTORY[model_name].clear()
                break
    finally:
        GAME_ACTIVE = False
        WATCH_STOP.set()
        for name in NAMES:
            with LOCKS[name]:
                stop_backend(name)


if __name__ == "__main__":
    main()
