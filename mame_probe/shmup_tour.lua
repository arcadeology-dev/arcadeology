-- Automatic tour of a vertical shoot'em up: no human player (verified on 19xx and gigawing).
-- Loads the set's cheats.lua (local\<set>\ or games\<set>\: infinite lives, invincibility, ...), inserts a coin,
-- presses Start, confirms the
-- plane/character with fire, then keeps fire on auto-repeat: the stages scroll and the bosses fall by themselves.
-- Every change of the level byte is logged; after the last level it records SG_TOUR_END_SECONDS more and exits.
-- Use it with the spritegrab capture (capture.ps1 -Script mame_probe\shmup_tour.lua).
-- Env (required): SG_TOUR_LEVEL_ADDR  main CPU address of "level - 1" (19xx 0xFF4DD4, gigawing 0xFF7341)
-- Env (optional): SG_TOUR_LAST (last level, default 7), SG_TOUR_END_SECONDS (default 120), SG_TOUR_MAXF (safety
--      limit in frames, default 300000), SG_TOUR_STUCK_FRAMES + SG_TOUR_FINISH ("addr=value[,addr=value]"): if a
--      level does not change for that many frames, write the values (a "finish stage now" cheat) once per period,
--      SG_PLANE / SG_LEVEL (see the cheats), SG_OUT (session folder: tour_log.txt is written there)
-- Env for other boards and run-and-gun games (defaults = the CPS-2 shoot'em ups):
--      SG_TOUR_COIN / SG_TOUR_START / SG_TOUR_FIRE  "port|field" (default ":IN2|Coin 1", ":IN2|1 Player Start",
--      ":IN0|P1 Button 1"); SG_TOUR_HOLD "port|field[,...]" held down while playing (e.g. right);
--      SG_TOUR_PULSE "port|field@period[:duration][,...]" pressed for duration (default 10) frames every period
--      (e.g. jump, grenade); SG_TOUR_TURN "port|field@period:duration": during that window the SG_TOUR_HOLD fields
--      are released and this one is held instead (turn round and shoot enemies coming from behind);
--      SG_TOUR_COIN_AT / SG_TOUR_START_AT / SG_TOUR_PLAY_AT frames (default 1200 / 1300 / 1450);
--      SG_TOUR_FINISH_IF "addr=value": write SG_TOUR_FINISH only while that byte has that value;
--      SG_TOUR_PROGRESS_ADDR (word, e.g. camera x) + SG_TOUR_STALL_FRAMES: when the word does not change for that
--      many frames, hold the SG_TOUR_TURN field instead of SG_TOUR_HOLD for the same number of frames (go back,
--      e.g. a path that climbs to the left), then resume
-- Env for two players: SG_TOUR_MIRROR "from=>to[;from=>to]": every playing input (fire, hold, pulses, turn, the
--      confirmation) is also given to the field named by the same spec with "from" replaced by "to", e.g.
--      ":edge:joy:JOY1|P1 =>:edge:joy:JOY2|P2 " (player 2 does what player 1 does); SG_TOUR_COIN may list several
--      "port|field" (comma separated: e.g. one coin per player), SG_PLAYERS "1,2" selects the cheats of both
local LEVEL_ADDRESS = tonumber((assert(os.getenv("SG_TOUR_LEVEL_ADDR"), "SG_TOUR_LEVEL_ADDR missing")))
local LAST = tonumber(os.getenv("SG_TOUR_LAST") or "7")
local END_FRAMES = 60 * tonumber(os.getenv("SG_TOUR_END_SECONDS") or "120")
local MAXF = tonumber(os.getenv("SG_TOUR_MAXF") or "300000")
local STUCK = tonumber(os.getenv("SG_TOUR_STUCK_FRAMES") or "0")
local FINISH = {}
for address, value in (os.getenv("SG_TOUR_FINISH") or ""):gmatch("([^=,]+)=([^,]+)") do
  FINISH[#FINISH + 1] = { tonumber(address), tonumber(value) }
end
local FINISH_IF_ADDRESS, FINISH_IF_VALUE = (os.getenv("SG_TOUR_FINISH_IF") or ""):match("^([^=]+)=(.+)$")
FINISH_IF_ADDRESS, FINISH_IF_VALUE = tonumber(FINISH_IF_ADDRESS), tonumber(FINISH_IF_VALUE)
-- After the last level, a screen that stays identical this long means the game is over (gigawing stays on the
-- final score screen and never changes its level byte): stop there instead of capturing a still picture.
local STATIC_FRAMES = 60 * tonumber(os.getenv("SG_TOUR_STATIC_SECONDS") or "30")
local OUT = os.getenv("SG_OUT") or "."

local COIN_FRAME = tonumber(os.getenv("SG_TOUR_COIN_AT") or "1200")
local START_FRAME = tonumber(os.getenv("SG_TOUR_START_AT") or "1300")
local PLAY_FRAME = tonumber(os.getenv("SG_TOUR_PLAY_AT") or "1450")
local CONFIRM_FRAMES = {}                            -- plane / character selection: fire confirms
for k = 0, 3 do CONFIRM_FRAMES[#CONFIRM_FRAMES + 1] = START_FRAME + 200 + 100 * k end

local root = debug.getinfo(1, "S").source:match("^@(.*)[/\\]mame_probe[/\\]") or "."   -- project folder (this script lives in mame_probe/)
dofile(root .. "/mame_probe/sg_paths.lua")
assert(sg_load_cheats(root, emu.romname()), "cheats.lua / cheats.txt not found for " .. emu.romname())

local m = manager.machine
local space = m.devices[":maincpu"].spaces["program"]
local ports = m.ioport.ports
local function field(spec)
  local tag, name = spec:match("^%s*([^|]+)|(.-)%s*$")
  local port = ports[tag]
  return assert(port and port.fields[name], "input field not found: " .. spec)
end
local MIRROR = {}                                    -- {from, to}: the second player's version of an input
for from, to in (os.getenv("SG_TOUR_MIRROR") or ""):gmatch("([^;]-)=>([^;]+)") do MIRROR[#MIRROR + 1] = {from, to} end
-- an input of the tour: its field and the mirrored ones, set together
local function control(spec)
  local items = { (field(spec)) }        -- one value: assert returns the message too
  for _, pair in ipairs(MIRROR) do
    local first, last = spec:find(pair[1], 1, true)
    if first then items[#items + 1] = field(spec:sub(1, first - 1) .. pair[2] .. spec:sub(last + 1)) end
  end
  return { set_value = function(_, value) for _, item in ipairs(items) do item:set_value(value) end end }
end
local function controls(specs)
  local items = {}
  for spec in specs:gmatch("[^,]+") do items[#items + 1] = (field(spec)) end
  return { set_value = function(_, value) for _, item in ipairs(items) do item:set_value(value) end end }
end
local coin = controls(os.getenv("SG_TOUR_COIN") or ":IN2|Coin 1")
local start = field(os.getenv("SG_TOUR_START") or ":IN2|1 Player Start")
local fire = control(os.getenv("SG_TOUR_FIRE") or ":IN0|P1 Button 1")
local HOLD, PULSES = {}, {}
for spec in (os.getenv("SG_TOUR_HOLD") or ""):gmatch("[^,]+") do HOLD[#HOLD + 1] = control(spec) end
for item in (os.getenv("SG_TOUR_PULSE") or ""):gmatch("[^,]+") do
  local spec, period, duration = item:match("^(.-)@(%d+):?(%d*)$")
  PULSES[#PULSES + 1] = { control(spec), tonumber(period), tonumber(duration) or 10 }
end
local PROGRESS_ADDRESS = tonumber(os.getenv("SG_TOUR_PROGRESS_ADDR") or "")
local STALL = tonumber(os.getenv("SG_TOUR_STALL_FRAMES") or "0")
local progress_value, progress_since, reverse_until = nil, 0, 0
local TURN
do
  local spec, period, duration = (os.getenv("SG_TOUR_TURN") or ""):match("^(.-)@(%d+):(%d+)$")
  if spec then TURN = { control(spec), tonumber(period), tonumber(duration) } end
end
local log = assert(io.open(OUT .. "/tour_log.txt", "w"))
local function p(...) log:write(string.format(...) .. "\n"); log:flush() end

local frame, level, level_since, ending_from = 0, -1, 0, nil
local reached = {}
local screen = m.screens[":screen"]
local last_picture, static_since = nil, nil

local function pulse(field, at)
  if frame == at then field:set_value(1) elseif frame == at + 6 then field:set_value(0) end
end

local function finish(reason)
  p("%s at frame %d", reason, frame)
  log:close()
  m:exit()
end

sg_tour_sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  pulse(coin, COIN_FRAME)
  pulse(start, START_FRAME)
  for _, at in ipairs(CONFIRM_FRAMES) do pulse(fire, at) end
  if frame < PLAY_FRAME then return end
  if frame > CONFIRM_FRAMES[#CONFIRM_FRAMES] + 6 then
    fire:set_value((frame // 8) % 2)
    if PROGRESS_ADDRESS and STALL > 0 then
      local value = space:read_u16(PROGRESS_ADDRESS)
      if value ~= progress_value then
        progress_value, progress_since = value, frame
      elseif frame - progress_since >= STALL and frame >= reverse_until + STALL then
        reverse_until = frame + STALL
        progress_since = frame + STALL
      end
    end
    local turning = TURN and (frame < reverse_until or (frame % TURN[2]) < TURN[3])
    for _, held in ipairs(HOLD) do held:set_value(turning and 0 or 1) end
    if TURN then TURN[1]:set_value(turning and 1 or 0) end
    for _, item in ipairs(PULSES) do item[1]:set_value((frame % item[2]) < item[3] and 1 or 0) end
  end

  local current = space:read_u8(LEVEL_ADDRESS)
  if current ~= level then
    p("level value %d (level %d) from frame %d", current, current + 1, frame)
    level, level_since = current, frame
    reached[current + 1] = true
  end
  if STUCK > 0 and #FINISH > 0 and not ending_from and frame - level_since >= STUCK
      and (frame - level_since) % STUCK == 0 then
    if not FINISH_IF_ADDRESS or space:read_u8(FINISH_IF_ADDRESS) == FINISH_IF_VALUE then
      for _, write in ipairs(FINISH) do space:write_u8(write[1], write[2]) end
      p("  level %d unchanged for %d frames: finish-stage cheat written", current + 1, frame - level_since)
    else
      p("  level %d unchanged for %d frames: finish-stage condition not met", current + 1, frame - level_since)
    end
  end
  if not ending_from and reached[LAST] and current + 1 ~= LAST then
    ending_from = frame
    p("level %d completed: recording %d more frames", LAST, END_FRAMES)
  end
  if ending_from and frame - ending_from >= END_FRAMES then finish("tour completed") end
  if reached[LAST] and STATIC_FRAMES > 0 and screen and frame % 60 == 0 then
    local picture = screen:pixels()
    if picture == last_picture then
      static_since = static_since or frame - 60
      if frame - static_since >= STATIC_FRAMES then
        finish(string.format("screen static since frame %d after level %d: game over", static_since, LAST))
        return
      end
    else
      static_since = nil
    end
    last_picture = picture
  end
  if frame >= MAXF then finish("safety limit reached") end
end)
p("%s tour: level byte 0x%X, last level %d, %d frames after it, limit %d, players %s", emu.romname(), LEVEL_ADDRESS,
  LAST, END_FRAMES, MAXF, os.getenv("SG_PLAYERS") or "1")
-- frames before this one are attract mode (title, demo): pysg sends them to the "attract" folder
p("start pressed at frame %d", START_FRAME)
