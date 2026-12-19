# Connect this PC's copy of the repo to the shared review data, and start the tools container. Safe to re-run
# (for example after the share's password changes).
#   powershell -ExecutionPolicy Bypass -File docker\connect-share.ps1
# Asks for the share's user name and password, and for administrator approval to create the data link.
# Docker stores that login, unencrypted, in the settings of the yt-review-data volume on this PC.
param(
    [string]$Target = 'Z:\yt-data',  # the shared data folder on its network drive
    [string]$Share = ''  # the same folder as //server/share/folder. Default: worked out from the network drive
)
$root = Split-Path $PSScriptRoot -Parent
$link = Join-Path $root 'data'
Set-Location $PSScriptRoot  # docker compose reads compose.yml and .env (GPU or not) from here
function Stop-Setup($text) { Write-Host "STOPPED: $text" -ForegroundColor Red; exit 1 }

function New-ShareVolume($name, $share, $c) {
    # Returns docker's exit code. Not a plain `docker ...` call: Windows PowerShell breaks arguments that contain
    # quotes or spaces, which a password may. In the mount options a comma is written twice.
    $o = "o=username=$($c.UserName),password=$($c.Password.Replace(',', ',,'))"
    if ($c.Domain) { $o += ",domain=$($c.Domain)" }
    $o += ',vers=3.0,uid=0,gid=0,file_mode=0664,dir_mode=0775,actimeo=0'
    $p = New-Object Diagnostics.ProcessStartInfo (Get-Command docker.exe).Source
    $p.Arguments = "volume create --driver local --opt type=cifs --opt `"device=$share`" --opt `"" +
        ($o -replace '(\\*)"', '$1$1\"') + "`" $name"
    $p.UseShellExecute = $false
    $p.RedirectStandardOutput = $true
    $run = [Diagnostics.Process]::Start($p)
    [void]$run.StandardOutput.ReadToEnd()
    $run.WaitForExit()
    $run.ExitCode
}

docker info *> $null
if ($LASTEXITCODE) { Stop-Setup 'Docker Desktop is not running.' }
if (-not (Test-Path "$Target\log.csv")) { Stop-Setup "$Target\log.csv not found. Is the network drive connected?" }
$item = Get-Item $link -Force -ErrorAction SilentlyContinue
if ($item -and ($item.LinkType -ne 'SymbolicLink' -or $item.Target -ne $Target)) {
    Stop-Setup "$link exists and is not a link to $Target. Move it away first."
}

# 1. The share, as a Docker volume
$drive = Split-Path $Target -Qualifier
$net = Get-CimInstance Win32_NetworkConnection | Where-Object LocalName -eq $drive
if (-not $Share) {
    if (-not $net) { Stop-Setup "$drive is not a network drive. Pass the share with -Share //server/share/folder" }
    $Share = ($net.RemoteName + (Split-Path $Target -NoQualifier)).Replace('\', '/')
}
# Suggest the user name that Windows itself is connected with
$user = $net.UserName -replace '^.*\\', ''
$ask = @{ Message = "Password for $Share (the share's own login, not your Windows PIN)" }
if ($user) { $ask.UserName = $user }
$login = Get-Credential @ask
if (-not $login) { Stop-Setup 'no login given.' }
docker compose down *> $null
docker volume rm yt-review-data *> $null
docker volume create yt-review-venv | Out-Null
if (New-ShareVolume 'yt-review-data' $Share $login.GetNetworkCredential()) { Stop-Setup 'could not create the yt-review-data volume.' }
docker compose build --quiet
if ($LASTEXITCODE) { Stop-Setup 'could not build the tools image.' }
docker run --rm -v yt-review-data:/d yt-review-tools:local sh -c 'test -f /d/log.csv && t=$(mktemp /d/.locks/.write-test.XXXXXX) && rm $t'
if ($LASTEXITCODE) {
    docker volume rm yt-review-data *> $null
    Stop-Setup "Docker could not read and write $Share with that login. Nothing was kept; run this again."
}
Write-Host 'Share: connected'

# 2. The link data -> Z:\yt-data (Windows wants administrator approval for links)
if (-not $item) {
    Start-Process cmd.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "/c mklink /D `"$link`" `"$Target`""
    if (-not (Test-Path "$link\log.csv")) { Stop-Setup "the link $link was not created." }
}
Write-Host "Link: $link -> $Target"

# 3. The container, its Python packages, and .venv/bin commands that run inside it
docker compose up -d
if ($LASTEXITCODE) { Stop-Setup 'the container did not start.' }
docker exec yt-review-tools bash scripts/setup.sh
if ($LASTEXITCODE) { Stop-Setup 'scripts/setup.sh failed.' }
New-Item -ItemType Directory -Force (Join-Path $root '.venv\bin') | Out-Null
foreach ($t in 'python', 'yt-dlp', 'ffmpeg', 'deno') {
    Copy-Item (Join-Path $PSScriptRoot 'shim.sh') (Join-Path $root ".venv\bin\$t") -Force
}
docker exec yt-review-tools .venv/bin/python -I scripts/doctor.py --online
docker exec yt-review-tools .venv/bin/python -I scripts/share.py
