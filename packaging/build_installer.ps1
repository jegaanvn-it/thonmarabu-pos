param(
    [ValidatePattern('^\d+\.\d+\.\d+([.-][0-9A-Za-z.-]+)?$')]
    [string]$AppVersion = "0.1.0"
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$bundle = Join-Path $projectRoot "dist\ThonmarabuPOS"
if (-not (Test-Path -LiteralPath (Join-Path $bundle "ThonmarabuPOS.exe") -PathType Leaf)) {
    throw "Build the standalone application first with packaging\build_windows.ps1."
}

$compilerCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
)
$compilerCommand = Get-Command ISCC.exe -ErrorAction SilentlyContinue
$compiler = if ($compilerCommand) { $compilerCommand.Source } else {
    $compilerCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
}
if (-not $compiler) {
    throw "Inno Setup 6 is not installed. Install it, then rerun packaging\build_installer.ps1."
}

Set-Location -LiteralPath $projectRoot
& $compiler "/dAppVersion=$AppVersion" (Join-Path $PSScriptRoot "thonmarabu_pos.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }
$installer = Join-Path $projectRoot "dist\installer\ThonmarabuPOS_Setup.exe"
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
    throw "Inno Setup completed without creating the expected installer."
}
Write-Host "Windows installer created at $installer"
