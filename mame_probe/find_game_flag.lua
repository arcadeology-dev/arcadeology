-- Probe for "find-game-flag" (pysg): dumps the main CPU work RAM every SG_EVERY frames while the game shows its
-- attract mode (title, demo), then inserts a coin, presses Start and plays (fire on auto-repeat, the set's cheats
-- when local\<set>\cheats.lua or games\<set>\cheats.lua exists), so Python can look for a byte that tells attract mode and game apart.
-- Env: SG_OUT (folder: ram.bin + frames.txt), SG_RAM "start-end" (hex, inclusive), SG_COIN / SG_START / SG_FIRE
--      "port|field", SG_COIN_AT, SG_START_AT (frames), SG_END (last frame), SG_EVERY (dump period, default 30)
local OUT = assert(os.getenv("SG_OUT"), "SG_OUT missing")
local first, last = (assert(os.getenv("SG_RAM"), "SG_RAM missing")):match("^%s*(%w+)%s*%-%s*(%w+)%s*$")
first, last = tonumber(first), tonumber(last)
local COIN_AT = tonumber(os.getenv("SG_COIN_AT") or "6000")
local START_AT = tonumber(os.getenv("SG_START_AT") or tostring(COIN_AT + 120))
local END = tonumber(os.getenv("SG_END") or tostring(START_AT + 2400))
local EVERY = tonumber(os.getenv("SG_EVERY") or "30")
-- SG_IDLE=1: no cheats and no input after the selection presses, so the player loses every life, the game ends
-- and the machine goes back to its attract mode (a real flag goes back too; stale game RAM does not)
local IDLE = os.getenv("SG_IDLE") == "1"

-- SG_USE_TOUR=1: the game has an automatic tour (app profile auto_tour): it plays with that tour's inputs and cheats
-- (coin / Start at SG_TOUR_COIN_AT / SG_TOUR_START_AT), so the RAM really changes as the game advances
local USE_TOUR = os.getenv("SG_USE_TOUR") == "1"

local root = debug.getinfo(1, "S").source:match("^@(.*)[/\\]mame_probe[/\\]") or "."   -- project folder (this script lives in mame_probe/)
if USE_TOUR then
  dofile(root .. "/mame_probe/shmup_tour.lua")
else
  dofile(root .. "/mame_probe/sg_paths.lua")
  if not IDLE then sg_load_cheats(root, emu.romname()) end   -- infinite lives: the game must not end during the probe
end

local m = manager.machine
local space = m.devices[":maincpu"].spaces["program"]
local function field(spec)
  local tag, name = spec:match("^%s*([^|]+)|(.-)%s*$")
  local port = m.ioport.ports[tag]
  return assert(port and port.fields[name], "input field not found: " .. spec)
end
local coin = field(os.getenv("SG_COIN") or ":IN2|Coin 1")
local start = field(os.getenv("SG_START") or ":IN2|1 Player Start")
local fire = field(os.getenv("SG_FIRE") or ":IN0|P1 Button 1")

local ram = assert(io.open(OUT .. "/ram.bin", "wb"))
local frames = assert(io.open(OUT .. "/frames.txt", "w"))
local frame = 0

local function pulse(item, at)
  if frame == at then item:set_value(1) elseif frame == at + 6 then item:set_value(0) end
end

sg_flag_sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  if not USE_TOUR then
    pulse(coin, COIN_AT)
    pulse(start, START_AT)
    for k = 1, 4 do pulse(fire, START_AT + 100 * k) end          -- confirm character / plane selections
    if frame > START_AT + 500 and not IDLE then fire:set_value((frame // 8) % 2) end
  end
  if frame % EVERY == 0 then
    local parts, chunk = {}, {}
    for address = first, last, 4 do
      chunk[#chunk + 1] = string.pack(">I4", space:read_u32(address))
      if #chunk == 4096 then parts[#parts + 1] = table.concat(chunk); chunk = {} end
    end
    parts[#parts + 1] = table.concat(chunk)
    ram:write(table.concat(parts))
    frames:write(frame, "\n")
  end
  if frame >= END then
    ram:close(); frames:close()
    m:exit()
  end
end)
