-- Mega Drive discovery probe (no capture): lists devices, regions, shares, palettes and the save state items of
-- every device, then dumps the items whose name looks like video memory or registers, together with a
-- screenshot, at a few frames. Output: SG_OUT/md_probe.txt and SG_OUT/f<frame>/<device>_<item>.bin + shot.argb
-- Env: SG_OUT (folder), SG_AT (comma separated frames, default "600,1500,3000"), SG_BACK (extra frames before
-- each dump, default 2: lag check between the items read at the end of a frame and the screenshot)
local OUT = os.getenv("SG_OUT") or "."
local AT = {}
for v in string.gmatch(os.getenv("SG_AT") or "600,1500,3000", "%d+") do AT[#AT + 1] = tonumber(v) end
local BACK = tonumber(os.getenv("SG_BACK") or "2")
local log = assert(io.open(OUT .. "/md_probe.txt", "w"))
local function p(...) log:write(string.format(...) .. "\n"); log:flush() end
local frame = 0
local listed = false
local VIDEO = { "vram", "cram", "vsram", "reg", "palette", "sprite", "sat", "hscroll", "vdp" }

local function looks_video(name)
  local lower = string.lower(name)
  for _, key in ipairs(VIDEO) do if string.find(lower, key, 1, true) then return true end end
  return false
end

local function list_all()
  local m = manager.machine
  p("system %s (%s) source %s", m.system.name, m.system.description, m.system.source_file)
  p("== devices")
  for tag, dev in pairs(m.devices) do p("  %-40s %s", tag, dev.shortname) end
  p("== regions")
  for tag, r in pairs(m.memory.regions) do p("  %-40s size=%d", tag, r.size) end
  p("== shares")
  for tag, s in pairs(m.memory.shares) do p("  %-40s size=%d", tag, s.size) end
  p("== palettes")
  for tag, pal in pairs(m.palettes) do p("  %-40s entries=%d", tag, pal.entries) end
  p("== screens")
  for tag, s in pairs(m.screens) do
    p("  %-40s %dx%d refresh %.4f", tag, s.width, s.height, s.refresh)
  end
  for tag, dev in pairs(m.devices) do
    local ok, items = pcall(function() return dev.items end)
    if ok and items then
      local names = {}
      for name in pairs(items) do names[#names + 1] = name end
      table.sort(names)
      if #names > 0 then
        p("== items of %s (%s)", tag, dev.shortname)
        for _, name in ipairs(names) do
          local okitem, it = pcall(emu.item, items[name])
          if okitem and it then p("  %-40s size=%d count=%d", name, it.size, it.count)
          else p("  %-40s (emu.item failed)", name) end
        end
      end
    end
  end
end

local function dump(at)
  local dir = string.format("%s/f%d", OUT, frame)
  os.execute(string.format('mkdir "%s" 2>nul', dir:gsub("/", "\\")))
  for tag, dev in pairs(manager.machine.devices) do
    local ok, items = pcall(function() return dev.items end)
    if ok and items then
      for name, index in pairs(items) do
        if looks_video(name) then
          local it = emu.item(index)
          local okb, block = pcall(function() return it:read_block(0, it.count * it.size) end)
          if okb and block then
            -- Windows file names ignore case: items such as m_CRAM and m_cram would overwrite each other
            local safe = name:gsub("[/%[%]]", "_")
            if safe ~= string.lower(safe) then safe = safe .. "_uc" end
            local file = string.format("%s/%s_%s.bin", dir, tag:gsub("[:/]", "_"), safe)
            local f = assert(io.open(file, "wb")); f:write(block); f:close()
          end
        end
      end
    end
  end
  for tag, s in pairs(manager.machine.screens) do
    local f = assert(io.open(dir .. "/shot.argb", "wb")); f:write(s:pixels()); f:close()
    p("dump frame %d (target %d): screen %s visible %dx%d", frame, at, tag, s.width, s.height)
  end
end

local last = 0
for _, v in ipairs(AT) do if v > last then last = v end end

-- SG_PRESS "field@from-to[;...]": hold an input field (name as in the ioport list) during a frame range
local PRESS = {}
for spec in string.gmatch(os.getenv("SG_PRESS") or "", "[^;]+") do
  local name, a, b = string.match(spec, "^(.-)@(%d+)%-(%d+)$")
  if name then PRESS[#PRESS + 1] = { name = name, from = tonumber(a), to = tonumber(b) } end
end

local function find_field(name)
  for _, port in pairs(manager.machine.ioport.ports) do
    for fname, field in pairs(port.fields) do
      if fname == name then return field end
    end
  end
end

local function list_ports()
  p("== ioports")
  for tag, port in pairs(manager.machine.ioport.ports) do
    for fname in pairs(port.fields) do p("  %-30s %s", tag, fname) end
  end
  for _, press in ipairs(PRESS) do
    press.field = find_field(press.name)
    p("press %s %d-%d: %s", press.name, press.from, press.to, press.field and "found" or "MISSING")
  end
end

sg_md_probe = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  if not listed then listed = true; list_all(); list_ports() end
  for _, press in ipairs(PRESS) do
    if press.field then press.field:set_value((frame >= press.from and frame <= press.to) and 1 or 0) end
  end
  for _, at in ipairs(AT) do
    if frame >= at - BACK and frame <= at then dump(at) end
  end
  if frame >= last then manager.machine:exit() end
end)
