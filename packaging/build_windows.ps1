$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location -LiteralPath $projectRoot

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "Install uv before building. The exact dependency versions are recorded in uv.lock."
}

uv sync --frozen --no-dev --group release
if ($LASTEXITCODE -ne 0) { throw "Locked Windows dependency installation failed." }

$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
& $python (Join-Path $projectRoot "tools\create_icon.py")
if ($LASTEXITCODE -ne 0) { throw "Application icon generation failed." }

$pythonBase = (& $python -c "import sys; print(sys.base_prefix)").Trim()
$originalPath = $env:PATH
try {
    # Keep host application runtimes from leaking unrelated DLLs into the frozen bundle.
    $env:PATH = @(
        (Join-Path $projectRoot ".venv\Scripts"),
        $pythonBase,
        (Join-Path $pythonBase "DLLs"),
        (Join-Path $env:SystemRoot "System32"),
        $env:SystemRoot,
        (Join-Path $env:SystemRoot "System32\Wbem"),
        (Join-Path $projectRoot ".venv\Lib\site-packages\PySide6"),
        (Join-Path $projectRoot ".venv\Lib\site-packages\shiboken6")
    ) -join ";"
    & $python -m PyInstaller `
        --noconfirm --clean `
        --distpath (Join-Path $projectRoot "dist") `
        --workpath (Join-Path $projectRoot "build\pyinstaller") `
        (Join-Path $projectRoot "packaging\thonmarabu_pos.spec")
} finally {
    $env:PATH = $originalPath
}
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$bundle = Join-Path $projectRoot "dist\ThonmarabuPOS"
$executable = Join-Path $bundle "ThonmarabuPOS.exe"
$qwindows = Get-ChildItem -LiteralPath $bundle -Filter "qwindows.dll" -Recurse -File |
    Select-Object -First 1
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw "ThonmarabuPOS.exe was not created."
}
if (-not $qwindows) {
    throw "Qt Windows platform plugin qwindows.dll is missing from the bundle."
}
$qtPrintSupportFiles = Get-ChildItem -LiteralPath $bundle -Recurse -File |
    Where-Object { $_.Name -in @("QtPrintSupport.pyd", "Qt6PrintSupport.dll") }
if ($qtPrintSupportFiles) {
    throw "Physical printer support is deferred; Qt PrintSupport must not be bundled."
}
if (-not (Test-Path -LiteralPath (Join-Path $bundle "_internal\alembic.ini"))) {
    throw "alembic.ini is missing from the frozen bundle."
}
if (-not (Test-Path -LiteralPath (Join-Path $bundle "_internal\migrations\versions"))) {
    throw "Alembic migration files are missing from the frozen bundle."
}
if (-not (Test-Path -LiteralPath (Join-Path $bundle "_internal\assets\thonmarabu_pos.ico"))) {
    throw "The application icon is missing from the frozen bundle."
}
$version = (Get-Item -LiteralPath $executable).VersionInfo
if ($version.ProductName -ne "THONMARABU SUVIGAARA UNAVAGAM POS") {
    throw "Windows executable version metadata is missing or has the wrong product name."
}
Write-Host "Standalone onedir application built at $bundle"
Write-Host "Verified Qt Windows platform plugin: $($qwindows.FullName)"
Write-Host "Verified no Qt PrintSupport dependency is bundled."
