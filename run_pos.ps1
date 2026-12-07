$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$projectPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $projectPython -PathType Leaf) {
    & $projectPython -m app.main
    exit $LASTEXITCODE
}

$pythonLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pythonLauncher) {
    & py -3.12 -m app.main
    exit $LASTEXITCODE
}

throw "Python 3.12 was not found. Install dependencies in .venv or install Python 3.12 with the Windows launcher."
