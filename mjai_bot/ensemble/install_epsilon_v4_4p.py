"""Install official Epsilon-Prism v4 4-player variants without touching legacy 3P/4P files."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EPSILON = ROOT / "models" / "epsilon"
RUNTIME = EPSILON / "runtime"
DOWNLOADS = RUNTIME / "v4-downloads"
MODEL_ROOT = EPSILON / "models" / "4p-v4"
TAG = "epsilon-prism-4p-v4.0"
BASE_URL = f"https://github.com/KoutaChan/Epsilon/releases/download/{TAG}"

ASSETS = {
    "attack": (
        "epsilon-prism-v4.0-attack.zip",
        "8cc0ea87cc29abf066ef5ed64f79d4543fb7f10e25cbba998acb8e588c04cf3e",
    ),
    "balance": (
        "epsilon-prism-v4.0-balance.zip",
        "daaa68b32baf8c421fbaa2eb75a05a1087972d9b6c6f934e4979fd0bca789fab",
    ),
    "defence": (
        "epsilon-prism-v4.0-defence.zip",
        "7e6b3d094a7e1b9f91988c50d1d185b81328b56cb4929c7d8035e048f1bdf817",
    ),
}
JAR_ASSET = "epsilon-prism-1.0-SNAPSHOT-all.jar"
JAR_SHA256 = "64083a11383d651e9e024012b3bd0b872f817780dd06a05123612bedf5fcb5a4"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download_verified(asset: str, expected: str) -> Path:
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    target = DOWNLOADS / asset

    if target.is_file() and sha256(target).lower() == expected:
        print(f"[verified cache] {asset}")
        return target

    if target.exists():
        backup = target.with_name(
            target.name + f".invalid-{time.strftime('%Y%m%d-%H%M%S')}"
        )
        target.rename(backup)
        print(f"[preserved invalid cache] {backup.name}")

    url = f"{BASE_URL}/{asset}"
    print(f"[download] {url}")
    request = urllib.request.Request(
        url, headers={"User-Agent": "Akagi-Epsilon-v4-Installer"}
    )
    temporary = target.with_suffix(target.suffix + ".part")
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            with temporary.open("wb") as output:
                shutil.copyfileobj(response, output)
        actual = sha256(temporary).lower()
        if actual != expected:
            raise RuntimeError(
                f"SHA-256 mismatch for {asset}: expected {expected}, got {actual}"
            )
        temporary.replace(target)
    except Exception:
        if temporary.exists():
            temporary.unlink()
        raise

    print(f"[verified] {asset}")
    return target


def valid_snapshot(path: Path) -> bool:
    return (
        (path / "policy.json").is_file()
        and (path / "m0" / "model.json").is_file()
        and (path / "m0" / "weights.bin").is_file()
    )


def safe_extract_variant(archive: Path, variant: str) -> Path:
    source_name = f"epsilon-prism-v4.0-{variant}"
    staging = MODEL_ROOT / f".{variant}.staging"
    target = MODEL_ROOT / variant

    if valid_snapshot(target):
        print(f"[already installed] {variant}")
        return target

    MODEL_ROOT.mkdir(parents=True, exist_ok=True)
    if staging.exists():
        backup = staging.with_name(
            staging.name + f".backup-{time.strftime('%Y%m%d-%H%M%S')}"
        )
        staging.rename(backup)
        print(f"[preserved staging] {backup}")

    staging.mkdir(parents=True)
    root = staging.resolve()

    try:
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            for member in members:
                destination = (staging / member.filename).resolve()
                if destination != root and root not in destination.parents:
                    raise RuntimeError(f"Unsafe archive path: {member.filename}")
            bundle.extractall(staging)

        extracted = staging / source_name
        if not valid_snapshot(extracted):
            raise RuntimeError(
                f"{variant} archive is missing policy.json or model weights"
            )

        if target.exists():
            backup = target.with_name(
                target.name + f".backup-{time.strftime('%Y%m%d-%H%M%S')}"
            )
            target.rename(backup)
            print(f"[preserved previous target] {backup}")

        extracted.rename(target)
        print(f"[installed] {variant} -> {target}")
        return target
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def main() -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)

    print("Installing Epsilon-Prism v4.0 (4-player only)")
    print(f"Legacy 3P models and bridges will not be modified.")
    print(f"Model destination: {MODEL_ROOT}")

    jar_path = RUNTIME / "epsilon-prism-v4.0-all.jar"
    downloaded_jar = download_verified(JAR_ASSET, JAR_SHA256)
    if downloaded_jar != jar_path:
        if jar_path.exists() and sha256(jar_path).lower() != JAR_SHA256:
            backup = jar_path.with_name(
                jar_path.name + f".backup-{time.strftime('%Y%m%d-%H%M%S')}"
            )
            jar_path.rename(backup)
            print(f"[preserved previous runtime] {backup}")
        if not jar_path.exists():
            shutil.copy2(downloaded_jar, jar_path)
    if sha256(jar_path).lower() != JAR_SHA256:
        raise RuntimeError("Installed v4 runtime JAR failed SHA-256 verification")
    print(f"[verified runtime] {jar_path}")

    for variant, (asset, expected) in ASSETS.items():
        archive = download_verified(asset, expected)
        safe_extract_variant(archive, variant)

    bridge_source = ROOT / "epsilon_bridge" / "AkagiMjaiBridge4pV4.java"
    bridge_jar = RUNTIME / "epsilon-akagi-bridge-4p-v4.jar"
    jdk_root = RUNTIME / "jdk"
    javac_candidates = list(jdk_root.glob("**/javac.exe"))
    jar_candidates = list(jdk_root.glob("**/jar.exe"))
    if not bridge_source.is_file():
        raise FileNotFoundError(f"Missing v4 bridge source: {bridge_source}")
    if not javac_candidates or not jar_candidates:
        raise FileNotFoundError("Bundled JDK 21 javac.exe / jar.exe not found")

    javac = javac_candidates[0]
    jar_tool = jar_candidates[0]
    build_root = RUNTIME / f"v4-bridge-build-{time.strftime('%Y%m%d-%H%M%S')}"
    classes = build_root / "classes"
    temporary_jar = build_root / "epsilon-akagi-bridge-4p-v4.jar"
    build_root.mkdir(parents=True, exist_ok=False)
    try:
        classes.mkdir()
        print(f"[compile bridge] {bridge_source.name}")
        subprocess.run(
            [
                str(javac),
                "-encoding", "UTF-8",
                "-cp", str(jar_path),
                "-d", str(classes),
                str(bridge_source),
            ],
            check=True,
            cwd=ROOT,
        )
        subprocess.run(
            [
                str(jar_tool),
                "--create",
                "--file", str(temporary_jar),
                "-C", str(classes), ".",
            ],
            check=True,
            cwd=ROOT,
        )
        if not temporary_jar.is_file() or temporary_jar.stat().st_size == 0:
            raise RuntimeError("Compiled v4 bridge JAR is missing or empty")

        if bridge_jar.exists():
            backup = bridge_jar.with_name(
                bridge_jar.name + f".backup-{time.strftime('%Y%m%d-%H%M%S')}"
            )
            bridge_jar.rename(backup)
            print(f"[preserved previous v4 bridge] {backup}")
        temporary_jar.replace(bridge_jar)
        print(f"[compiled bridge] {bridge_jar}")
    finally:
        if build_root.exists():
            shutil.rmtree(build_root)

    print("\nEpsilon-Prism v4.0 4P assets are installed and verified.")
    print(f"Runtime JAR: {jar_path}")
    for variant in ASSETS:
        print(f"{variant}: {MODEL_ROOT / variant}")
    print("No 3P files or legacy bridge files were changed.")


if __name__ == "__main__":
    main()
