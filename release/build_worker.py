"""Compile the desktop Java worker with a pinned subset of the Maven cache."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]
src = root / 'GPULootSeedFinder/src/main'
out = root / 'dist-beta/runtime/GPULootSeedFinder/target'
out.mkdir(parents=True, exist_ok=True)
cache = Path(os.environ.get('HELIXSEED_M2', Path.home()/'.m2/repository'))
lock = json.loads((root/'release/java-deps.json').read_text())
with tempfile.TemporaryDirectory() as work:
    jar = Path(work)/'GPULootSeedFinder-1.0-SNAPSHOT.jar'
    with zipfile.ZipFile(jar, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, digest in lock.items():
            dep = cache/name
            if hashlib.sha256(dep.read_bytes()).hexdigest() != digest:
                raise RuntimeError(f'Dependency differs from the reviewed build: {name}')
            with zipfile.ZipFile(dep) as source:
                for entry in source.namelist():
                    if entry.endswith('.class') and entry.startswith(('kaptainwutax/', 'com/google/gson/', 'com/google/errorprone/')):
                        bundle.writestr(entry, source.read(entry))
    classes = Path(work)/'classes'
    subprocess.run(['javac','--release','25','-proc:none','-encoding','UTF-8',
                    '-d',classes,'-cp',jar,'-sourcepath',src/'java',
                    src/'java/GPULootSeedFinder/LootValidationServer.java',
                    src/'java/GPULootSeedFinder/loot12111/AreaSlice.java'],check=True)
    for p in (src/'resources').iterdir():
        if p.is_file():
            shutil.copyfile(p,classes/p.name)
    shutil.copytree(classes,out/'classes',dirs_exist_ok=True)
    shutil.copyfile(jar,out/jar.name)
