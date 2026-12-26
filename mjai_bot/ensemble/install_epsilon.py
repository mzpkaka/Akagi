"""Install official Epsilon-Prism 4P/3P runtimes and compile Akagi's MJAI bridges.

Requires Python 3.12 and a Java 21 JDK. No Maven or private package registry
credentials are required: the installer uses Epsilon's official release jars.
"""
from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "models" / "epsilon"
RUNTIME = DEST / "runtime"
MODELS = DEST / "models"

RELEASES = {
    "4p": {
        "tag": "epsilon-prism-v760",
        "model": "epsilon-prism-v760.zip",
        "runtime": "epsilon-prism-1.0-SNAPSHOT-all.jar",
        "bridge_source": ROOT / "epsilon_bridge" / "AkagiMjaiBridge4p.java",
        "bridge_class": "com.epsilon.reviewer.AkagiMjaiBridge4p",
    },
    "3p": {
        "tag": "epsilon-prism-3p-u3-v413",
        "model": "epsilon-prism-3p-u3-v413.zip",
        "runtime": "epsilon-prism-3p-1.0-SNAPSHOT-all.jar",
        "bridge_source": ROOT / "epsilon_bridge" / "AkagiMjaiBridge3p.java",
        "bridge_class": "com.epsilon.reviewer.AkagiMjaiBridge3p",
    },
}


def download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and destination.stat().st_size:
        return
    print(f"Downloading {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "Akagi-Epsilon-Installer"})
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as output:
        shutil.copyfileobj(response, output)


def checksum_map(tag: str) -> dict[str, str]:
    url = f"https://github.com/KoutaChan/Epsilon/releases/download/{tag}/SHA256SUMS.txt"
    request = urllib.request.Request(url, headers={"User-Agent": "Akagi-Epsilon-Installer"})
    with urllib.request.urlopen(request, timeout=30) as response:
        lines = response.read().decode("utf-8").splitlines()
    result: dict[str, str] = {}
    for line in lines:
        parts = line.strip().split()
        if len(parts) >= 2:
            result[parts[-1].lstrip("*")] = parts[0].lower()
    return result


def verify(path: Path, expected: str, label: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    actual = digest.hexdigest()
    if actual.lower() != expected.lower():
        raise RuntimeError(f"SHA-256 mismatch for {label}: {actual} != {expected}")
    print(f"Verified SHA-256: {label}")


def download_verified(tag: str, asset: str, destination: Path) -> None:
    download(
        f"https://github.com/KoutaChan/Epsilon/releases/download/{tag}/{asset}",
        destination,
    )
    expected = checksum_map(tag).get(asset)
    if not expected:
        raise RuntimeError(f"Official SHA256SUMS.txt does not list {asset}")
    verify(destination, expected, asset)


def safe_extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            target = (destination / member.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError(f"Unsafe path in archive: {member.filename}")
        bundle.extractall(destination)


def java_tools() -> tuple[str, str, str]:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        bin_dir = Path(java_home) / "bin"
        suffix = ".exe" if os.name == "nt" else ""
        java = str(bin_dir / f"java{suffix}")
        javac = str(bin_dir / f"javac{suffix}")
        jar = str(bin_dir / f"jar{suffix}")
    else:
        java = shutil.which("java")
        javac = shutil.which("javac")
        jar = shutil.which("jar")
    if not java or not javac or not jar:
        raise RuntimeError("Java 21 JDK is required (java, javac and jar must be on PATH).")
    version = subprocess.run([java, "-version"], text=True, capture_output=True, check=False)
    version_text = version.stderr + version.stdout
    if '"21' not in version_text and " version 21" not in version_text:
        raise RuntimeError("Use a Java 21 JDK. Detected: " + version_text.splitlines()[0])
    return java, javac, jar


def compile_bridge(javac: str, jar_tool: str, mode: str, spec: dict) -> None:
    source: Path = spec["bridge_source"]
    if not source.is_file():
        raise RuntimeError(f"Bridge source is missing: {source}")
    runtime_jar = RUNTIME / f"epsilon-prism-{mode}-all.jar"
    classes = RUNTIME / f"classes-{mode}"
    if classes.exists():
        shutil.rmtree(classes)
    classes.mkdir(parents=True)
    subprocess.run(
        [
            javac, "--release", "21", "-encoding", "UTF-8",
            "-cp", str(runtime_jar), "-d", str(classes), str(source),
        ],
        cwd=ROOT,
        check=True,
    )
    bridge_jar = RUNTIME / f"epsilon-akagi-bridge-{mode}.jar"
    if bridge_jar.exists():
        bridge_jar.unlink()
    subprocess.run(
        [jar_tool, "--create", "--file", str(bridge_jar), "-C", str(classes), "."],
        check=True,
    )
    shutil.rmtree(classes)
    print(f"Compiled Epsilon {mode} bridge: {bridge_jar}")


def build_runtime() -> None:
    _, javac, jar_tool = java_tools()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    for mode, spec in RELEASES.items():
        installed = RUNTIME / f"epsilon-prism-{mode}-all.jar"
        download_verified(spec["tag"], spec["runtime"], installed)
        compile_bridge(javac, jar_tool, mode, spec)


def install_model(mode: str, spec: dict) -> None:
    destination = MODELS / mode
    if (destination / "policy.json").is_file() and (destination / "m0" / "model.json").is_file():
        print(f"Epsilon {mode} snapshot already installed.")
        return
    archive = DEST / spec["model"]
    download_verified(spec["tag"], spec["model"], archive)

    unpack = DEST / f"unpack-{mode}"
    if unpack.exists():
        shutil.rmtree(unpack)
    safe_extract(archive, unpack)
    candidates = [
        policy.parent for policy in unpack.rglob("policy.json")
        if (policy.parent / "m0" / "model.json").is_file()
    ]
    if len(candidates) != 1:
        raise RuntimeError(
            f"Expected one Epsilon snapshot (policy.json + m0/model.json) in {spec['model']}; "
            f"found {len(candidates)}"
        )
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(candidates[0], destination)
    shutil.rmtree(unpack)
    print(f"Installed Epsilon {mode} snapshot at {destination}")


def main() -> int:
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Use Python 3.12 to run the Ensemble installer.")
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit(
            "The official Epsilon release jars currently provide a verified Windows x64 "
            "PyTorch JNI runtime only. Install Epsilon on Windows x64."
        )

    DEST.mkdir(parents=True, exist_ok=True)
    build_runtime()
    if "--build-only" in sys.argv[1:]:
        print("Both official Epsilon runtimes and Akagi bridge classes compiled successfully.")
        return 0
    for mode, spec in RELEASES.items():
        install_model(mode, spec)
    print("Epsilon-Prism 3P/4P local analysis bridges and official snapshots are installed.")
    print("Enable the local self-play setting in Akagi before using Epsilon.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
