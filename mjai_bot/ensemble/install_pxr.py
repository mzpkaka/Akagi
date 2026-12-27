"""Install PxR into an isolated Python 3.12+ environment.

The published weights are not installed or bundled here; pxr_mahjong downloads
its licensed checkpoint into the user's cache on first model load.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCAL_ENV = ROOT / "models" / "pxr" / "runtime" / ".venv"


def configured_python() -> Path | None:
    config_path = os.environ.get("AKAGI_BOT_CONFIG")
    if config_path:
        try:
            import json
            config = json.loads(Path(config_path).read_text(encoding="utf-8"))
            value = str(config.get("pxr_python") or "").strip()
            if value and Path(value).expanduser().is_file():
                return Path(value).expanduser()
        except Exception:
            pass

    executable = "python.exe" if os.name == "nt" else "python"
    candidates = [
        Path.home() / ".conda" / "envs" / "pxr-mahjong" / executable,
        Path.home() / "miniconda3" / "envs" / "pxr-mahjong" / executable,
        Path("C:/ProgramData/miniconda3/envs/pxr-mahjong/python.exe"),
    ]
    return next((path for path in candidates if path.is_file()), None)


def local_python() -> Path:
    return LOCAL_ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main() -> int:
    python = configured_python()
    if python is None:
        python = local_python()
        if not python.is_file():
            uv = os.environ.get("UV") or shutil.which("uv")
            if not uv:
                raise RuntimeError("uv is required to create the isolated PxR Python environment.")
            LOCAL_ENV.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([uv, "venv", "--seed", "--python", "3.12", str(LOCAL_ENV)], cwd=ROOT, check=True)

    version = subprocess.check_output(
        [str(python), "-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))"],
        text=True,
    ).strip()
    major_minor = tuple(int(part) for part in version.split(".")[:2])
    if major_minor < (3, 12):
        raise RuntimeError(f"PxR requires Python 3.12 or later; selected interpreter is {version}: {python}")

    probe = subprocess.run(
        [str(python), "-c", "import pxr_mahjong"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if probe.returncode == 0:
        print(f"PxR is already installed: {python}")
        return 0

    print(f"Installing pxr-mahjong into {python} (this may compile its Rust extension on Windows)...")
    subprocess.run(
        [
            str(python), "-m", "pip", "install",
            "pxr-mahjong",
            "-f", "https://shintarominami.github.io/pxr-mahjong",
        ],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [str(python), "-c", "import pxr_mahjong; print('PxR module:', pxr_mahjong.__file__)"],
        check=True,
    )
    print("PxR runtime installed. The model weights will download to the user cache on first use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
