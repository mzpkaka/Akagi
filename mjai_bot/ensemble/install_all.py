"""One-shot installer for Mortal, Epsilon-Prism v2 and Mikiri local analysis.

Run from this folder with Python 3.12:
    python install_all.py
The installer places backend files and its uv bootstrap environment under this
bot folder, so it does not need to modify a system-managed Python installation.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BOOTSTRAP_ENV = ROOT / ".installer-venv"


def ensure_uv() -> str:
    found = shutil.which("uv")
    if found:
        return found

    scripts = BOOTSTRAP_ENV / ("Scripts" if os.name == "nt" else "bin")
    executable = scripts / ("uv.exe" if os.name == "nt" else "uv")
    if executable.is_file():
        return str(executable)

    print("Creating an isolated installer environment for uv...")
    if not (scripts / ("python.exe" if os.name == "nt" else "python")).is_file():
        venv.EnvBuilder(with_pip=True).create(BOOTSTRAP_ENV)

    python = scripts / ("python.exe" if os.name == "nt" else "python")
    print("Installing uv into the isolated installer environment...")
    subprocess.run(
        [str(python), "-m", "pip", "install", "--upgrade", "pip", "uv"],
        check=True,
    )
    if executable.is_file():
        return str(executable)
    raise RuntimeError(
        "uv installation completed but its executable was not found at "
        f"{executable}"
    )


def run(script: str, *args: str, env: dict[str, str] | None = None) -> None:
    subprocess.run(
        [sys.executable, str(ROOT / script), *args],
        cwd=ROOT,
        env=env,
        check=True,
    )


def main() -> int:
    if sys.version_info[:2] != (3, 12):
        raise SystemExit(
            "Use Python 3.12 to run this installer. Mortal's published "
            "libriichi wheels currently require Python >=3.12,<3.13."
        )
    uv = ensure_uv()
    env = os.environ.copy()
    env["UV"] = uv

    print("\n[1/3] Installing Mortal 3P + 4P and their isolated environments...")
    run("install_mortal.py", str(ROOT / "backends"), env=env)

    print("\n[2/3] Installing Mikiri runtime + 3P/4P model files...")
    run("install_mikiri.py", str(ROOT / "models" / "mikiri"), env=env)

    if sys.platform == "win32":
        print("\n[3/3] Installing the local Epsilon MJAI bridge and 3P/4P snapshots...")
        run("install_epsilon.py", env=env)
    else:
        print("\n[3/3] Skipping Epsilon: official release JNI is currently verified on Windows x64 only.")

    print("\nInstallation complete.")
    print(f"  Mortal weights/runtime: {ROOT / 'backends'}")
    print(f"  Mikiri runtime/weights: {ROOT / 'models' / 'mikiri'}")
    print("The Ensemble bot auto-discovers these files; no backend command paths are required.")
    print(f"  Epsilon runtime/models: {ROOT / 'models' / 'epsilon'}")
    print("Epsilon is available only for local self-play analysis; enable its bot setting to use it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
