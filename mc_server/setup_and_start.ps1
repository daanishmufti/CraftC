# CraftC Local Minecraft 1.21.4 Server Launcher (Configured for TLauncher / Offline Mode by default).
# - Reuses installed Java 21+ (e.g. OpenJDK 25) or downloads portable Temurin JRE 21 if missing.
# - Automatically resolves and downloads official Mojang Minecraft 1.21.4 server.jar on first run.
# - Automatically writes eula.txt and server.properties (online-mode=false for TLauncher, RCON port 25575,
#   flat world, spawn-protection=0, whitelist off) and syncs build/craftc_pack if compiled.

param(
    [string]$Version = '1.21.4',
    [bool]$Offline = $true,
    [string]$Ram = '2G'
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot

$repoRoot = Split-Path -Parent $PSScriptRoot

# 1) Locate Java 21+ (reuse system Java first, download portable JRE 21 only if missing)
function Get-Java21Plus {
    $sysJava = Get-Command java -ErrorAction SilentlyContinue
    if ($sysJava) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $verOut = (& $sysJava.Source -version 2>&1 | ForEach-Object { $_.ToString() }) -join "`n"
        $ErrorActionPreference = $prevEap
        if ($verOut -match 'version "(\d+)') {
            $major = [int]$Matches[1]
            if ($major -ge 21) { return $sysJava.Source }
        }
    }
    $portable = Get-ChildItem -Path (Join-Path $PSScriptRoot 'jre') -Recurse -Filter 'java.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($portable) { return $portable.FullName }

    Write-Host '[CraftC] Java 21+ not found. Downloading portable Eclipse Temurin Java 21 (~48 MB)...' -ForegroundColor Green
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & curl.exe -fsSL -A "Mozilla/5.0" -o jre.zip 'https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse'
    $ErrorActionPreference = $prevEap
    if ($LASTEXITCODE -ne 0) { throw 'Failed to download portable Java 21.' }
    Expand-Archive jre.zip -DestinationPath jre -Force
    Remove-Item jre.zip -Force
    return (Get-ChildItem -Path .\jre -Recurse -Filter 'java.exe' | Select-Object -First 1).FullName
}

$javaExe = Get-Java21Plus
Write-Host "[CraftC] Using Java runtime: $javaExe" -ForegroundColor Cyan

# 2) Download official Mojang server.jar for $Version (defaults to 1.21.4)
$jarFile = "server-$Version.jar"
if (-not (Test-Path $jarFile)) {
    Write-Host "[CraftC] Resolving official Mojang Minecraft $Version server.jar..." -ForegroundColor Green
    $manifestJson = & curl.exe -fsSL 'https://piston-meta.mojang.com/mc/game/version_manifest_v2.json'
    $manifest = $manifestJson | ConvertFrom-Json
    $targetId = if ($Version -eq 'latest') { $manifest.latest.release } else { $Version }
    $entry = $manifest.versions | Where-Object { $_.id -eq $targetId } | Select-Object -First 1
    if (-not $entry) {
        throw "Minecraft version '$Version' not found in Mojang manifest."
    }
    $verMeta = (& curl.exe -fsSL $entry.url) | ConvertFrom-Json
    $serverUrl = $verMeta.downloads.server.url
    $expectedSha = $verMeta.downloads.server.sha1.ToUpper()

    Write-Host "[CraftC] Downloading Minecraft $targetId server.jar (~52 MB) via curl..." -ForegroundColor Green
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & curl.exe -fL --progress-bar -o $jarFile $serverUrl
    $ErrorActionPreference = $prevEap
    if ($LASTEXITCODE -ne 0) { throw "Failed to download Minecraft $targetId server.jar." }
    $actualSha = (Get-FileHash $jarFile -Algorithm SHA1).Hash.ToUpper()
    if ($actualSha -ne $expectedSha) {
        Remove-Item $jarFile -Force
        throw "SHA1 mismatch on $jarFile (expected $expectedSha, got $actualSha)"
    }
    Write-Host "[CraftC] Verified SHA1 ($actualSha) for Minecraft $targetId." -ForegroundColor Green
}

# 3) Accept EULA automatically
Set-Content -Path 'eula.txt' -Value 'eula=true' -Encoding ASCII

# 4) Write TLauncher-friendly server.properties (online-mode=false, RCON enabled on 25575, flat world)
$onlineVal = if ($Offline) { 'false' } else { 'true' }
$props = @"
# CraftC Local Showcase Server Configuration (Minecraft $Version)
enable-rcon=true
rcon.port=25575
rcon.password=craftc123
broadcast-rcon-to-ops=false
online-mode=$onlineVal
enforce-secure-profile=false
white-list=false
spawn-protection=0
enable-command-block=true
gamemode=survival
difficulty=easy
level-type=minecraft\:flat
generate-structures=false
spawn-monsters=false
spawn-animals=false
spawn-npcs=false
view-distance=8
simulation-distance=6
pause-when-empty-seconds=-1
motd=\u00A7a\u00A7lCraftC Compiler Showcase Server \u00A77(MC $Version)
"@
Set-Content -Path 'server.properties' -Value $props -Encoding ASCII

# 5) Sync compiled CraftC datapack if build/craftc_pack already exists
$builtPack = Join-Path $repoRoot 'build\craftc_pack'
$worldPackDir = Join-Path $PSScriptRoot 'world\datapacks'
New-Item -ItemType Directory -Force -Path $worldPackDir | Out-Null
if (Test-Path $builtPack) {
    $destPack = Join-Path $worldPackDir 'craftc_pack'
    if (Test-Path $destPack) { Remove-Item $destPack -Recurse -Force }
    Copy-Item -Path $builtPack -Destination $destPack -Recurse -Force
    Write-Host '[CraftC] Mounted compiled datapack -> world/datapacks/craftc_pack' -ForegroundColor Green
}

Write-Host ''
Write-Host '==========================================================================' -ForegroundColor Green
Write-Host " Starting CraftC Minecraft $Version Server (TLauncher / Offline=$Offline)" -ForegroundColor Green
Write-Host '  1. Wait until you see: "RCON running on 0.0.0.0:25575"' -ForegroundColor Yellow
Write-Host "  2. In TLauncher, launch Minecraft $Version -> Multiplayer -> Direct Connect" -ForegroundColor Yellow
Write-Host '  3. Enter Server Address:  localhost' -ForegroundColor Yellow
Write-Host '  4. In CraftC IDE, click "Run in Minecraft" or "Deploy Datapack"!' -ForegroundColor Yellow
Write-Host '==========================================================================' -ForegroundColor Green
Write-Host ''

& $javaExe "-Xmx$Ram" -Xms1G -jar $jarFile nogui
