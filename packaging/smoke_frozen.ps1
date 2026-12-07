$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$bundle = Join-Path $projectRoot "dist\ThonmarabuPOS"
$executable = Join-Path $bundle "ThonmarabuPOS.exe"
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw "Build the standalone application before running this smoke test."
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "The development Python environment is needed to prepare the disposable test database."
}

$profileRoot = Join-Path $projectRoot ("build\smoke-profile-" + [guid]::NewGuid().ToString("N"))
$databasePath = Join-Path $profileRoot "data\empty-pos.db"
New-Item -ItemType Directory -Path (Split-Path -Parent $databasePath) -Force | Out-Null
$helper = Join-Path $projectRoot "tools\prepare_frozen_smoke_db.py"
$oldLocalAppData = $env:LOCALAPPDATA
$oldDatabasePath = $env:THONMARABU_DATABASE_PATH
$oldPath = $env:PATH
try {
    $env:LOCALAPPDATA = $profileRoot
    $env:THONMARABU_DATABASE_PATH = $databasePath
    & $python $helper
    if ($LASTEXITCODE -ne 0) { throw "Could not prepare the disposable launch database." }

    # The launched process receives only Windows system tools on PATH; it must use its bundled Python.
    $env:PATH = "$env:WINDIR\System32;$env:WINDIR"
    $stdoutPath = Join-Path $profileRoot "frozen-launch.stdout.log"
    $stderrPath = Join-Path $profileRoot "frozen-launch.stderr.log"
    $process = Start-Process -FilePath $executable -WorkingDirectory $bundle `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath
    Start-Sleep -Seconds 20
    if ($process.HasExited) {
        throw "Frozen application exited during startup with code $($process.ExitCode). Review $stdoutPath and $stderrPath"
    }
    Stop-Process -Id $process.Id -Force
    Write-Host "Frozen application remained running for 20 seconds against the disposable current-head database."
    Write-Host "Runtime PATH contained no Python installation. No printer job was sent."
}
finally {
    $env:LOCALAPPDATA = $oldLocalAppData
    $env:THONMARABU_DATABASE_PATH = $oldDatabasePath
    $env:PATH = $oldPath
    if (Test-Path -LiteralPath $profileRoot -PathType Container) {
        $resolvedProfile = (Resolve-Path -LiteralPath $profileRoot).Path
        $resolvedBuild = (Resolve-Path -LiteralPath (Join-Path $projectRoot "build")).Path
        if (-not $resolvedProfile.StartsWith(
            ($resolvedBuild + [IO.Path]::DirectorySeparatorChar),
            [StringComparison]::OrdinalIgnoreCase
        )) {
            throw "Refusing to remove a smoke-test profile outside the build directory."
        }
        Remove-Item -LiteralPath $resolvedProfile -Recurse -Force
    }
}
