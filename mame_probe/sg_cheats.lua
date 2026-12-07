-- Declarative deterministic cheats: applies a game's cheats.txt (data only, no code: the format of community
-- profiles). Same behaviour as the hand-written cheats.lua files: applied identically while recording and during
-- playback, so an .inp stays in sync.
-- File: SG_CHEATS_PATH (global, set by sg_load_cheats) or env SG_CHEATS_FILE (capture.ps1 -AutoCheat).
-- Env: SG_LEVEL (starting level, 0/1 = normal), SG_PLANE (choice index: plane, weapon, character; empty = none),
--      SG_CHEAT_START (first frame, overrides the file's "start"),
--      SG_PLAYERS (players in the game, e.g. "1", "2", "1,2"; default "1": selects the "player" sections).
--
-- cheats.txt, one directive per line ('#' starts a comment; numbers decimal or 0x hex):
--   start 600              first frame to apply the cheats (default 600: after the power-on checks / BIOS boot)
--   cpu :maincpu           CPU whose program space the following lines write (default :maincpu)
--   write ADDR VALUE       every frame: byte ADDR = VALUE (infinite lives, invincibility, time...); a 68000 word
--                          is two lines, high byte at the lower address
--   setbits ADDR MASK      every frame: byte ADDR = ADDR | MASK (a flag bit, leaving the other bits alone)
--   level ADDR             with SG_LEVEL > 1: byte ADDR = SG_LEVEL - 1, only while it still holds 0 (the game then
--                          moves on by itself)
--   choice ADDR            with SG_PLANE set: byte ADDR = the choice index
--   choice ADDR VALUE      with SG_PLANE set: byte ADDR = VALUE (e.g. infinite ammo for the chosen weapon)
--   player N               the following lines apply only when player N is in the game (SG_PLAYERS): its lives,
--                          invincibility, weapon...; "player all" ends the section. Lines before any "player"
--                          line always apply.
local path = SG_CHEATS_PATH or os.getenv("SG_CHEATS_FILE")
assert(path, "sg_cheats: no cheats file (SG_CHEATS_FILE)")

local LEVEL = tonumber(os.getenv("SG_LEVEL") or "0") or 0
local CHOICE = tonumber(os.getenv("SG_PLANE") or "")
local PLAYERS = {}
for number in (os.getenv("SG_PLAYERS") or "1"):gmatch("%d+") do PLAYERS[tonumber(number)] = true end
local active = true                           -- false inside the section of a player who is not in the game
local start_frame = 600
local cpu = ":maincpu"
local writes, levels, choices = {}, {}, {}

local function number(text, line_number)
  local value = tonumber(text)
  assert(value, string.format("sg_cheats: %s line %d: not a number: %s", path, line_number, tostring(text)))
  return value
end

local line_number = 0
for raw in io.lines(path) do
  line_number = line_number + 1
  local line = raw:gsub("#.*$", ""):match("^%s*(.-)%s*$")
  if line ~= "" then
    local words = {}
    for word in line:gmatch("%S+") do words[#words + 1] = word end
    local directive = words[1]
    if directive == "player" then
      local which = assert(words[2], string.format("sg_cheats: %s line %d: player number missing", path, line_number))
      active = which == "all" or PLAYERS[number(which, line_number)] == true
    elseif not active and directive ~= "start" and directive ~= "cpu" then
      -- a line of a player who is not in the game
    elseif directive == "start" then
      start_frame = number(words[2], line_number)
    elseif directive == "cpu" then
      cpu = assert(words[2], "sg_cheats: cpu tag missing")
    elseif directive == "write" then
      writes[#writes + 1] = { cpu, number(words[2], line_number), number(words[3], line_number) }
    elseif directive == "setbits" then
      writes[#writes + 1] = { cpu, number(words[2], line_number), number(words[3], line_number), true }
    elseif directive == "level" then
      levels[#levels + 1] = { cpu, number(words[2], line_number) }
    elseif directive == "choice" then
      choices[#choices + 1] = { cpu, number(words[2], line_number), words[3] and number(words[3], line_number) }
    else
      error(string.format("sg_cheats: %s line %d: unknown directive %s", path, line_number, directive))
    end
  end
end
start_frame = tonumber(os.getenv("SG_CHEAT_START") or "") or start_frame

local spaces = {}
local function space(tag)
  if not spaces[tag] then spaces[tag] = assert(manager.machine.devices[tag], "sg_cheats: no CPU " .. tag).spaces["program"] end
  return spaces[tag]
end

local frame = 0
sg_cheat_sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  if frame < start_frame then return end
  for _, item in ipairs(writes) do
    local target = space(item[1])
    target:write_u8(item[2], item[4] and (target:read_u8(item[2]) | item[3]) or item[3])
  end
  if LEVEL > 1 then
    for _, item in ipairs(levels) do
      if space(item[1]):read_u8(item[2]) == 0 then space(item[1]):write_u8(item[2], LEVEL - 1) end
    end
  end
  if CHOICE then
    for _, item in ipairs(choices) do space(item[1]):write_u8(item[2], item[3] or CHOICE) end
  end
end)
emu.print_info(string.format("sg cheats %s active (%s): %d writes, level=%d, choice=%s, players=%s", emu.romname(),
  path, #writes, LEVEL, tostring(CHOICE), os.getenv("SG_PLAYERS") or "1"))
