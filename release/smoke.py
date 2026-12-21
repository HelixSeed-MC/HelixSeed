"""Verify the ZIP outside the repository with no development PATH or game profile."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]
version = json.loads((root/'ui-ts/package.json').read_text())['version']
archive = root/'dist-beta'/f'HelixSeed-{version}-win-x64.zip'
java = shutil.which('java')
with archive.open('rb') as f:
    if hashlib.file_digest(f,'sha256').hexdigest() != archive.with_suffix('.zip.sha256').read_text().split()[0]:
        raise RuntimeError('Bad checksum')
with tempfile.TemporaryDirectory(prefix='HelixSeed beta ') as tmp:
    work = Path(tmp)
    with zipfile.ZipFile(archive) as z:
        z.extractall(work)
    res = work/archive.stem/'resources'
    env = {k:v for k,v in os.environ.items() if k.upper() in
           ('WINDIR','SYSTEMROOT','COMSPEC','SYSTEMDRIVE','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','PROGRAMDATA')}
    for key in ['TEMP','TMP','APPDATA','LOCALAPPDATA','USERPROFILE']:
        (work/key).mkdir()
        env[key]=str(work/key)
    env['PATH']=env['SystemRoot' if 'SystemRoot' in env else 'SYSTEMROOT']+r'\System32'
    worker = subprocess.run([java,'-cp','target/classes;target/GPULootSeedFinder-1.0-SNAPSHOT.jar',
                            'GPULootSeedFinder.LootValidationServer'],cwd=res/'GPULootSeedFinder',
                            input='PING\nQUIT\n',env=env,timeout=60,capture_output=True,text=True,check=True)
    if worker.stdout.splitlines()!=['READY','PONG','BYE']:
        raise RuntimeError(worker.stdout+worker.stderr)
    print('Isolated Java worker ready',flush=True)
    env['JDK_JAVA_OPTIONS']='--no-jvm-allowed'
    subprocess.run([sys.executable,root/'benchmarks/verify_stronghold_settings.py','--resources',res,
                    '--mode','mixed'],cwd=work,env=env,timeout=150,check=True)
    query={'constraints':[{'id':'v1','structure':'village','mode':'mixed','within':{'anchor':'origin','radius':64}},
                          {'id':'p1','structure':'ruined_portal','mode':'mixed','within':{'anchor':'origin','radius':64}}]}
    args=[res/'native/scanner_native.exe','--mc-version','26.4','--scan-mode','mixed','--query-json',json.dumps(query),
          '--start','0','--count','100000','--max-print','10','--stream-seeds','--completeness','exact',
          '--batch-size','balanced','--output-mode','lift64','--save-txt',work/'seeds.txt']
    result=subprocess.run(args,cwd=res,env=env,capture_output=True,text=True,timeout=120)
    if result.returncode:
        raise RuntimeError(result.stderr[-1200:])
    last=[json.loads(l[12:]) for l in result.stdout.splitlines() if l.startswith('UI_PROGRESS ')][-1]
    matches=(work/'seeds.txt').read_text().split()
    expected = {10748,13951,16933,35223,38217,51269,71824,86849,88930,94243}
    if len(matches) != len(expected) or set(map(int,matches)) != expected:
        raise RuntimeError(f'Unexpected seed list: {matches[:20]}')
    preview = subprocess.run([res/'native/area.exe'],cwd=res,env=env,input='warm\n',text=True,
                             capture_output=True,timeout=60,check=True)
    if preview.stdout.strip() != 'ready':
        raise RuntimeError('Preview worker failed')
    if not last['done'] or not matches or not last['lossless_ok'] or last['output_cap_drops']:
        raise RuntimeError(last)
    print('100,000 seeds,',len(matches),'matches, no output drops',flush=True)
