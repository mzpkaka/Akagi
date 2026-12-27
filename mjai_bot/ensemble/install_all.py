"""One-shot installer for Mortal, Epsilon-Prism v2, Miai, and PxR local analysis.

Run from this folder with Python 3.12:
    python install_all.py
The installer places backend files and its uv bootstrap environment under this
bot folder, so it does not need to modify a system-managed Python installation.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BOOTSTRAP_ENV = ROOT / ".installer-venv"


def ensure_uv() -> str:
    configured = os.environ.get("UV")
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which("uv")
    if found:
        return found
    if os.name == "nt":
        bundled = ROOT.parent.parent / "runtime" / "uv" / "x86_64-pc-windows-msvc" / "uv.exe"
        if bundled.is_file():
            return str(bundled)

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


def install_java21() -> dict[str, str]:
    """Download a checksum-verified Temurin 21 JDK for the Epsilon bridge."""
    runtime = ROOT / "models" / "epsilon" / "runtime"
    jdk_root = runtime / "jdk"
    javac = next(jdk_root.rglob("javac.exe"), None) if jdk_root.is_dir() else None
    if javac is not None:
        java_home = javac.parent.parent
        print(f"Java 21 JDK already installed: {java_home}")
        return {**os.environ, "JAVA_HOME": str(java_home), "PATH": str(java_home / "bin") + os.pathsep + os.environ.get("PATH", "")}

    api = "https://api.adoptium.net/v3/assets/latest/21/hotspot?architecture=x64&image_type=jdk&os=windows&vendor=eclipse"
    request = urllib.request.Request(api, headers={"User-Agent": "Akagi-Three-Model-Installer"})
    with urllib.request.urlopen(request, timeout=30) as response:
        releases = json.load(response)
    if not releases:
        raise RuntimeError("Adoptium did not return a Windows x64 Java 21 JDK release.")
    package = releases[0]["binary"]["package"]
    url, expected = package["link"], package["checksum"].lower()
    archive = runtime / "temurin-jdk21.zip"
    runtime.mkdir(parents=True, exist_ok=True)
    print("Downloading Eclipse Temurin Java 21 JDK (required to compile Epsilon bridges)...")
    req = urllib.request.Request(url, headers={"User-Agent": "Akagi-Three-Model-Installer"})
    digest = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=90) as response, archive.open("wb") as output:
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
            output.write(block)
    if digest.hexdigest().lower() != expected:
        archive.unlink(missing_ok=True)
        raise RuntimeError("Java 21 JDK SHA-256 verification failed.")
    jdk_root.mkdir(parents=True, exist_ok=True)
    root_resolved = jdk_root.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for item in bundle.infolist():
            target = (jdk_root / item.filename).resolve()
            if root_resolved not in target.parents and target != root_resolved:
                raise RuntimeError(f"Unsafe path in Java archive: {item.filename}")
        bundle.extractall(jdk_root)
    archive.unlink(missing_ok=True)
    javac = next(jdk_root.rglob("javac.exe"), None)
    if javac is None:
        raise RuntimeError("Java archive extracted, but javac.exe was not found.")
    java_home = javac.parent.parent
    print(f"Installed checksum-verified Java 21 JDK: {java_home}")
    return {**os.environ, "JAVA_HOME": str(java_home), "PATH": str(java_home / "bin") + os.pathsep + os.environ.get("PATH", "")}


def main() -> int:
    if sys.version_info[:2] != (3, 12):
        raise SystemExit(
            "Use Python 3.12 to run this installer. Mortal's published "
            "libriichi wheels currently require Python >=3.12,<3.13."
        )
    uv = ensure_uv()
    env = os.environ.copy()
    env["UV"] = uv
    env["UV_PYTHON"] = sys.executable

    print("\n[1/4] Installing Mortal 3P + 4P and their isolated environments...")
    run("install_mortal.py", str(ROOT / "backends"), env=env)

    print("\n[2/4] Installing Mikiri runtime + 3P/4P model files...")
    run("install_mikiri.py", str(ROOT / "models" / "mikiri"), env=env)

    if sys.platform == "win32":
        print("\n[3/4] Installing Java 21 and the local Epsilon MJAI bridge + 3P/4P snapshots...")
        epsilon_env = install_java21()
        epsilon_env["UV"] = uv
        run("install_epsilon.py", env=epsilon_env)
    else:
        print("\n[3/4] Skipping Epsilon: official release JNI is currently verified on Windows x64 only.")

    print("\n[4/4] Installing PxR in its separate Python environment...")
    run("install_pxr.py", env=env)

    print("\nInstallation complete.")
    print(f"  Mortal weights/runtime: {ROOT / 'backends'}")
    print(f"  Mikiri runtime/weights: {ROOT / 'models' / 'mikiri'}")
    print("The Ensemble bot auto-discovers these files; no backend command paths are required.")
    print(f"  Epsilon runtime/models: {ROOT / 'models' / 'epsilon'}")
    print("Epsilon is available only for local self-play analysis; enable its bot setting to use it.")
    print(f"  PxR runtime: {ROOT / 'models' / 'pxr' / 'runtime'} (or the detected pxr-mahjong Conda environment)")
    print("PxR weights are downloaded to the user cache on first use and are not bundled.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
