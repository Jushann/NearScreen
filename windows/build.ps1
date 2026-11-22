param([string]$Python="python",[string]$OutputDirectory="dist")
$ErrorActionPreference="Stop"
$OutputDirectory=[IO.Path]::GetFullPath($OutputDirectory)
Push-Location $PSScriptRoot
try {
    $sslPath=& $Python -c "import pathlib, ssl; print(pathlib.Path(ssl.__file__).with_name('codex-rejected-cas.pem'))"
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect Python SSL runtime" }
    $extra=@()
    if(Test-Path -LiteralPath $sslPath) { $extra=@("--add-data", "${sslPath};.") }
    & $Python -m PyInstaller --noconfirm --onefile --windowed --name NearScreen-1.4-QR --icon (Resolve-Path NearScreen.ico).Path --distpath $OutputDirectory --collect-all customtkinter --collect-all aioice --collect-all dxcam --copy-metadata aiortc @extra host.py
    if ($LASTEXITCODE -ne 0) { throw "Windows build failed" }
}finally{Pop-Location}

