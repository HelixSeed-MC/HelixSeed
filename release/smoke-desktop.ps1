$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../dist-beta/HelixSeed-win32-x64").Path
$profilePath = Join-Path ([IO.Path]::GetTempPath()) ("helix-smoke-" + [guid]::NewGuid())
$exe = Join-Path $root 'HelixSeed.exe'
$proc = Start-Process -FilePath $exe -ArgumentList ('--user-data-dir="' + $profilePath + '"') -WindowStyle Hidden -WorkingDirectory $root -PassThru
try {
    for ($i=0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 500
        if ($proc.HasExited) { throw "Electron exited early" }
        $worker = Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id) AND Name='scanner_native.exe'"
        if ($worker -and $worker.ExecutablePath -eq (Join-Path $root 'resources/native/scanner_native.exe')) {
            Write-Output 'Desktop opened with fresh settings and launched the packaged scanner.'
            return
        }
    }
    throw "Desktop startup timed out"
} finally {
    if (!$proc.HasExited) {
        [void]$proc.CloseMainWindow()
        if (!$proc.WaitForExit(5000)) { $proc.Kill($true) }
    }
}
