-- Neo Geo discovery probe (no capture): lists the save state items of the video devices and checks that the sprite
-- VRAM, palette RAM and video registers can be read from Lua. Output: SG_OUT/neogeo_probe.txt
-- Env: SG_OUT (folder), SG_AT (frame of the dump, default 1500)
local OUT = os.getenv("SG_OUT") or "."
local AT = tonumber(os.getenv("SG_AT") or "1500")
local log = assert(io.open(OUT .. "/neogeo_probe.txt", "w"))
local function p(...) log:write(string.format(...) .. "\n"); log:flush() end
local frame = 0

local function dump_items(tag)
  local dev = manager.machine.devices[tag]
  if not dev then p("device %s missing", tag); return end
  p("== items of %s (%s)", tag, dev.shortname)
  local ok, items = pcall(function() return dev.items end)
  if not ok or not items then p("  items unavailable: %s", tostring(items)); return end
  local names = {}
  for name, index in pairs(items) do names[#names + 1] = name end
  table.sort(names)
  for _, name in ipairs(names) do
    local okitem, item = pcall(emu.item, items[name])
    if okitem and item then
      p("  %-40s size=%d count=%d", name, item.size, item.count)
    else
      p("  %-40s (emu.item failed: %s)", name, tostring(item))
    end
  end
end

local function item(tag, name)
  local dev = manager.machine.devices[tag]
  local items = dev and dev.items
  return items and items[name] and emu.item(items[name]) or nil
end

local function dump()
  p("frame %d", frame)
  for _, tag in ipairs({":", ":spritegen", ":palette", ":maincpu", ":screen"}) do dump_items(tag) end
  -- candidate sprite VRAM item: print the first words of SCB1 (tiles), SCB2-4 (shrink, Y, X)
  for _, name in ipairs({"0/m_videoram"}) do
    local it = item(":spritegen", name)
    if it then
      p("== %s: size=%d count=%d", name, it.size, it.count)
      local function words(base, n)
        local t = {}
        for i = 0, n - 1 do t[#t + 1] = string.format("%04X", it:read(base + i)) end
        return table.concat(t, " ")
      end
      p("  SCB1 sprite 1   : %s", words(0x40, 16))
      p("  SCB2 shrink 0-15: %s", words(0x8000, 16))
      p("  SCB3 ypos   0-15: %s", words(0x8200, 16))
      p("  SCB4 xpos   0-15: %s", words(0x8400, 16))
      p("  fix 0x7000      : %s", words(0x7000 + 0x40, 16))
      local nonzero = 0
      for i = 0, it.count - 1 do if it:read(i) ~= 0 then nonzero = nonzero + 1 end end
      p("  nonzero words: %d", nonzero)
      -- bulk read: read_block returns the raw bytes (fast path for per-frame capture)
      local okb, block = pcall(function() return it:read_block(0, it.count) end)
      p("  read_block: %s", okb and string.format("%d bytes, first %02X%02X", #block, block:byte(1), block:byte(2))
        or tostring(block))
      local t0 = os.clock()
      for _ = 1, 100 do it:read_block(0, it.count) end
      p("  100 x read_block(videoram): %.3f s", os.clock() - t0)
      t0 = os.clock()
      for _ = 1, 3 do for i = 0, it.count - 1 do it:read(i) end end
      p("  3 x per-word read(videoram): %.3f s", os.clock() - t0)
    end
  end
  for _, name in ipairs({"0/m_palette_bank", "0/m_screen_shadow"}) do
    local it = item(":", name)
    p("== %s = %s", name, it and tostring(it:read(0)) or "missing")
  end
  for _, name in ipairs({"0/m_auto_animation_counter", "0/m_auto_animation_disabled", "0/m_auto_animation_speed",
                         "0/m_fixed_layer_source", "0/m_vram_modulo", "0/m_vram_offset"}) do
    local it = item(":spritegen", name)
    p("== %s = %s", name, it and tostring(it:read(0)) or "missing")
  end
  local pal = item(":", "0/m_paletteram")
  if pal then
    local t = {}
    for i = 0, 15 do t[#t + 1] = string.format("%04X", pal:read(i)) end
    p("== m_paletteram[0..15]: %s", table.concat(t, " "))
  end
  -- palette RAM through the 68000 program space (handler read, no side effects)
  local space = manager.machine.devices[":maincpu"].spaces["program"]
  local t = {}
  for i = 0, 15 do t[#t + 1] = string.format("%04X", space:read_u16(0x400000 + 2 * i)) end
  p("== palette RAM 0x400000: %s", table.concat(t, " "))
  -- main RAM sanity (game work RAM)
  t = {}
  for i = 0, 15 do t[#t + 1] = string.format("%04X", space:read_u16(0x100000 + 2 * i)) end
  p("== main RAM 0x100000: %s", table.concat(t, " "))
  manager.machine.video:snapshot()
  p("snapshot saved")
end

emu.register_frame_done(function()
  frame = frame + 1
  if frame == AT then
    local ok, err = pcall(dump)
    if not ok then p("ERROR %s", tostring(err)) end
    log:close()
    manager.machine:exit()
  end
end)
