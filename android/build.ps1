# ImgSeal Android - manual build chain (no Gradle required)
#
# NOTE: keep this file pure ASCII. PowerShell 5.1 reads .ps1 as ANSI when there
#       is no BOM, and non-ASCII comments corrupt the parser ("Unexpected token").
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File build.ps1
#   powershell -ExecutionPolicy Bypass -File build.ps1 -VerName 1.1 -VerCode 2
#
# Prerequisites:
#   - JDK 17 on PATH or JAVA_HOME set
#   - Android SDK with build-tools + one platform jar:
#       set ANDROID_SDK_ROOT=C:\Android\sdk
#   - If ANDROID_SDK_ROOT is unset, -Sdk <path> can be passed instead.
#
# Signing:
#   Release keystore is optional. Provide all three environment variables
#       IMGSEAL_KS / IMGSEAL_KS_ALIAS / IMGSEAL_KS_PASS
#   to sign with your own key. Otherwise a local debug keystore (debug.jks) is
#   generated on first run so the build still produces an installable APK.
#   debug.jks is gitignored - never commit a keystore.

param(
    [string]$Sdk = $env:ANDROID_SDK_ROOT,
    [string]$Jdk = $env:JAVA_HOME,
    [string]$BuildTools = '35.0.0',
    [string]$Platform = 'android-29',
    [string]$MinSdk = '29',
    [string]$TargetSdk = '29',
    [int]$VerCode = 0,
    [string]$VerName = '2.2.4',
    [string]$ApkName = ''
)

$ErrorActionPreference = 'Stop'

$proj = $PSScriptRoot
# Version code follows the same rule as .github/workflows/build.yml:
# v2.2.4 -> 224, so local builds and CI releases stay installable on top of each other.
if ($VerCode -le 0) { $VerCode = [int]($VerName -replace '\.', '') }
if (-not $ApkName) { $ApkName = "imgseal_v$VerName.apk" }

# --- resolve toolchain -------------------------------------------------------
if (-not $Sdk) {
    throw 'Android SDK not found. Set ANDROID_SDK_ROOT or pass -Sdk <path>.'
}
if (-not $Jdk) {
    $j = Get-Command java -ErrorAction SilentlyContinue
    if (-not $j) { throw 'JDK not found. Set JAVA_HOME or put java on PATH.' }
    $Jdk = Split-Path (Split-Path $j.Source -Parent) -Parent
}

$bt  = Join-Path $Sdk "build-tools\$BuildTools"
$jar = Join-Path $Sdk "platforms\$Platform\android.jar"

if (-not (Test-Path $bt))  { throw "build-tools missing: $bt" }
if (-not (Test-Path $jar)) { throw "android.jar missing: $jar  (install platform $Platform)" }

$out = Join-Path $proj 'out'
$dex = Join-Path $proj 'dex'
$cls = Join-Path $proj 'classes'

# --- clean -------------------------------------------------------------------
foreach ($d in @($cls, $dex, $out)) {
    if (Test-Path $d) {
        Get-ChildItem $d -Force -ErrorAction SilentlyContinue |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    }
}
New-Item -ItemType Directory -Path $cls, $dex, $out -Force | Out-Null

# --- compile -----------------------------------------------------------------
$files = Get-ChildItem (Join-Path $proj 'src') -Recurse -Filter *.java |
         ForEach-Object { $_.FullName }
if ($files.Count -eq 0) { throw 'no java sources found' }
"javac: $($files.Count) file(s)"
& (Join-Path $Jdk 'bin\javac.exe') -encoding UTF-8 -source 8 -target 8 -nowarn `
    -classpath $jar -d $cls $files
if ($LASTEXITCODE -ne 0) { throw 'javac failed' }

# --- dex ---------------------------------------------------------------------
$classes = Get-ChildItem $cls -Recurse -Filter *.class | ForEach-Object { $_.FullName }
"d8: $($classes.Count) class(es)"
& (Join-Path $bt 'd8.bat') --lib $jar --min-api $MinSdk --release --output $dex $classes
if ($LASTEXITCODE -ne 0) { throw 'd8 failed' }

# --- package -----------------------------------------------------------------
$linkArgs = @(
    '-o', (Join-Path $out 'base.apk'),
    '--manifest', (Join-Path $proj 'AndroidManifest.xml'),
    '-I', $jar,
    '--min-sdk-version', $MinSdk,
    '--target-sdk-version', $TargetSdk,
    '--version-code', "$VerCode",
    '--version-name', "$VerName"
)
& (Join-Path $bt 'aapt2.exe') link @linkArgs
if ($LASTEXITCODE -ne 0) { throw 'aapt2 link failed' }

Push-Location $dex
& (Join-Path $bt 'aapt.exe') add (Join-Path $out 'base.apk') classes.dex | Out-Null
Pop-Location

& (Join-Path $bt 'zipalign.exe') -f -p 4 (Join-Path $out 'base.apk') (Join-Path $out 'aligned.apk')
if ($LASTEXITCODE -ne 0) { throw 'zipalign failed' }

# --- sign --------------------------------------------------------------------
$ks    = $env:IMGSEAL_KS
$alias = $env:IMGSEAL_KS_ALIAS
$ksPass = $env:IMGSEAL_KS_PASS

if (-not ($ks -and $alias -and $ksPass)) {
    $ks    = Join-Path $proj 'imgseal-debug.jks'
    $alias = 'imgseal'
    $ksPass = 'android'
    if (-not (Test-Path $ks)) {
        "creating debug keystore: $ks"
        & (Join-Path $Jdk 'bin\keytool.exe') -genkeypair -keystore $ks -alias $alias `
            -keyalg RSA -keysize 2048 -validity 10000 `
            -storepass $ksPass -keypass $ksPass `
            -dname 'CN=ImgSeal Debug, O=ImgSeal, C=CN'
        if ($LASTEXITCODE -ne 0) { throw 'keytool failed' }
    }
    "signing with DEBUG key (self-signed, not for release)"
} else {
    "signing with release keystore: $ks"
}

& (Join-Path $bt 'apksigner.bat') sign `
    --ks $ks --ks-key-alias $alias `
    --ks-pass "pass:$ksPass" --key-pass "pass:$ksPass" `
    --v1-signing-enabled true --v2-signing-enabled true `
    --out (Join-Path $out $ApkName) (Join-Path $out 'aligned.apk')
if ($LASTEXITCODE -ne 0) { throw 'sign failed' }

# --- report ------------------------------------------------------------------
$apk = Get-Item (Join-Path $out $ApkName)
"OK  $($apk.Length) bytes  ->  $($apk.FullName)   (v$VerName / code $VerCode)"
