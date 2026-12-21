"""Optional precompilation for physical loot. Run with Java 25 after Maven package."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parent / "benchmarks"))
os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import runtime


def main():
    source = root / "src/main/resources/VanillaChest264.java"
    target = root / "target/classes/chest264"
    with tempfile.TemporaryDirectory() as work:
        subprocess.run(["javac", "--release", "25", "-proc:none", "-cp", runtime(),
                        "-d", work, source], check=True)
        target.mkdir(parents=True, exist_ok=True)
        for file in Path(work).glob("VanillaChest264*.class"):
            shutil.copyfile(file, target / file.name)
        shutil.copyfile(source, target / source.name)


if __name__ == "__main__":
    main()
