$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$version = (Get-Content ui-ts/package.json -Raw | ConvertFrom-Json).version
$base = "HelixSeed-$version"
$dist = (Resolve-Path dist-beta).Path
$out = Join-Path $dist "$base-Setup.exe"
$work = Join-Path $dist setup-build
New-Item -ItemType Directory -Force -Path $work | Out-Null
$app = "$base-win-x64.zip"
$source = "$base-source.zip"
$size = (Get-Item "$dist/$app").Length
$mb = [math]::Round($size / 1MB,1)
foreach ($file in @($app,$source)) {
    if ((Get-FileHash "$dist/$file").Hash -ne ((Get-Content "$dist/$file.sha256") -split ' ')[0]) { throw "Checksum failed for $file" }
}
@"
#define VERSION L"$version"
#define APP_ROOT L"$base-win-x64"
#define APP_FILE L"$app"
#define SOURCE_FILE L"$source"
#define APP_HASH L"$((Get-FileHash "$dist/$app").Hash.ToLowerInvariant())"
#define SOURCE_HASH L"$((Get-FileHash "$dist/$source").Hash.ToLowerInvariant())"
#define DOWNLOAD_SIZE L"$mb MiB"
#define MAX_PACKAGE_SIZE $size
"@ | Set-Content "$work/package.h" -Encoding ASCII
Push-Location installer
try {
    zig c++ -std=c++20 -march=baseline -Os -s -DUNICODE -D_UNICODE -DNDEBUG -I $work Setup.cpp Setup.rc -municode '-Wl,--subsystem,windows' -lgdiplus -ldwmapi -lole32 -luuid -lshell32 -lgdi32 -luser32 -lbcrypt -lwinhttp -o "$work/Setup.exe"
    if ($LASTEXITCODE) {throw 'Native setup build failed'}
    Copy-Item "$work/Setup.exe" $out -Force
} finally { Pop-Location }
(Get-FileHash $out).Hash.ToLowerInvariant() + '  ' + (Split-Path $out -Leaf) | Set-Content "$out.sha256" -Encoding ASCII
Get-Item $out | Select-Object Name,Length
