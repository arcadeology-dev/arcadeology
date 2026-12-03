-- Sonda generica per un nuovo gioco: inventario di device, regioni, share, palette, schermi e spazi di indirizzi;
-- al frame SG_FRAME salva le share, la palette (pen_color) e lo schermo, poi esce.
-- Uso: mame <set> -autoboot_script inventory.lua -video none -sound none -nothrottle   (env SG_OUT, SG_FRAME)
local OUT = os.getenv("SG_OUT") or "."
local TARGET = tonumber(os.getenv("SG_FRAME") or "1500")
local frame = 0
local log = assert(io.open(OUT .. "/inventory.txt", "w"))
local function p(...) log:write(string.format(...) .. "\n"); log:flush() end
local function safe(tag) return (tag:gsub("^:", ""):gsub("[:/]", "_")) end

local function dump(path, obj, size)
  local f = assert(io.open(path, "wb"))
  local t = {}
  for i = 0, size - 1 do
    t[#t + 1] = obj:read_u8(i)
    if #t == 4096 then f:write(string.char(table.unpack(t))); t = {} end
  end
  if #t > 0 then f:write(string.char(table.unpack(t))) end
  f:close()
end

local function inventory()
  local m = manager.machine
  p("system: %s (%s)  parent=%s", m.system.name, m.system.description, tostring(m.system.parent))
  p("== devices")
  for tag, d in pairs(m.devices) do p("%-24s %s", tag, d.shortname) end
  p("== regions")
  for tag, r in pairs(m.memory.regions) do p("%-24s size=0x%x", tag, r.size) end
  p("== shares")
  for tag, s in pairs(m.memory.shares) do p("%-24s size=0x%x", tag, s.size) end
  p("== palettes")
  for tag, pal in pairs(m.palettes) do p("%-24s entries=%d", tag, pal.entries) end
  p("== screens")
  for tag, s in pairs(m.screens) do p("%-24s %dx%d", tag, s.width, s.height) end
  p("== address spaces")
  for tag, d in pairs(m.devices) do
    local ok, sp = pcall(function() return d.spaces end)
    if ok and sp then for name, _ in pairs(sp) do p("%-24s %s", tag, name) end end
  end
end

local function snapshot()
  local m = manager.machine
  for tag, s in pairs(m.memory.shares) do dump(OUT .. "/share_" .. safe(tag) .. ".bin", s, s.size) end
  for tag, pal in pairs(m.palettes) do
    local f = assert(io.open(OUT .. "/palette_" .. safe(tag) .. ".txt", "w"))
    for i = 0, pal.entries - 1 do f:write(string.format("%08x\n", pal:pen_color(i))) end
    f:close()
  end
  for tag, s in pairs(m.screens) do
    local f = assert(io.open(OUT .. "/screen_" .. safe(tag) .. "_" .. s.width .. "x" .. s.height .. ".argb", "wb"))
    f:write(s:pixels()); f:close()
  end
  p("snapshot al frame %d", frame)
end

sg_inv_sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  if frame == 1 then local ok, e = pcall(inventory); if not ok then p("ERRORE inventario: %s", e) end end
  if frame == TARGET then
    local ok, e = pcall(snapshot); if not ok then p("ERRORE snapshot: %s", e) end
    log:close()
    manager.machine:exit()
  end
end)
