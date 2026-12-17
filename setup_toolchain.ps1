# Bootstraps Python packages (ply, mcrcon) and NASM x86-64 (via MSYS2 / fast CDN / portable fallback).
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot

$py = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
Write-Host '[CraftC] Ensuring Python packages (ply, mcrcon) are installed...' -ForegroundColor Cyan
& $py -m pip install --quiet --no-warn-script-location -r requirements.txt

$localNasm = Join-Path $PSScriptRoot 'tools\nasm\nasm.exe'
$msysNasm  = 'C:\msys64\mingw64\bin\nasm.exe'
$sysNasm   = Get-Command nasm -ErrorAction SilentlyContinue

if (-not $sysNasm -and -not (Test-Path $msysNasm) -and -not (Test-Path $localNasm)) {
    $pacman = 'C:\msys64\usr\bin\pacman.exe'
    if (Test-Path $pacman) {
        Write-Host '[CraftC] Installing mingw-w64-x86_64-nasm via MSYS2 pacman...' -ForegroundColor Green
        & $pacman -S --noconfirm --needed mingw-w64-x86_64-nasm
    }
}

$sysNasm = Get-Command nasm -ErrorAction SilentlyContinue
if (-not $sysNasm -and -not (Test-Path $msysNasm) -and -not (Test-Path $localNasm)) {
    Write-Host '[CraftC] Downloading portable NASM 2.16.03 from fast MSYS2 CDN...' -ForegroundColor Green
    $toolsDir = Join-Path $PSScriptRoot 'tools'
    $nasmDir  = Join-Path $toolsDir 'nasm'
    New-Item -ItemType Directory -Force -Path $nasmDir | Out-Null
    $pkgPath = Join-Path $toolsDir 'nasm.pkg.tar.zst'
    & curl.exe -fSL --connect-timeout 10 --max-time 60 -o $pkgPath 'https://repo.msys2.org/mingw/mingw64/mingw-w64-x86_64-nasm-2.16.03-1-any.pkg.tar.zst'
    & tar.exe -xf $pkgPath -C $toolsDir
    Copy-Item -Path (Join-Path $toolsDir 'mingw64\bin\nasm.exe') -Destination $localNasm -Force
    Remove-Item (Join-Path $toolsDir 'mingw64') -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item $pkgPath -Force -ErrorAction SilentlyContinue
}

$nasmExe = if ($sysNasm) { $sysNasm.Source } elseif (Test-Path $msysNasm) { $msysNasm } else { $localNasm }
Write-Host "[CraftC] NASM ready: $(& $nasmExe -v)" -ForegroundColor Green
