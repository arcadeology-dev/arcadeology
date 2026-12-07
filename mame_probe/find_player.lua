-- Probe for "find-player" (pysg): starts a game (coin, Start, the set's cheats), then performs a known sequence of
-- moves and dumps the main CPU work RAM at every frame, with the move in progress, so Python can look for the
-- player's position (a word that grows while moving right, shrinks while moving left, stays still when idle...).
-- Env: SG_OUT (folder: ram.bin + frames.txt), SG_RAM "start-end" (hex, inclusive),
--      SG_COIN / SG_START "port|field", SG_COIN_AT, SG_START_AT, SG_PLAY_AT (frames: first move),
--      SG_KEYS "name=port|field;..." (the inputs the moves use), SG_MOVES "move:frames,..." where a move is "idle" or
--      names of SG_KEYS joined by "+" (held for the whole move; a name ending in "*" is pressed and released every 4
--      frames, e.g. to fire again; ending in "!" is pressed only for the first 6 frames of the move, e.g. one grenade
--      whose throw is recorded until the move ends; the name "vulnerable" is no key: during the move the SG_VULNERABLE
--      writes switch the invincibility cheat off, so the player can die), e.g.
--      "idle:240,right:120,left:120,jump!:60,right+jump:90,down+fire*:60,grenade!:60,right+vulnerable:1800",
--      SG_VULNERABLE "address=value,..." (bytes, written at every frame of the "vulnerable" moves),
--      SG_SKIP "port|field" (optional: pressed every 30 frames between Start and SG_PLAY_AT - 240, to skip the
--      "how to play" screens and intros), SG_PARTNER "port|field" + SG_PARTNER_FRAMES (optional: an input of the other
--      player held for that many frames just after the skip, e.g. player 1 walking away to the left edge when
--      player 2 cannot start alone), SG_PARTNER_FOLLOW "key=port|field;..." (optional: during a move that uses one of
--      these keys (or "vulnerable") the other player's input is pressed too, in the same way, e.g. player 1 walking right with player 2, because the
--      screen does not scroll while a player stays at the left edge), SG_SHOT_EVERY (optional: the screen every N frames, shots/<frame>.argb + shots/size.txt, to check the moves)
local OUT = assert(os.getenv("SG_OUT"), "SG_OUT missing")
local first, last = (assert(os.getenv("SG_RAM"), "SG_RAM missing")):match("^%s*(%w+)%s*%-%s*(%w+)%s*$")
first, last = tonumber(first), tonumber(last)
local COIN_AT = tonumber(os.getenv("SG_COIN_AT") or "1200")
local START_AT = tonumber(os.getenv("SG_START_AT") or tostring(COIN_AT + 100))
local PLAY_AT = tonumber(os.getenv("SG_PLAY_AT") or tostring(START_AT + 600))

local root = debug.getinfo(1, "S").source:match("^@(.*)[/\\]mame_probe[/\\]") or "."
dofile(root .. "/mame_probe/sg_paths.lua")
sg_load_cheats(root, emu.romname())          -- invincibility and infinite lives: the moves must not be interrupted

local m = manager.machine
local space = m.devices[":maincpu"].spaces["program"]
local function field(spec)
  local tag, name = spec:match("^%s*([^|]+)|(.-)%s*$")
  local port = m.ioport.ports[tag]
  return assert(port and port.fields[name], "input field not found: " .. spec)
end
local coin = field(os.getenv("SG_COIN") or ":IN2|Coin 1")
local skip = os.getenv("SG_SKIP") and field(os.getenv("SG_SKIP"))
local start = field(os.getenv("SG_START") or ":IN2|1 Player Start")
local partner = os.getenv("SG_PARTNER") and os.getenv("SG_PARTNER") ~= "" and field(os.getenv("SG_PARTNER"))
local PARTNER_FRAMES = tonumber(os.getenv("SG_PARTNER_FRAMES") or "0") or 0
local KEYS = {}
local FOLLOW = {}                             -- move key -> the other player's field held with it
for name, spec in (os.getenv("SG_PARTNER_FOLLOW") or ""):gmatch("([%w_]+)=([^;]+)") do FOLLOW[name] = field(spec) end
for name, spec in (os.getenv("SG_KEYS") or ""):gmatch("([%w_]+)=([^;]+)") do KEYS[name] = field(spec) end

local MOVES = {}                              -- {label, first frame, last frame, fields, vulnerable}
local VULNERABLE = {}                         -- {address, value}: invincibility off during "vulnerable" moves
for address, value in (os.getenv("SG_VULNERABLE") or ""):gmatch("(%w+)%s*=%s*(%w+)") do
  VULNERABLE[#VULNERABLE + 1] = {tonumber(address), tonumber(value)}
end
local at = PLAY_AT
for label, count in (assert(os.getenv("SG_MOVES"), "SG_MOVES missing")):gmatch("([%w_+*!]+):(%d+)") do
  local fields, vulnerable = {}, false
  for name in label:gmatch("[^+]+") do
    local key, mode = name:match("^([%w_]+)([%*!]?)$")
    if key == "vulnerable" then
      vulnerable = true
      if FOLLOW.vulnerable then fields[#fields + 1] = {item = FOLLOW.vulnerable, mode = ""} end
    elseif key ~= "idle" then
      fields[#fields + 1] = {item = assert(KEYS[key], "unknown key in SG_MOVES: " .. name), mode = mode}
      if FOLLOW[key] then fields[#fields + 1] = {item = FOLLOW[key], mode = mode} end
    end
  end
  MOVES[#MOVES + 1] = {label = label, from = at, to = at + tonumber(count) - 1, fields = fields,
                       vulnerable = vulnerable}
  at = at + tonumber(count)
end
local END = at - 1
local SHOT_EVERY = tonumber(os.getenv("SG_SHOT_EVERY") or "0")

local ram = assert(io.open(OUT .. "/ram.bin", "wb"))
local frames = assert(io.open(OUT .. "/frames.txt", "w"))
local frame = 0

local function pulse(item, when)
  if frame == when then item:set_value(1) elseif frame == when + 6 then item:set_value(0) end
end

sg_player_sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  pulse(coin, COIN_AT)
  pulse(start, START_AT)
  local current
  for _, move in ipairs(MOVES) do
    if frame >= move.from and frame <= move.to then current = move end
  end
  for _, item in pairs(KEYS) do item:set_value(0) end
  for _, item in pairs(FOLLOW) do item:set_value(0) end
  -- after the reset: the skip button may also be one of the move keys (fire)
  if skip and frame > START_AT + 60 and frame < PLAY_AT - 240 then skip:set_value(frame % 30 < 6 and 1 or 0) end
  if partner then
    partner:set_value((frame >= PLAY_AT - 230 and frame < PLAY_AT - 230 + PARTNER_FRAMES) and 1 or 0)
  end
  if current then
    for _, key in ipairs(current.fields) do
      local down = key.mode == "" or (key.mode == "*" and (frame // 4) % 2 == 0)
                   or (key.mode == "!" and frame - current.from < 6)
      key.item:set_value(down and 1 or 0)
    end
    -- after the cheats (their notifier was added first): the game runs the next frame without invincibility
    if current.vulnerable then
      for _, write in ipairs(VULNERABLE) do space:write_u8(write[1], write[2]) end
    end
  end
  if frame >= PLAY_AT then
    local parts, chunk = {}, {}
    for address = first, last, 4 do
      chunk[#chunk + 1] = string.pack(">I4", space:read_u32(address))
      if #chunk == 4096 then parts[#parts + 1] = table.concat(chunk); chunk = {} end
    end
    parts[#parts + 1] = table.concat(chunk)
    ram:write(table.concat(parts))
    frames:write(frame, " ", current and current.label or "idle", "\n")
  end
  if SHOT_EVERY > 0 and frame % SHOT_EVERY == 0 then
    local screen = m.screens[":screen"]
    local size = screen.width * screen.height * 4
    local file = assert(io.open(string.format("%s/shots/%06d.argb", OUT, frame), "wb"))
    file:write(screen:pixels():sub(1, size)); file:close()
    file = assert(io.open(OUT .. "/shots/size.txt", "w")); file:write(screen.width, " ", screen.height); file:close()
  end
  if frame >= END then
    ram:close(); frames:close()
    m:exit()
  end
end)
