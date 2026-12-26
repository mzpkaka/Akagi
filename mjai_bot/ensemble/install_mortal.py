"""Install official Akagi Mortal 4P/3P subprocess backends.

Requires Python 3.12 and uv. The two official release archives are kept in
separate folders because their model weights and libriichi builds differ.
"""
from __future__ import annotations
import hashlib, json, os, platform, shutil, subprocess, sys, urllib.request, zipfile
from pathlib import Path

API = "https://api.github.com/repos/shinkuan/Akagi-MjaiBot-Mortal/releases/tags/v0.1.0"
ASSETS = {
    "4p": ("release4p.zip", "sha256:757d3cceca9212e7f88e7614157bd404dd8dee682d3007428f66e02d2f6ff670"),
    "3p": ("release3p.zip", "sha256:6890345121062f2d21c3c8e688f7c641a9e92ec2ca79122be8f9cd62ebdbcf3d"),
}

def download(url: str, dest: Path, digest: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Akagi-Three-Model-Installer"})
    with urllib.request.urlopen(req, timeout=90) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out)
    expected = digest.split(":", 1)[1]
    actual = hashlib.sha256(dest.read_bytes()).hexdigest()
    if actual.lower() != expected.lower():
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 mismatch for {dest.name}")

def extract_safe(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as zf:
        for item in zf.infolist():
            target = (destination / item.filename).resolve()
            if root not in target.parents and target != root:
                raise RuntimeError(f"Unsafe archive path: {item.filename}")
        zf.extractall(destination)

def main() -> int:
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Mortal's published libriichi wheels require Python 3.12.")
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        raise SystemExit("uv was not found. Run this from Akagi's environment or install uv first.")
    root = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else Path("backends").resolve()
    req = urllib.request.Request(API, headers={"User-Agent": "Akagi-Three-Model-Installer"})
    with urllib.request.urlopen(req, timeout=30) as response:
        release = json.load(response)
    urls = {a["name"]: a["browser_download_url"] for a in release.get("assets", [])}

    for mode, (asset, digest) in ASSETS.items():
        if asset not in urls:
            raise SystemExit(f"Official Mortal release asset not found: {asset}")
        dest = root / f"mortal-{mode}"
        marker = dest / ".akagi-mortal-installed"
        if marker.is_file():
            print(f"Already installed: {dest}")
            continue
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        archive = root / asset
        print(f"Downloading {asset}...")
        download(urls[asset], archive, digest)
        print(f"Extracting {asset}...")
        extract_safe(archive, dest)
        archive.unlink()
        if not (dest / "bot.py").is_file() or not (dest / "mortal.pth").is_file():
            raise RuntimeError(f"{asset} did not contain bot.py and mortal.pth")
        print(f"Installing Mortal {mode} Python environment (PyTorch download may be large)...")
        subprocess.run([uv, "sync", "--project", str(dest), "--python", "3.12"], check=True)
        marker.write_text(release["tag_name"], encoding="utf-8")

    py = "python.exe" if platform.system() == "Windows" else "python"
    for mode in ("4p", "3p"):
        dest = root / f"mortal-{mode}"
        interpreter = dest / ".venv" / ("Scripts" if platform.system() == "Windows" else "bin") / py
        print(f"Mortal {mode} command: \"{interpreter}\" \"{dest / 'bot.py'}\"")
    print("Paste the commands into Akagi → Bots → Ensemble → Mortal 4P/3P command.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
