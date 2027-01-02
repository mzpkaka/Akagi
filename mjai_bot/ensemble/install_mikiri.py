"""Download the official Mikiri CLI and 3p/4p model packages.

Run with Python 3.12+ on Windows x64 or Linux x64:
    python install_mikiri.py [destination]
When installed in the default Ensemble directory, the adapter discovers the
CLI and model files automatically; no paths need to be entered in Akagi.
"""
from __future__ import annotations
import hashlib, json, platform, shutil, sys, tarfile, urllib.request, zipfile
from pathlib import Path

RELEASE = "v2613"
RELEASE_BASE = f"https://github.com/nanomena/mikiri/releases/download/{RELEASE}"

def download(url: str, dest: Path, expected_digest: str | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "Akagi-Three-Model-Installer"})
    with urllib.request.urlopen(request, timeout=60) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out)
    if expected_digest:
        algorithm, expected = expected_digest.split(":", 1)
        if algorithm.lower() != "sha256":
            raise RuntimeError(f"Unsupported release digest: {expected_digest}")
        actual = hashlib.sha256(dest.read_bytes()).hexdigest()
        if actual.lower() != expected.lower():
            dest.unlink(missing_ok=True)
            raise RuntimeError(f"SHA-256 mismatch for {dest.name}")

def safe_extract_zip(archive: Path, root: Path) -> None:
    root_resolved = root.resolve()
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            target = (root / member.filename).resolve()
            if root_resolved not in target.parents and target != root_resolved:
                raise RuntimeError(f"Unsafe archive path: {member.filename}")
        zf.extractall(root)

def safe_extract_tar(archive: Path, root: Path) -> None:
    root_resolved = root.resolve()
    with tarfile.open(archive, "r:gz") as tf:
        for member in tf.getmembers():
            target = (root / member.name).resolve()
            if root_resolved not in target.parents and target != root_resolved:
                raise RuntimeError(f"Unsafe archive path: {member.name}")
        tf.extractall(root, filter="data")

def main() -> int:
    system, machine = platform.system(), platform.machine().lower()
    if machine not in ("amd64", "x86_64"):
        raise SystemExit("Official Mikiri runtime asset in this installer supports x64 only.")
    if system == "Windows":
        runtime_asset = "Mikiri-2613-win-x64.zip"
        executable = "mikiri-cli.exe"
    elif system == "Linux":
        runtime_asset = "Mikiri-2613-linux-x64.tar.gz"
        executable = "mikiri-cli"
    else:
        raise SystemExit("Official Mikiri runtime asset in this installer supports Windows x64 and Linux x64.")

    dest = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else Path("models/mikiri").resolve()
    runtime_dir, model_dir = dest / "runtime", dest / "models"
    required = [runtime_asset, "riichi-4p-2613.safetensors", "riichi-4p-H-2613.safetensors", "riichi-3p-2613.safetensors", "MODEL-LICENSE.txt"]

    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / runtime_asset
    runtime_dir.mkdir(parents=True, exist_ok=True)
    existing_cli = next(iter(runtime_dir.rglob(executable)), None)
    if existing_cli is not None:
        print(f"Runtime already present: {existing_cli}")
    else:
        print(f"Downloading {runtime_asset}...")
        download(f"{RELEASE_BASE}/{runtime_asset}", archive)
        try:
            if runtime_asset.endswith(".zip"):
                safe_extract_zip(archive, runtime_dir)
            else:
                safe_extract_tar(archive, runtime_dir)
        finally:
            archive.unlink(missing_ok=True)

    model_dir.mkdir(parents=True, exist_ok=True)
    for name in required[1:]:
        target = dest / name if name == "MODEL-LICENSE.txt" else model_dir / name
        digest = "sha256:cc3edb79e24d804e14a33300029aba920b00d701b7e6d000c56cbc04f65d90d1" if name == "riichi-4p-H-2613.safetensors" else None
        if target.exists():
            if digest:
                expected = digest.split(":", 1)[1].lower()
                actual = hashlib.sha256(target.read_bytes()).hexdigest().lower()
                if actual != expected:
                    raise RuntimeError(
                        f"SHA-256 mismatch for existing {target}. "
                        "The file was not modified; replace it with the official release file."
                    )
                print(f"Verified existing file: {target}")
            else:
                print(f"Already present: {target}")
            continue
        print(f"Downloading {name}...")
        download(f"{RELEASE_BASE}/{name}", target, digest)

    matches = list(runtime_dir.rglob(executable))
    if not matches:
        raise SystemExit(f"Archive extracted, but {executable} was not found under {runtime_dir}")
    cli = matches[0]
    if system == "Linux":
        cli.chmod(cli.stat().st_mode | 0o111)
    print("\nMikiri installed; the Ensemble adapter will auto-discover these files:")
    print(f"  CLI: {cli}")
    print(f"  4-player A/B/C model: {model_dir / 'riichi-4p-2613.safetensors'}")
    print(f"  4-player H model: {model_dir / 'riichi-4p-H-2613.safetensors'}")
    print(f"  3-player model: {model_dir / 'riichi-3p-2613.safetensors'}")
    print("  Bot profile: selectable A/B/C/H in Akagi settings")
    print("Keep MODEL-LICENSE.txt with the downloaded model files.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
