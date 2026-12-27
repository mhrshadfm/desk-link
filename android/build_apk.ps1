# Builds DeskLink.apk with the Android SDK build-tools directly (no Gradle).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "$env:LOCALAPPDATA\Android\Sdk" }
$bt = Get-ChildItem "$sdk\build-tools" | Sort-Object { [version]($_.Name -replace '[^\d.]', '') } | Select-Object -Last 1
$bt = $bt.FullName
$androidJar = "$sdk\platforms\android-34\android.jar"
if (-not (Test-Path $androidJar)) { $androidJar = (Get-ChildItem "$sdk\platforms\*\android.jar" | Select-Object -Last 1).FullName }
$out = Join-Path $root 'build'
$release = Join-Path (Split-Path $root -Parent) 'release'
$version = '1.1.0'
$versionCode = 2

function Invoke-Step($exe, [string[]]$argList) {
    # Tools print notes on stderr; only the exit code decides success.
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & $exe @argList 2>&1 | ForEach-Object { Write-Host "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    if ($code -ne 0) { throw "$exe failed with exit code $code" }
}

Write-Host "build-tools: $bt"
Write-Host "android.jar: $androidJar"
if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force "$out\gen", "$out\classes", "$out\dex", "$out\assets", $release | Out-Null

# 1. Web client -> assets
Copy-Item -Path (Join-Path (Split-Path $root -Parent) 'web\*') -Destination "$out\assets" -Recurse

# 2. Resources + manifest
Invoke-Step "$bt\aapt2.exe" @('compile', '--dir', "$root\res", '-o', "$out\res.zip")
Invoke-Step "$bt\aapt2.exe" @('link', '-I', $androidJar, '--manifest', "$root\AndroidManifest.xml",
    '-A', "$out\assets", '--java', "$out\gen", '-o', "$out\base.apk", "$out\res.zip",
    '--min-sdk-version', '26', '--target-sdk-version', '34',
    '--version-code', "$versionCode", '--version-name', $version, '--auto-add-overlay')

# 3. Java -> classes -> dex
$sources = @(Get-ChildItem -Recurse "$root\src", "$out\gen" -Filter *.java | ForEach-Object { $_.FullName })
Invoke-Step 'javac' (@('-nowarn', '-encoding', 'UTF-8', '--release', '8', '-Xlint:-options',
    '-classpath', $androidJar, '-d', "$out\classes") + $sources)
$classes = @(Get-ChildItem -Recurse "$out\classes" -Filter *.class | ForEach-Object { $_.FullName })
Invoke-Step "$bt\d8.bat" (@('--release', '--min-api', '26', '--lib', $androidJar, '--output', "$out\dex") + $classes)

# 4. Add classes.dex (keeping resources.arsc uncompressed), align, sign
$py = @'
import sys, zipfile
src, dex, dst = sys.argv[1:4]
with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
    for item in zin.infolist():
        zout.writestr(item, zin.read(item.filename), compress_type=item.compress_type)
    zout.write(dex, "classes.dex", compress_type=zipfile.ZIP_DEFLATED)
'@
$pyFile = "$out\merge.py"
Set-Content -Path $pyFile -Value $py -Encoding UTF8
Invoke-Step 'python' @('-I', $pyFile, "$out\base.apk", "$out\dex\classes.dex", "$out\unaligned.apk")
Invoke-Step "$bt\zipalign.exe" @('-P', '16', '-f', '4', "$out\unaligned.apk", "$out\aligned.apk")

$ks = Join-Path $root 'desklink-release.jks'
$propsFile = Join-Path $root 'keystore.properties'
if (-not (Test-Path $ks)) {
    $pass = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 24 | ForEach-Object { [char]$_ })
    Invoke-Step 'keytool' @('-genkeypair', '-keystore', $ks, '-alias', 'desklink', '-keyalg', 'RSA', '-keysize', '2048',
        '-validity', '10000', '-storepass', $pass, '-keypass', $pass, '-dname', 'CN=DeskLink, O=DeskLink')
    Set-Content -Path $propsFile -Value "password=$pass" -Encoding ASCII
}
$pass = ((Get-Content $propsFile) -replace '^password=', '').Trim()
$apk = Join-Path $release 'DeskLink.apk'
Invoke-Step "$bt\apksigner.bat" @('sign', '--ks', $ks, '--ks-key-alias', 'desklink', '--ks-pass', "pass:$pass",
    '--key-pass', "pass:$pass", '--out', $apk, "$out\aligned.apk")
Invoke-Step "$bt\apksigner.bat" @('verify', $apk)
Write-Host "APK ready: $apk ($([math]::Round((Get-Item $apk).Length / 1KB)) KB)"
