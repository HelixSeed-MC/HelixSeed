# Run in PowerShell 7 from a trusted checkout. This only produces local files.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Set-Location (Split-Path $PSScriptRoot -Parent)
$env:HELIXSEED_BETA = '1'
$env:HELIXSEED_STAGE_OPENCL = '1'
$env:HELIXSEED_STAGE_LOCAL_ROOTS = '0'
$env:HELIXSEED_CUDA_OUT = 'dist-beta/runtime/GPULootSeedFinder/target/classes/cuda'
$lock = Get-Content release/runtime-lock.json -Raw | ConvertFrom-Json -AsHashtable
foreach ($file in $lock.Keys) {
    if (!(Test-Path -LiteralPath $file) -and $env:HELIXSEED_INPUTS) {
        $source = Join-Path $env:HELIXSEED_INPUTS $file
        if ((Get-FileHash -LiteralPath $source).Hash -ne $lock[$file]) { throw "Unverified build input $file" }
        New-Item -ItemType Directory -Force -Path (Split-Path $file -Parent) | Out-Null
        Copy-Item -LiteralPath $source -Destination $file
    }
    if ((Get-FileHash -LiteralPath $file).Hash -ne $lock[$file]) { throw "Check runtime-lock.json for $file" }
}
$javaSettings = & java -XshowSettings:properties -version 2>&1 | Out-String
if ($javaSettings -notmatch '(?m)^\s*java\.home = (.+?)\s*$') { throw 'Java home not found' }
$env:JAVA_HOME = $Matches[1].Trim()
if (!(Test-Path "$env:JAVA_HOME/bin/javac.exe")) { throw 'Use a JDK, not a standalone JRE' }
npm.cmd ci --prefix ui-ts --no-audit --no-fund
New-Item -ItemType Directory -Force -Path dist-beta/runtime/native | Out-Null
python release/build_worker.py
$d='dist-beta/runtime/native'
zig c++ -std=c++20 -march=baseline -O3 -DNDEBUG -shared native/scanner_core.cpp -o "$d/scanner_core.dll"
if ($LASTEXITCODE) {exit 1}
zig c++ -std=c++20 -march=baseline -O3 -DNDEBUG native/scanner_native.cpp "$d/scanner_core.lib" -o "$d/scanner_native.exe"
if ($LASTEXITCODE) {exit 1}
zig c++ -std=c++20 -march=baseline -O3 -DNDEBUG native/area.cpp -o "$d/area.exe"
foreach ($version in 1..4) {
    $env:HELIXSEED_PROFILE = "$version"
    python cuda/build_village_climate.py
}
npm.cmd run dist:win --prefix ui-ts
python release/archive.py
python release/smoke.py
& "$PSScriptRoot/smoke-desktop.ps1"
