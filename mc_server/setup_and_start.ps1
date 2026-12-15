# CraftC demo server: downloads Minecraft 26.4 server + Java 25 (first run only), installs the
# Python packages CraftC needs, then starts the server with RCON on port 25575.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'          # makes Invoke-WebRequest much faster
Set-Location $PSScriptRoot

$jar = 'server.jar'
$sha = '61082A6D523BB729AE1E775A0C3C74BDEE576C27'
if (-not (Test-Path $jar) -or (Get-FileHash $jar -Algorithm SHA1).Hash -ne $sha) {
    Write-Host 'Downloading Minecraft 26.4 server.jar (64 MB) from Mojang...' -ForegroundColor Green
    Invoke-WebRequest "https://piston-data.mojang.com/v1/objects/$($sha.ToLower())/server.jar" -OutFile $jar -UseBasicParsing
}

$java = Get-ChildItem .\jre -Recurse -Filter java.exe -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $java) {
    Write-Host 'Downloading portable Java 25 (Eclipse Temurin JRE, about 50 MB)...' -ForegroundColor Green
    Invoke-WebRequest 'https://api.adoptium.net/v3/binary/latest/25/ga/windows/x64/jre/hotspot/normal/eclipse' -OutFile jre.zip -UseBasicParsing
    Expand-Archive jre.zip -DestinationPath jre -Force
    Remove-Item jre.zip
    $java = Get-ChildItem .\jre -Recurse -Filter java.exe | Select-Object -First 1
}

Write-Host 'Installing CraftC Python packages (ply, mcrcon)...' -ForegroundColor Green
$py = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
& $py -m pip install --quiet ply mcrcon

Write-Host "Starting Minecraft server with $($java.FullName)" -ForegroundColor Green
Write-Host 'Wait for "RCON running on 0.0.0.0:25575", then join localhost in Minecraft 26.4.' -ForegroundColor Yellow
& $java.FullName -Xmx2G -Xms1G -jar $jar nogui
