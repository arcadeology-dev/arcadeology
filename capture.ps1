# Cattura con il plugin spritegrab. Tre modalita':
#
#   Demo (attract mode) headless:
#     .\capture.ps1 -Game gng -Frames 12000 -Name gng_attract
#
#   Registrazione di una partita (giochi tu, video+audio a velocita' normale, nessuna cattura):
#     .\capture.ps1 -Game gng -Record gng_play4 [-AutoCheat [-Level N] [-Weapon N]]
#     -> crea <MAME>\inp\gng_play4.inp (+ gng_play4.sgcheat.json se -AutoCheat)
#
#   Rigiocata headless della partita registrata con cattura attiva:
#     .\capture.ps1 -Game gng -Playback gng_play4
#     -> sessione in sessions\gng_play4. I cheat automatici vengono riapplicati da soli se la registrazione li usava.
#
# -AutoCheat: cheat deterministici da local\<gioco>\cheats.lua (o games\<gioco>\cheats.lua) (vite/tempo infiniti, invincibilita'), applicati
#             identici in registrazione e rigiocata. -Level: livello/round di partenza (gng 1-7, bublbobl 1-100).
#             -Weapon: arma (solo gng, 0-4). -Super: modalita' 'Super' (solo bublbobl: nemici e colori diversi).
#             -Plane: aereo (solo 19xx: 0 Lightning, 1 Sinden, 2 Mosquito). 19xx: -Level 1-7.
# -SampleEvery N -SamplePhase P: campiona le share sparse del gioco (CPS-2: :gfxram, :cps_a_regs) ai frame
#             P, P+N, ... (19xx: 60/59, cosi' ogni screenshot ogni 300 frame ha il campione al frame precedente).
# -Cheat:     motore cheat di MAME (menu Tab). ATTENZIONE: i cheat attivati dal menu NON sono nel .inp e
#             mandano fuori sincrono la rigiocata. Preferire -AutoCheat.
param(
  [string]$Game = "gng",
  [int]$Frames = 12000,
  [int]$ShotEvery = 300,
  [string]$Name = "",
  [string]$Record = "",
  [string]$Playback = "",
  [switch]$Cheat,
  [switch]$AutoCheat,
  [int]$Level = 0,
  [int]$Weapon = -1,
  [int]$Plane = -1,
  [switch]$Super,
  [string]$Script = "",
  [switch]$Video,
  [switch]$Force,
  [string]$Mame = (Join-Path (Split-Path $PSScriptRoot -Parent) "MAME"),   # default: a MAME folder next to the project
  [string]$RomPath = "",
  # Sparse sampling of the board's sampled shares (e.g. CPS-2 :gfxram): every N frames from frame Phase.
  [int]$SampleEvery = 0,
  [int]$SamplePhase = 0,
  [string]$SampleWindows = "",
  # Large per-frame shares marked 'sparse_shares' in the plugin (CPS-2 object RAM): saved every N frames from Phase.
  [int]$ShareEvery = 0,
  [int]$SharePhase = 1,
  # Per-frame CPU reads "tag@cpu:address:size[,...]"; default: the level byte of the game profile
  [string]$Reads = $null,
  # Last frame of the capture, also for -Playback (a stretch of a recorded game: -SharePhase = first frame)
  [int]$Until = 0,
  # No screenshots before this frame (a stretch: only its own frames)
  [int]$ShotFrom = 0,
  # -CleanNvram: a capture without inputs (demo) from an EMPTY NVRAM, so it can be played again identically later
  # (Extract animations); noted in <session>\capture.json {"clean_nvram": true}
  [switch]$CleanNvram,
  # A cartridge from a software list (homebrew built with ngdevkit): -Machine neogeo -Media cart1 -HashPath <folder
  # with the list>; -Game is then the cartridge name (sessions and profiles use it, the manifest too: SG_SETNAME)
  [string]$Machine = "",
  [string]$Media = "cart1",
  [string]$HashPath = "",
  # -MediaFile <path>: load the cartridge from this file (e.g. "Gods (Europe).zip", recognised by its checksum)
  # instead of looking up -Game in the software list; -Game stays the name used for sessions and the manifest
  [string]$MediaFile = ""
)
$root = $PSScriptRoot      # the program: mame_probe\, mame_plugin\, games\ (community profiles)
# The user's data: local\ (own profiles) and sessions\. The app sets SG_DATA_ROOT (portable build:
# the data folder); from the sources it is the project folder, like the program.
$dataRoot = if ($env:SG_DATA_ROOT) { $env:SG_DATA_ROOT } else { $root }
# No idle sleep while this script runs (cleared automatically when it ends). The laptop lid action still applies.
try {
  Add-Type -Namespace SG -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);' -ErrorAction Stop
} catch {}
try { [SG.Power]::SetThreadExecutionState(0x80000001) | Out-Null } catch {}
if ($Machine) {
  $mediaArg = if ($MediaFile) { $MediaFile } else { $Game }
  $margs = @($Machine, "-$Media", $mediaArg, "-skip_gameinfo")
  if ($HashPath) { $margs += @("-hashpath", $HashPath) }
  $env:SG_SETNAME = $Game
} else {
  $margs = @($Game, "-skip_gameinfo")
  $env:SG_SETNAME = ""         # always set, so nothing leaks from an earlier run
}
if ($Cheat) { $margs += "-cheat" }
if ($RomPath) { $margs += @("-rompath", $RomPath) }

# Record and playback start from an EMPTY NVRAM (fresh temporary -nvram_directory), so a replay matches the recording
# even if other runs changed the game's saved state in between (mslug: a tour wrote a new high score table, the
# attract mode changed and the user's replay desynced from frame 909). Recordings made this way carry
# inp\<name>.sgmeta.json {"clean_nvram": true}; older ones are played back with MAME's normal NVRAM as before.
function New-CleanNvram([string]$name) {
  $dir = Join-Path $Mame "inp\$name.nvram_tmp"
  if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
  New-Item -ItemType Directory -Force $dir | Out-Null
  return $dir
}

# Game data file: local\<set>\<name> (the user's profiles) wins over games\<set>\<name> (community profiles).
function Find-GameFile([string]$name) {
  foreach ($layer in "local", "games") {
    $base = if ($layer -eq "local") { $dataRoot } else { $root }
    $path = Join-Path $base "$layer\$Game\$name"
    if (Test-Path $path) { return $path }
  }
  return $null
}

# Per-frame CPU reads for the plugin (SG_READS) from the game profile: the level byte (level_addr, else
# auto_tour.level_addr) groups the sheets by level. -Reads overrides; always set so nothing leaks from earlier runs.
function Get-ProfileReads {
  $profilePath = Find-GameFile "profile.json"
  if (-not $profilePath) { return "" }
  $profileData = Get-Content $profilePath -Raw | ConvertFrom-Json
  $address = $profileData.level_addr
  if (-not $address -and $profileData.auto_tour) { $address = $profileData.auto_tour.level_addr }
  if ($address) { return "level@:maincpu:${address}:1" }
  return ""
}

# Owner of every sprite (plugin SG_SPRITE_OWNER) from the profile's sprite_owner: the game's sprite list in RAM
# and the CPU register pointing to the object that writes each entry (Gunstar Heroes: 0xFFE000, 80 x 8, A5).
function Get-ProfileSpriteOwner {
  $profilePath = Find-GameFile "profile.json"
  if (-not $profilePath) { return "" }
  $owner = (Get-Content $profilePath -Raw | ConvertFrom-Json).sprite_owner
  if (-not $owner) { return "" }
  $cpu = if ($owner.cpu) { $owner.cpu } else { ":maincpu" }
  return "${cpu}:$($owner.table):$($owner.entries):$($owner.stride):$($owner.register)"
}

# Deterministic cheats: cheats.lua (hand-written, only in local\) or cheats.txt (data, applied by
# mame_probe\sg_cheats.lua; the format community profiles use).
function Set-AutoCheat([hashtable]$cfg) {
  $script = Find-GameFile "cheats.lua"
  if (-not $script) {
    $data = Find-GameFile "cheats.txt"
    if ($data) {
      $env:SG_CHEATS_FILE = $data.Replace('\', '/')
      $script = Join-Path $root "mame_probe\sg_cheats.lua"
    }
  }
  if (-not $script) { Write-Host "ERRORE: nessun cheat automatico per $Game (cheats.lua o cheats.txt in local\$Game o games\$Game)"; exit 1 }
  $env:SG_LEVEL = "$($cfg.level)"
  $env:SG_WEAPON = if ($cfg.weapon -ge 0) { "$($cfg.weapon)" } else { "" }
  $env:SG_SUPER = if ($cfg.super) { "1" } else { "0" }
  $env:SG_PLANE = if ($null -ne $cfg.plane -and $cfg.plane -ge 0) { "$($cfg.plane)" } else { "" }
  return @("-autoboot_script", $script)
}

if ($Record) {
  $inp = Join-Path $Mame "inp\$Record.inp"
  if ((Test-Path $inp) -and -not $Force) {
    Write-Host "ERRORE: $inp esiste gia'. Scegli un altro nome (es. ${Record}b) o usa -Force per sovrascriverlo."
    exit 1
  }
  $side = Join-Path $Mame "inp\$Record.sgcheat.json"
  if ($AutoCheat) {
    $cfg = @{ game = $Game; level = $Level; weapon = $Weapon; plane = $Plane; super = [bool]$Super }
    New-Item -ItemType Directory -Force (Join-Path $Mame "inp") | Out-Null
    $cfg | ConvertTo-Json | Out-File -Encoding utf8 $side
    $margs += Set-AutoCheat $cfg
  } elseif (Test-Path $side) { Remove-Item $side }
  # Nessun plugin di cattura: la registrazione deve essere identica a una partita normale.
  $margs += @("-record", "$Record.inp")
  New-Item -ItemType Directory -Force (Join-Path $Mame "inp") | Out-Null
  $nvram = New-CleanNvram $Record
  $margs += @("-nvram_directory", $nvram)
  @{ clean_nvram = $true } | ConvertTo-Json | Out-File -Encoding utf8 (Join-Path $Mame "inp\$Record.sgmeta.json")
  Push-Location $Mame
  try { & .\mame.exe @margs } finally { Pop-Location; Remove-Item -Recurse -Force $nvram -ErrorAction SilentlyContinue }
  Write-Host "Registrazione: $inp"
  return
}

if ($Playback) {
  if (-not $Name) { $Name = $Playback }
  $Frames = 0
  $margs += @("-playback", "$Playback.inp", "-exit_after_playback")
  $side = Join-Path $Mame "inp\$Playback.sgcheat.json"
  if (Test-Path $side) {
    $j = Get-Content $side -Raw | ConvertFrom-Json
    $plane = if ($null -ne $j.plane) { $j.plane } else { -1 }
    Write-Host "Cheat automatici della registrazione: livello=$($j.level) arma=$($j.weapon) aereo=$plane super=$($j.super)"
    $margs += Set-AutoCheat @{ level = $j.level; weapon = $j.weapon; plane = $plane; super = [bool]$j.super }
  }
  $meta = Join-Path $Mame "inp\$Playback.sgmeta.json"
  $playbackNvram = $null
  if ((Test-Path $meta) -and (Get-Content $meta -Raw | ConvertFrom-Json).clean_nvram) {
    $playbackNvram = New-CleanNvram "$Playback.playback"
    $margs += @("-nvram_directory", $playbackNvram)
    Write-Host "Registrazione con NVRAM pulita: rigiocata con NVRAM pulita"
  }
}
if (-not $Name) { $Name = "{0}_{1}" -f $Game, (Get-Date -Format "yyyyMMdd_HHmmss") }
$out = Join-Path $dataRoot "sessions\$Name"
if ((Test-Path (Join-Path $out "manifest.json")) -and -not $Force) {
  Write-Host "ERRORE: la sessione $out esiste gia'. Usa -Name con un nome nuovo o -Force per sovrascriverla."
  exit 1
}
if ($Force -and (Test-Path $out)) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force $out | Out-Null
$env:SG_OUT = $out.Replace('\', '/')
$captureNvram = $null
if ($CleanNvram -and -not $Playback) {
  $captureNvram = New-CleanNvram "$Name.capture"
  $margs += @("-nvram_directory", $captureNvram)
  @{ clean_nvram = $true } | ConvertTo-Json | Out-File -Encoding utf8 (Join-Path $out "capture.json")
  Write-Host "Cattura con NVRAM pulita"
}
if ($Until -gt 0) { $Frames = $Until }
$env:SG_FRAMES = "$Frames"
$env:SG_SHOT_EVERY = "$ShotEvery"
$env:SG_SHOT_FROM = "$ShotFrom"
# Always set, so values left in the environment by an earlier run cannot leak into this capture.
$env:SG_SAMPLE_EVERY = "$SampleEvery"
$env:SG_SAMPLE_PHASE = "$SamplePhase"
$env:SG_SAMPLE_WINDOWS = $SampleWindows
$env:SG_SHARE_EVERY = "$ShareEvery"
$env:SG_SHARE_PHASE = "$SharePhase"
$env:SG_READS = if ($PSBoundParameters.ContainsKey("Reads")) { $Reads } else { Get-ProfileReads }
if ($env:SG_READS) { Write-Host "Letture per frame dal profilo: $($env:SG_READS)" }
$env:SG_SPRITE_OWNER = Get-ProfileSpriteOwner
if ($env:SG_SPRITE_OWNER) { Write-Host "Proprietari degli sprite dal profilo: $($env:SG_SPRITE_OWNER)" }
# -Script: script Lua eseguito durante la cattura (es. tour automatico); -Super gli passa SG_SUPER=1
if ($Script) {
  if (-not $Playback) { $env:SG_SUPER = if ($Super) { "1" } else { "0" } }
  $margs += @("-autoboot_script", (Resolve-Path $Script).Path)
}
$plugins = "$Mame\plugins;" + (Join-Path $root "mame_plugin")
$margs += @("-pluginspath", $plugins, "-plugin", "spritegrab", "-nothrottle")
if (-not $Video) { $margs += @("-video", "none", "-sound", "none") }
Push-Location $Mame
try { & .\mame.exe @margs } finally {
  Pop-Location
  if ($Playback -and $playbackNvram) { Remove-Item -Recurse -Force $playbackNvram -ErrorAction SilentlyContinue }
  if ($captureNvram) { Remove-Item -Recurse -Force $captureNvram -ErrorAction SilentlyContinue }
}
Write-Host "Sessione: $out"
