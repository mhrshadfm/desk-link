# Builds the Desk Link PC app (release\DeskLink-PC\DeskLink.exe) and adds a desktop shortcut.
param([switch]$NoShortcut)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$work = Join-Path $root 'build'
$release = Join-Path $root 'release'
New-Item -ItemType Directory -Force $work, $release | Out-Null

$args = @('-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--name', 'DeskLink',
    '--icon', "$root\pc\assets\desklink.ico",
    '--add-data', "$root\web;web",
    '--add-data', "$root\pc\assets;assets",
    '--paths', "$root\pc",
    '--collect-submodules', 'dxcam',
    '--collect-submodules', 'pystray',
    '--hidden-import', 'win32clipboard', '--hidden-import', 'win32api',
    '--exclude-module', 'matplotlib', '--exclude-module', 'pandas', '--exclude-module', 'scipy',
    '--distpath', "$work\dist", '--workpath', "$work\pyi", '--specpath', $work,
    "$root\pc\main.py")
$prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
& python @args 2>&1 | Where-Object { "$_" -match 'ERROR|error:|Building EXE|completed successfully' } | ForEach-Object { Write-Host "$_" }
$code = $LASTEXITCODE; $ErrorActionPreference = $prev
if ($code -ne 0) { throw "PyInstaller failed ($code)" }

$target = Join-Path $release 'DeskLink-PC'
if (Test-Path $target) { Remove-Item -Recurse -Force $target }
Move-Item "$work\dist\DeskLink" $target
$exe = Join-Path $target 'DeskLink.exe'
Write-Host "PC app ready: $exe"

if (-not $NoShortcut) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut((Join-Path $desktop 'Desk Link.lnk'))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $target
    $lnk.IconLocation = "$exe,0"
    $lnk.Description = 'Desk Link - use this PC from your phone'
    $lnk.Save()
    Write-Host "Desktop shortcut: $(Join-Path $desktop 'Desk Link.lnk')"
}
