import hashlib, json, subprocess, zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
def git(*args):
    return subprocess.check_output(["git", *args], cwd=root)

tree = git("write-tree").decode().strip()
version = json.loads(git("show", f"{tree}:ui-ts/package.json"))["version"]
name = f"HelixSeed-{version}-source"
out = root / "dist-beta"
out.mkdir(exist_ok=True)
archive = out / f"{name}.zip"
with TemporaryDirectory(dir=out) as work:
    candidate = Path(work) / archive.name
    git("archive", "--format=zip", f"--prefix={name}/", f"--output={candidate}",
        tree, "--", ".", ":(exclude,glob)**/*.class")
    with zipfile.ZipFile(candidate) as bundle:
        members = set(bundle.namelist())
        required = ("LICENSE", "installer/HelixSeedInstaller.cpp", "native/scanner_native.cpp",
                    "ui-ts/package-lock.json")
        if bundle.testzip() or any(f"{name}/{path}" not in members for path in required):
            raise RuntimeError("The source ZIP is incomplete or corrupt.")
        excluded = {".exe", ".dll", ".class", ".pdb", ".jar", ".obj", ".lib", ".zip"}
        if any(Path(path).suffix.lower() in excluded for path in members):
            raise RuntimeError("The source ZIP contains a build artifact.")
    with candidate.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    candidate.replace(archive)
archive.with_suffix(".zip.sha256").write_text(f"{checksum}  {archive.name}\n", encoding="ascii")
print(archive)
