"""Assemble the Windows portable archive locally. Never publish or upload."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

root = Path(__file__).resolve().parents[1]
dist = root/'dist-beta'
app = dist/'HelixSeed-win32-x64'
res = app/'resources'
version = json.loads((root/'ui-ts/package.json').read_text())['version']
name = f'HelixSeed-{version}-win-x64'
if json.loads((res/'app/package.json').read_text())['version'] != version:
    raise RuntimeError('Rebuild the UI')
if version not in (root/'release/README.txt').read_text():
    raise RuntimeError('Update the beta notes')
for p in ('HelixSeed.exe','resources/update.exe','LICENSE','LICENSES.chromium.html','resources/native/area.map',
          'resources/native/area.exe','resources/native/scanner_native.exe','resources/native/scanner_core.dll',
          'resources/gpu_filter.dll','resources/app/dist/renderer/index.html',
          'resources/GPULootSeedFinder/target/classes/GPULootSeedFinder/LootValidationServer.class',
          *(f'resources/GPULootSeedFinder/target/classes/cuda/village26{i}.dll' for i in range(1,5))):
    if not (app/p).is_file():
        raise FileNotFoundError(p)
for p in ('README.txt','CHANGELOG.txt','THIRD-PARTY.txt'):
    shutil.copyfile(root/'release'/p,app/p)
notice = app/'notices'
notice.mkdir(exist_ok=True)
for p in (root/'release/notices').glob('*.txt'):
    if p.name != 'LattiCG.txt':
        shutil.copyfile(p,notice/p.name)
zig = Path(shutil.which('zig')).parent
for src,dest in [(root/'LICENSE','HelixSeed'),(root/'ui-ts/node_modules/lucide/LICENSE','Lucide'),
                 (root/'cubiomes_26.1.2_fork/src/LICENSE','Cubiomes'),(zig/'LICENSE','Zig'),
                 *((zig/'lib'/lib/'LICENSE.TXT',lib) for lib in ('libcxx','libcxxabi','libunwind'))]:
    shutil.copyfile(src,notice/(dest+'.txt'))
def check(path, data):
    if path.lower().endswith(('.pdb','.lib','.exp','.obj','.log','.pfx','.key','-root.txt','.env','.tmp')):
        raise RuntimeError('Local artifact: '+path)
    if any(v in data for v in (b':\\Users\\',b':/Users/',':\\Users\\'.encode('utf-16le'))):
        raise RuntimeError('Local path: '+path)
files = sorted(p for p in app.rglob('*') if p.is_file())
for p in files:
    check(str(p),p.read_bytes())
    if p.suffix == '.jar':
        with zipfile.ZipFile(p) as jar:
            for entry in jar.namelist():
                if not entry.startswith(('kaptainwutax/','com/google/')):
                    raise RuntimeError('Unexpected dependency: '+entry)
                check(entry,jar.read(entry))
archive = dist/(name+'.zip')
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for p in files:
        z.write(p,name+'/'+p.relative_to(app).as_posix())
with archive.open('rb') as f:
    digest = hashlib.file_digest(f,'sha256').hexdigest()
archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n',encoding='ascii')
print(archive, len(files), digest)
