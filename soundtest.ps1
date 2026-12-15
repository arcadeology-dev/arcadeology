# Estrazione audio (sound test) headless per un gioco configurato in local\<gioco>\ (o games\<gioco>\):
# sound.ps1 o sound.json + tracks.txt.
# Esempio: .\soundtest.ps1 -Game bublbobl [-Name bublbobl_audio_raw] [-NoHalt] [-Early]
#   poi:   .\.venv\Scripts\python.exe -m pysg audio sessions\<Name> output\<gioco>\audio
# Default: CPU inutili ferme (risultato identico, -11% tempo), interruzione anticipata SPENTA (-Early: -5% ulteriore ma
# risultato non identico e riconoscimento del giro inaffidabile; vedi CLAUDE.md). Audio del PC sempre muto (-sound none).
param(
  [string]$Game = "bublbobl",
  [string]$Name = "",
  [switch]$NoHalt,
  [switch]$Early,
  [string]$Tracks = "",
  [string]$Mame = (Join-Path (Split-Path $PSScriptRoot -Parent) "MAME"),   # default: a MAME folder next to the project
  [string]$RomPath = "",
  [string]$Stop = "",           # overrides the configured stop codes (e.g. "0x03,0x30": reset, then the SFX bank)
  # A cartridge (as in capture.ps1): -Machine megadriv -Media cart -MediaFile "<file>" or -HashPath <software list folder>
  [string]$Machine = "",
  [string]$Media = "cart",
  [string]$MediaFile = "",
  [string]$HashPath = ""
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
if (-not $Name) { $Name = "${Game}_audio_raw" }
$out = Join-Path $dataRoot "sessions\$Name"
if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force $out | Out-Null
# The game folder: local\<set> (the user's profiles) wins over games\<set> (community profiles); it holds
# sound.ps1 (hand-written) or sound.json (generated: pysg cps2-audio-setup) and tracks.txt.
$gameDir = $null
foreach ($layer in "local", "games") {
  $base = if ($layer -eq "local") { $dataRoot } else { $root }
  $candidate = Join-Path $base "$layer\$Game"
  if ((Test-Path "$candidate\sound.ps1") -or (Test-Path "$candidate\sound.json")) { $gameDir = $candidate; break }
}
if (-not $gameDir) { $gameDir = Join-Path $dataRoot "local\$Game" }
$cfgPs1 = Join-Path $gameDir "sound.ps1"
$cfgJson = Join-Path $gameDir "sound.json"
if (Test-Path $cfgPs1) {
  . $cfgPs1                                         # hand-written config: sets $SoundCfg
} elseif (Test-Path $cfgJson) {
  # generated config (pysg cps2-audio-setup): same keys as $SoundCfg
  $SoundCfg = @{}
  (Get-Content $cfgJson -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object {
    if ($_.Value -is [string]) { $SoundCfg[$_.Name] = $_.Value }
  }
} else {
  Write-Host "ERRORE: nessuna configurazione audio per $Game (local\$Game\sound.ps1 / sound.json o games\$Game\...)"
  exit 1
}
$env:SG_OUT = $out.Replace('\', '/')
$env:SG_TRACKS = if ($Tracks) { $Tracks } else { Join-Path $gameDir "tracks.txt" }
$env:SG_CMD = $SoundCfg.cmd
# QSound (CPS-2): commands written into the audio CPU shared RAM (game command area) instead of a main CPU latch
$env:SG_PROTOCOL = if ($SoundCfg.protocol) { $SoundCfg.protocol } else { "latch" }
$env:SG_QS_CMD = $SoundCfg.qs_cmd
$env:SG_QS_WAIT = $SoundCfg.qs_wait
$env:SG_QS_WAIT_MAX = $SoundCfg.qs_wait_max
if ($SoundCfg.irq) { $env:SG_IRQ = $SoundCfg.irq } else { Remove-Item Env:SG_IRQ -ErrorAction SilentlyContinue }
# Mailbox (Mega Drive drivers such as Gods'): command bytes left in the audio CPU RAM; call (drivers run by the main
# CPU, such as Gunstar Heroes'): the main CPU runs only the driver, see soundtest.lua
foreach ($key in "mb_cpu", "mb_music", "mb_sfx", "mb_ready", "poke16", "call", "call_queue", "call_stub", "call_stack",
             "learn_stop") {
  $envName = "SG_" + $key.ToUpper()
  if ($SoundCfg[$key]) { Set-Item "Env:$envName" $SoundCfg[$key] } else { Remove-Item "Env:$envName" -ErrorAction SilentlyContinue }
}
$env:SG_BOOT = $SoundCfg.boot
$env:SG_GAP = $SoundCfg.gap
$env:SG_STOP = if ($Stop) { $Stop } else { $SoundCfg.stop }
if ($SoundCfg.idle) { $env:SG_IDLE = $SoundCfg.idle } else { Remove-Item Env:SG_IDLE -ErrorAction SilentlyContinue }
$env:SG_INIT = ""
Remove-Item Env:SG_RESET -ErrorAction SilentlyContinue
$env:SG_PATCH = $SoundCfg.patch
if ($NoHalt) { Remove-Item Env:SG_HALT, Env:SG_KICK -ErrorAction SilentlyContinue }
else { $env:SG_HALT = $SoundCfg.halt; $env:SG_KICK = $SoundCfg.kick }
$env:SG_EARLY = if ($Early) { "1" } else { "0" }
$t = Measure-Command {
  Push-Location $Mame
  $romArg = if ($RomPath) { "-rompath `"$RomPath`"" } else { "" }
  $system = $Game
  if ($Machine) {
    $mediaArg = if ($MediaFile) { $MediaFile } else { $Game }
    $system = "$Machine -$Media `"$mediaArg`""
    if ($HashPath) { $system += " -hashpath `"$HashPath`"" }
  }
  try { cmd /c ".\mame.exe $system $romArg -skip_gameinfo -autoboot_script `"$root\mame_probe\soundtest.lua`" -video none -sound none -nothrottle 2>&1" | Select-Object -Last 1 | Out-Host }
  finally { Pop-Location }
}
Write-Host ("Tempo MAME: {0:N1} s  -> {1}" -f $t.TotalSeconds, $out)
