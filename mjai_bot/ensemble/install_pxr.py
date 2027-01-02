"""Install PxR into an isolated Python environment.

On Windows, Akagi ships CPython 3.12 wheels for the native PxR and yamawake
extensions. Those packages must never fall back to source builds on user PCs.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCAL_ENV = ROOT / "models" / "pxr" / "runtime" / ".venv"
WHEELHOUSE = ROOT / "wheelhouse" / "pxr"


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


def run(command: list[str], *, cwd: Path = ROOT) -> None:
    subprocess.run(command, cwd=cwd, check=True)


def main() -> int:
    python = configured_python()
    if python is None:
        python = local_python()
        if not python.is_file():
            uv = os.environ.get("UV") or shutil.which("uv")
            if not uv:
                raise RuntimeError("uv is required to create the isolated PxR Python environment.")
            LOCAL_ENV.parent.mkdir(parents=True, exist_ok=True)
            run([uv, "venv", "--seed", "--python", "3.12", str(LOCAL_ENV)])

    version = subprocess.check_output(
        [str(python), "-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))"],
        text=True,
    ).strip()
    major_minor = tuple(int(part) for part in version.split(".")[:2])
    if major_minor < (3, 12):
        raise RuntimeError(f"PxR requires Python 3.12 or later; selected interpreter is {version}: {python}")
    if os.name == "nt" and major_minor != (3, 12):
        raise RuntimeError(
            f"Akagi's bundled Windows PxR wheels require CPython 3.12; "
            f"selected interpreter is {version}: {python}"
        )

    check_code = (
        "import importlib.metadata as m; "
        "from pxr_mahjong.paths import default_model; "
        "assert m.version('pxr-mahjong') == '1.1.0'; "
        "assert m.version('yamawake') == '0.21.1'; "
        "assert default_model() == 'pxr_7M_v1.3'; "
        "print('pxr-mahjong:', m.version('pxr-mahjong')); "
        "print('yamawake:', m.version('yamawake')); "
        "print('default model:', default_model())"
    )
    probe = subprocess.run(
        [str(python), "-c", check_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if probe.returncode == 0:
        print(f"PxR runtime is up to date: {python}")
        print(probe.stdout.strip())
        return 0

    command = [str(python), "-m", "pip", "install"]
    if os.name == "nt":
        wheels = sorted(WHEELHOUSE.glob("*.whl"))
        yamawake = [p for p in wheels if p.name.startswith("yamawake-0.21.1-cp312-cp312-win_amd64")]
        pxr = [p for p in wheels if p.name.startswith("pxr_mahjong-1.1.0-cp312-cp312-win_amd64")]
        if not yamawake or not pxr:
            raise RuntimeError(
                "Bundled Windows wheels missing or incompatible. "
                f"Expected yamawake 0.21.1 and pxr-mahjong 1.1.0 for CPython 3.12 win_amd64 in: {WHEELHOUSE}."
            )
        command.extend([
            f"--find-links={WHEELHOUSE}",
            "--only-binary=yamawake,pxr-mahjong",
        ])

    command.extend([
        "pxr-mahjong==1.1.0",
        "-f", "https://shintarominami.github.io/pxr-mahjong",
    ])
    print(f"Installing pxr-mahjong 1.1.0 into {python}...")
    run(command)
    run([str(python), "-c", check_code])
    print("PxR runtime installed and verified. Model weights download to the user cache on first use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
