-- Neo Geo discovery dump: for frames SG_AT-SG_BACK .. SG_AT writes sprite VRAM + palette RAM + video state
-- (vram_<frame>.bin, pal_<frame>.bin, state_<frame>.txt) and a snapshot of every frame; at SG_AT also dumps the
-- graphics ROM regions as MAME loaded them (region_<name>.bin). Env: SG_OUT, SG_AT (default 1500), SG_BACK (2),
-- SG_REGIONS (1 = dump regions, default 1)
local OUT = os.getenv("SG_OUT") or "."
local AT = tonumber(os.getenv("SG_AT") or "1500")
local BACK = tonumber(os.getenv("SG_BACK") or "2")
local REGIONS = (os.getenv("SG_REGIONS") or "1") == "1"
local frame = 0

local function item(tag, name)
  return emu.item(manager.machine.devices[tag].items[name])
end

local function write(path, data)
  local f = assert(io.open(path, "wb")); f:write(data); f:close()
end

local function dump_region(tag, name)
  local region = manager.machine.memory.regions[tag]
  if not region then return end
  local parts, chunk = {}, {}
  for offset = 0, region.size - 1, 4 do
    chunk[#chunk + 1] = string.pack("<I4", region:read_u32(offset))
    if #chunk == 4096 then parts[#parts + 1] = table.concat(chunk); chunk = {} end
  end
  parts[#parts + 1] = table.concat(chunk)
  write(OUT .. "/region_" .. name .. ".bin", table.concat(parts))
end

local vram = item(":spritegen", "0/m_videoram")
local pal = item(":", "0/m_paletteram")
local function value(tag, name) return item(tag, name):read(0) end

emu.register_frame_done(function()
  frame = frame + 1
  if frame >= AT - BACK and frame <= AT then
    write(string.format("%s/vram_%d.bin", OUT, frame), vram:read_block(0, vram.count * vram.size))
    write(string.format("%s/pal_%d.bin", OUT, frame), pal:read_block(0, pal.count * pal.size))
    write(string.format("%s/state_%d.txt", OUT, frame), string.format(
      "palette_bank=%d\nscreen_shadow=%d\nfixed_layer_source=%d\nauto_animation_counter=%d\nauto_animation_disabled=%d\n",
      value(":", "0/m_palette_bank"), value(":", "0/m_screen_shadow"),
      value(":spritegen", "0/m_fixed_layer_source"), value(":spritegen", "0/m_auto_animation_counter"),
      value(":spritegen", "0/m_auto_animation_disabled")))
    manager.machine.video:snapshot()
  end
  if frame == AT then
    if REGIONS then
      dump_region(":cslot1:sprites", "sprites")
      dump_region(":cslot1:fixed", "fixed")
      dump_region(":fixedbios", "fixedbios")
      dump_region(":spritegen:zoomy", "zoomy")
    end
    manager.machine:exit()
  end
end)
