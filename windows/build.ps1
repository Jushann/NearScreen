param([string]$Python="python",[string]$OutputDirectory="dist")
$ErrorActionPreference="Stop"
$OutputDirectory=[IO.Path]::GetFullPath($OutputDirectory)
Push-Location $PSScriptRoot
try {
    $sslPath=& $Python -c "import pathlib, ssl; print(pathlib.Path(ssl.__file__).with_name('codex-rejected-cas.pem'))"
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect Python SSL runtime" }
    $native=Join-Path $PSScriptRoot "build/native"
    New-Item -ItemType Directory -Force -Path $native | Out-Null
    & g++ -O3 -std=c++17 -static -shared hdr_capture.cpp -o "$native/NearHdr.dll" -ld3d11 -ldxgi -ld3dcompiler -lole32 -luuid
    if ($LASTEXITCODE -ne 0) { throw "HDR capture build failed" }
    & g++ -O2 -static -std=c++17 -finput-charset=UTF-8 privacy_guard.cpp -o "$native/PrivacyGuard.exe" -lgdi32 -luser32 -ldwmapi
    if ($LASTEXITCODE -ne 0) { throw "Privacy guard build failed" }
    $extra=@("--add-binary","$native/NearHdr.dll;.","--add-binary","$native/PrivacyGuard.exe;.")
    if(Test-Path -LiteralPath $sslPath) { $extra+=@("--add-data", "${sslPath};.") }
    $adbDir=& $Python -c "from importlib.util import find_spec; from pathlib import Path; print(Path(find_spec('adbutils').origin).parent/'binaries')"
    foreach($name in @("adb.exe","AdbWinApi.dll","AdbWinUsbApi.dll")){
        $file=(Resolve-Path (Join-Path $adbDir $name)).Path
        $extra+=@("--add-data","${file};platform-tools")
    }
    & $Python -m PyInstaller --noconfirm --onefile --windowed --add-data "NearScreen.ico;." --add-data "../android/assets/mascot.webp;." --name NearScreen --icon (Resolve-Path NearScreen.ico).Path --distpath $OutputDirectory --collect-all customtkinter --collect-all aioice --collect-all imageio_ffmpeg --collect-all dxcam --copy-metadata aiortc @extra host.py
    if ($LASTEXITCODE -ne 0) { throw "Windows build failed" }
}finally{Pop-Location}

