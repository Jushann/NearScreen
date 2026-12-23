param(
    [Parameter(Mandatory=$true)][string]$KeyStore,
    [Parameter(Mandatory=$true)][string]$Alias
)
$ErrorActionPreference = 'Stop'
function Invoke-Build([string]$Command, [array]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command exited with $LASTEXITCODE" }
}
$KeyStore = (Resolve-Path -LiteralPath $KeyStore).Path
$tools = Join-Path $env:ANDROID_HOME 'build-tools/35.0.0'
$platform = Join-Path $env:ANDROID_HOME 'platforms/android-35/android.jar'
$jdk = Join-Path $env:JAVA_HOME 'bin'
Push-Location $PSScriptRoot
try {
    $out = Join-Path 'build' ([guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force "$out/classes","$out/dex" | Out-Null
    Invoke-Build "$jdk/javac.exe" @('-encoding','UTF-8','--release','8','-cp',("$platform;lib/zxing-core-3.5.3.jar"),'-d',"$out/classes",'Controller.java','UsbControl.java','CodecSupport.java','TextSync.java','HdrOutput.java','DocumentStore.java')
    Invoke-Build "$jdk/jar.exe" @('cf',"$out/ui.jar",'-C',"$out/classes",'.')
    Invoke-Build "$tools/d8.bat" @('--min-api','26','--lib',$platform,'--output',"$out/dex","$out/ui.jar","lib/zxing-core-3.5.3.jar")
    Invoke-Build "$tools/aapt2.exe" @('compile','--dir','res','-o',"$out/resources.zip")
    Invoke-Build "$tools/aapt2.exe" @('link',"$out/resources.zip",'-I',$platform,'--manifest','AndroidManifest.xml','-A','assets','-o',"$out/base.apk")
    Invoke-Build "$jdk/jar.exe" @('uf',"$out/base.apk",'-C',"$out/dex",'classes.dex')
    Invoke-Build "$tools/zipalign.exe" @('-f','4',"$out/base.apk","$out/aligned.apk")
    $passArgs = @()
    if ($env:NEARSCREEN_KEYSTORE_PASSWORD) { $passArgs = @('--ks-pass','env:NEARSCREEN_KEYSTORE_PASSWORD') }
    Invoke-Build "$tools/apksigner.bat" (@('sign','--v4-signing-enabled','false','--ks',$KeyStore,'--ks-key-alias',$Alias) + $passArgs + @('--out',"$out/NearScreen.apk","$out/aligned.apk"))
    Invoke-Build "$tools/apksigner.bat" @('verify','--verbose',"$out/NearScreen.apk")
    Write-Output (Resolve-Path "$out/NearScreen.apk")
} finally { Pop-Location }
