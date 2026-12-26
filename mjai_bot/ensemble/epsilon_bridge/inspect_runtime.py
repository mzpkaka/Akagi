from pathlib import Path
import zipfile

runtime = Path(__file__).resolve().parents[1] / "models" / "epsilon" / "runtime"
for jar in sorted(runtime.glob("epsilon-prism-*-all.jar")):
    with zipfile.ZipFile(jar) as archive:
        matches = [
            name for name in archive.namelist()
            if "libdjl_torch" in name or "pytorch-jni" in name or "libtorch" in name
        ]
    print(jar.name, matches[:30])
