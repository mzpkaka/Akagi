"""Install a local Epsilon-Prism MJAI bridge and its official 3P/4P snapshots.

Requires Python 3.12 and a Java 21 JDK. Epsilon is built from a pinned
upstream source commit; its GPL-3.0 source is downloaded, not vendored.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "models" / "epsilon"
RUNTIME = DEST / "runtime"
SOURCE = DEST / "source"
MODELS = DEST / "models"

EPSILON_COMMIT = "107d297de7495ccc34b1bea1c05ca1691a89c0bc"
SOURCE_URL = (
    "https://github.com/KoutaChan/Epsilon/archive/"
    f"{EPSILON_COMMIT}.zip"
)
BRIDGE_SOURCE = ROOT / "epsilon_bridge" / "AkagiMjaiBridge.java"

RELEASES = {
    "4p": (
        "epsilon-prism-v760",
        "epsilon-prism-v760.zip",
    ),
    "3p": (
        "epsilon-prism-3p-u3-v413",
        "epsilon-prism-3p-u3-v413.zip",
    ),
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
    java = shutil.which("java")
    javac = shutil.which("javac")
    jar = shutil.which("jar")
    if not java or not javac or not jar:
        raise RuntimeError("Java 21 JDK is required (java, javac and jar must be on PATH).")
    version = subprocess.run(
        [java, "-version"], text=True, capture_output=True, check=False
    )
    version_text = version.stderr + version.stdout
    if '"21' not in version_text and " version 21" not in version_text:
        raise RuntimeError("Use a Java 21 JDK. Detected: " + version_text.splitlines()[0])
    return java, javac, jar


def source_tree() -> Path:
    marker = SOURCE / ".akagi-epsilon-commit"
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == EPSILON_COMMIT:
        roots = [path for path in SOURCE.iterdir() if path.is_dir() and (path / "pom.xml").is_file()]
        if roots:
            return roots[0]

    SOURCE.mkdir(parents=True, exist_ok=True)
    archive = DEST / "epsilon-source.zip"
    download(SOURCE_URL, archive)
    safe_extract(archive, SOURCE)
    roots = [path for path in SOURCE.iterdir() if path.is_dir() and (path / "pom.xml").is_file()]
    if len(roots) != 1:
        raise RuntimeError(f"Could not identify the Epsilon source root in {SOURCE}")
    marker.write_text(EPSILON_COMMIT + "\n", encoding="utf-8")
    return roots[0]


def build_runtime() -> None:
    java, javac, jar = java_tools()
    upstream = source_tree()
    source_target = upstream / "epsilon-reviewer" / "backend" / "src" / "main" / "java" / "com" / "epsilon" / "reviewer" / "AkagiMjaiBridge.java"
    source_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BRIDGE_SOURCE, source_target)

    wrapper = upstream / ("mvnw.cmd" if os.name == "nt" else "mvnw")
    if not wrapper.is_file():
        raise RuntimeError("Epsilon Maven wrapper is missing from the downloaded source.")
    if os.name != "nt":
        wrapper.chmod(wrapper.stat().st_mode | 0o111)
    command = [str(wrapper), "-q", "-pl", "epsilon-reviewer/backend", "-am", "-DskipTests", "package"]
    if os.name == "nt":
        command = ["cmd", "/c", *command]
    print("Building the Epsilon Reviewer runtime (first build can take several minutes)...")
    subprocess.run(command, cwd=upstream, check=True)

    epsilon_jar = upstream / "epsilon-reviewer" / "backend" / "target" / "epsilon-reviewer-all.jar"
    if not epsilon_jar.is_file():
        raise RuntimeError(f"Epsilon build did not produce {epsilon_jar}")

    RUNTIME.mkdir(parents=True, exist_ok=True)
    installed_epsilon_jar = RUNTIME / "epsilon-reviewer.jar"
    shutil.copy2(epsilon_jar, installed_epsilon_jar)

    classes = RUNTIME / "bridge-classes"
    if classes.exists():
        shutil.rmtree(classes)
    classes.mkdir(parents=True)
    classpath = str(installed_epsilon_jar)
    subprocess.run(
        [javac, "--release", "21", "-encoding", "UTF-8", "-cp", classpath,
         "-d", str(classes), str(BRIDGE_SOURCE)],
        cwd=ROOT,
        check=True,
    )
    bridge_jar = RUNTIME / "epsilon-akagi-bridge.jar"
    if bridge_jar.exists():
        bridge_jar.unlink()
    subprocess.run([jar, "--create", "--file", str(bridge_jar), "-C", str(classes), "."], check=True)
    shutil.rmtree(classes)
    print(f"Built bridge: {bridge_jar}")


def install_model(mode: str, tag: str, asset: str) -> None:
    destination = MODELS / mode
    if (destination / "policy.json").is_file() and (destination / "m0" / "model.json").is_file():
        print(f"Epsilon {mode} snapshot already installed.")
        return
    archive = DEST / f"{asset}"
    download(f"https://github.com/KoutaChan/Epsilon/releases/download/{tag}/{asset}", archive)
    checksums = checksum_map(tag)
    expected = checksums.get(asset)
    if not expected:
        raise RuntimeError(f"Official SHA256SUMS.txt does not list {asset}")
    verify(archive, expected, asset)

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
            f"Expected one Epsilon snapshot (policy.json + m0/model.json) in {asset}; "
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
    if os.name != "nt" and sys.platform != "linux":
        raise SystemExit("The Epsilon bridge installer currently supports Windows and Linux.")
    if os.name != "nt" and os.uname().machine not in ("x86_64", "amd64"):
        raise SystemExit("The Epsilon bridge installer currently supports x86_64 Linux.")
    if os.name == "nt":
        import platform
        if platform.machine().lower() not in ("amd64", "x86_64"):
            raise SystemExit("The Epsilon bridge installer currently supports Windows x64.")

    if not BRIDGE_SOURCE.is_file():
        raise SystemExit(f"Bridge source is missing: {BRIDGE_SOURCE}")

    DEST.mkdir(parents=True, exist_ok=True)
    build_runtime()
    if "--build-only" in sys.argv[1:]:
        print("Epsilon bridge build completed; model downloads were skipped.")
        return 0
    for mode, (tag, asset) in RELEASES.items():
        install_model(mode, tag, asset)
    print("Epsilon-Prism local analysis bridge and both official snapshots are installed.")
    print("Configure epsilon_device if you want to use a GPU; CPU is the default.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
