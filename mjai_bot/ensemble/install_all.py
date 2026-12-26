"""One-shot installer for the supported live backends (Mortal + Mikiri).

Run from this folder with Python 3.12:
    python install_all.py
The installer places all runtime files under this bot folder, so the bot can
auto-discover them without copying executable paths into Akagi settings.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def ensure_uv() -> str:
    found = shutil.which("uv")
    if found:
        return found
    print("Installing uv into the current Python environment...")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade", "uv"],
        check=True,
    )
    scripts = Path(sysconfig.get_path("scripts"))
    candidates = [scripts / ("uv.exe" if os.name == "nt" else "uv")]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("uv")
    if found:
        return found
    raise RuntimeError("uv installation completed but its executable was not found")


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

    print("\n[1/2] Installing Mortal 3P + 4P and their isolated environments...")
    run("install_mortal.py", str(ROOT / "backends"), env=env)

    print("\n[2/2] Installing Mikiri runtime + 3P/4P model files...")
    run("install_mikiri.py", str(ROOT / "models" / "mikiri"), env=env)

    print("\nInstallation complete.")
    print(f"  Mortal weights/runtime: {ROOT / 'backends'}")
    print(f"  Mikiri runtime/weights: {ROOT / 'models' / 'mikiri'}")
    print("The Ensemble bot auto-discovers these files; no backend command paths are required.")
    print("Epsilon-Prism v2 is not installed into the live online HUD. Its separate offline replay integration is not yet available.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
