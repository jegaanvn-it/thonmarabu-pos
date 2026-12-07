$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "build_windows.ps1")
if ($LASTEXITCODE -ne 0) { throw "Standalone application build failed." }
& (Join-Path $PSScriptRoot "build_installer.ps1")
if ($LASTEXITCODE -ne 0) { throw "Windows installer build failed." }
