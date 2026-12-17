-- spritegrab: raw capture plugin of Arcadeology.
-- Principio: Lua legge e basta, Python interpreta.
--
-- Configurazione da variabili d'ambiente:
--   SG_OUT         directory di sessione (obbligatoria, usare "/")
--   SG_FRAMES      esce dopo N frame (0 = mai, default 0)
--   (file SG_OUT/stop_request: uscita pulita, controllato ogni 60 frame)
--   SG_SHOT_EVERY  salva lo schermo ogni N frame (0 = mai, default 300)
--   SG_SHOT_FROM   no screenshots before this frame (stretch of a replayed game)
--   SG_SHARES      share da salvare ogni frame, separati da virgola (default: dalla tabella BOARDS)
--   SG_SAMPLE_EVERY / SG_SAMPLE_PHASE  campiona le share sparse configurate per il gioco
--   SG_SAMPLE_WINDOWS intervalli inclusivi di frame da campionare, es. "100-105,200-205"
--   SG_SHARE_EVERY / SG_SHARE_PHASE  le share 'sparse_shares' del gioco si salvano solo ai frame
--                  PHASE, PHASE+EVERY, ... (0 = ogni frame); il manifest riporta "every"/"phase"
--   SG_READS       letture CPU per frame dal profilo del gioco, "tag@cpu:indirizzo:byte[,...]"
--                  (es. "level@:maincpu:0x10E3B7:1"); sostituiscono quelle con lo stesso tag
--   SG_SPRITE_OWNER "cpu:table:entries:stride:register" (from the game profile's sprite_owner, e.g.
--                  ":maincpu:0xFFE000:80:8:A5"): the game builds its sprite list in RAM at `table`; when it
--                  writes the first word of an entry, `register` points to the game object drawing it. Frame read
--                  "sprite_owner": one uint32 LE per entry (0 = never written), the owners as they are at the
--                  end of the frame (the list the VDP receives in that frame's vertical blank).
--
-- Output in SG_OUT:
--   manifest.json            scritto all'uscita
--   regions/<tag>.bin        tutte le regioni ROM (gia' decifrate/linearizzate da MAME)
--   share_<tag>.bin          per ogni share per-frame: blocchi concatenati, uno per frame
--   sampled_share_<tag>.bin  campioni sparse con frame di riferimento nel manifest
--   palettes.bin             palette uniche, 256 x uint32 LE ARGB ciascuna (pen_color)
--   frames.jsonl             {"frame":n,"pal":k,"shot":"shots/n.argb"|null}
--   shots/<n>.argb           pixel dello schermo, uint32 LE ARGB, solo area visibile
--   preview.json             rewritten at every screenshot: {"frame","shot","width","height","reads":{tag:value}}
--                            (the app shows the latest screenshot while the capture runs)

local exports = {
  name = "spritegrab",
  version = "0.1.0",
  description = "Raw capture for Arcadeology",
  license = "PolyForm-Noncommercial-1.0.0",
  author = { name = "Arcadeology" },
}

-- watch: intervalli dello spazio programma della CPU principale scritti a runtime (registri write-only,
-- es. scroll); per ogni frame si salva l'ultimo valore scritto di ogni byte dell'intervallo.
local BOARDS = {
  gng = { shares = { ":spriteram", ":bgvideoram", ":fgvideoram" }, palette = ":palette", screen = ":screen",
          watch = { { ":maincpu", 0x3b08, 0x3b0b } } },
  bublbobl = { shares = { ":objectram", ":videoram" }, palette = ":palette", screen = ":screen" },
  ["88games"] = {
    shares = {}, palette = ":palette", screen = ":screen",
    reads = {
      { tag = "tile_ram", cpu = ":maincpu", start = 0x4000, size = 0x3800 },
      { tag = "zoom_ram", cpu = ":maincpu", start = 0x3800, size = 0x0800 },
      { tag = "sprite_ram", cpu = ":maincpu", start = 0x7c00, size = 0x0400 },
    },
    watch = {
      { ":maincpu", 0x5fc0, 0x5fcf },
      { ":maincpu", 0x5f84, 0x5f84 },
    },
  },
  -- CPS-2 / Neo Geo games need no entry: the family comes from the driver source file and the level byte from
  -- the game profile (SG_READS, written by the app / capture.ps1 -Reads)
}

-- Hardware families, recognised from the MAME driver source file when a set has no entry of its own
-- (or when its entry names the family): any CPS-2 game gets the same captures.
local FAMILIES = {
  cps2 = {
    source = "cps2%.cpp$",
    shares = { ":objram1", ":objram2", ":output", ":cps_b_regs" },
    -- 16 KB per frame together: with SG_SHARE_EVERY they are saved only every N frames (the rest stays per frame)
    sparse_shares = { [":objram1"] = true, [":objram2"] = true },
    sampled_shares = { ":gfxram", ":cps_a_regs" },
    palette = ":palette",
    screen = ":screen",
    watch = { { ":maincpu", 0x8040e0, 0x8040e1 } },   -- object RAM bank selector
  },
  -- Capcom CPS-1 (cps1.cpp): the sprite list lives in the graphics RAM and is copied by the driver at every vblank
  -- (m_buffered_obj, the list drawn in the next frame); the palette is copied from the graphics RAM only when the
  -- game writes the palette base register, so the palette device is dumped like CPS-2 (its m_save_pen save item
  -- is only filled when a state is saved).
  cps1 = {
    source = "cps1%.cpp$",
    shares = { ":cps_b_regs" },
    sampled_shares = { ":gfxram", ":cps_a_regs" },
    items = {
      -- 2 KB per frame: with SG_SHARE_EVERY saved only every N frames, like the CPS-2 object RAM
      { tag = "buffered_obj", device = ":", name = "0/m_buffered_obj", sparse = true },
    },
    palette = ":palette",
    screen = ":screen",
  },
  -- SNK Neo Geo: sprite VRAM and palette RAM are device save state items, not memory shares. The palette device
  -- is not dumped (16384 pens per frame would be slow): Python converts the palette RAM itself.
  neogeo = {
    source = "neogeo%.cpp$",
    shares = {},
    items = {
      -- 68 KB per frame: with SG_SHARE_EVERY saved only every N frames, like the CPS-2 sparse shares
      { tag = "videoram", device = ":spritegen", name = "0/m_videoram", sparse = true },
      -- 16 KB, changes rarely: unique blocks + per-frame index
      -- Some sets (mslug2) register no save items on the root device: then the active palette bank is read
      -- through the 68000 bus (0x400000, same words: verified on mslug), the bank is 0 and the shadow is bit 0
      -- of the system latch (not verified: no shadow seen yet).
      { tag = "paletteram", device = ":", name = "0/m_paletteram", dedupe = true,
        fallback = { space = ":maincpu", start = 0x400000, words = 0x1000 } },
      { tag = "palette_bank", device = ":", name = "0/m_palette_bank", fallback = { constant = 0, bytes = 4 } },
      { tag = "screen_shadow", device = ":", name = "0/m_screen_shadow",
        fallback = { device = ":systemlatch", name = "0/m_q", mask = 1 } },
      { tag = "auto_animation_counter", device = ":spritegen", name = "0/m_auto_animation_counter" },
      { tag = "auto_animation_disabled", device = ":spritegen", name = "0/m_auto_animation_disabled" },
      { tag = "fixed_layer_source", device = ":spritegen", name = "0/m_fixed_layer_source" },
    },
    -- BIOS_USER_MODE (Neo Geo BIOS RAM, every game): 0 boot, 1 title / demo, 2 game in progress
    -- (mslug: 1 from frame 708, 2 from the Start press). Separates the attract mode from the levels.
    reads = { { tag = "user_mode", cpu = ":maincpu", start = 0x10FDAF, size = 1 } },
    screen = ":screen",
  },
  -- Sega Mega Drive / Genesis consoles (mdconsole.cpp): the VDP (sega315_5313) keeps VRAM, CRAM, VSRAM and its
  -- registers as save items. Python renders the screen from them (pysg/boards/sega_megadrive.py).
  megadrive = {
    source = "mdconsole%.cpp$",
    shares = {},
    items = {
      -- 64 KB per frame: with SG_SHARE_EVERY saved only every N frames
      { tag = "vram", device = ":gen_vdp", name = "0/m_vram", sparse = true },
      -- 128 bytes each, change rarely: unique blocks + per-frame index
      { tag = "cram", device = ":gen_vdp", name = "0/m_cram", dedupe = true },
      { tag = "vsram", device = ":gen_vdp", name = "0/m_vsram", dedupe = true },
      { tag = "vdp_regs", device = ":gen_vdp", name = "0/m_regs", dedupe = true },
    },
    -- Some games (Gunstar Heroes) switch the display off during the vertical blank, for faster DMA, and back on
    -- before the visible lines: at the end of the frame register 1 says "off" although the screen shows a
    -- picture. Frame read "display_seen": 1 if the display was on at any moment of the frame (register 1 bit 6,
    -- at the frame start or written through the VDP control port).
    display_tap = { cpu = ":maincpu", lo = 0xC00004, hi = 0xC00007, vdp = ":gen_vdp", regs = "0/m_regs",
                    reg = 1, bit = 0x40, tag = "display_seen" },
    screen = ":megadriv",
  },
}

-- A frame item that the driver does not register as a save item: read from a CPU bus, a constant, or one bit of
-- another save item. Returns an entry like the save item ones, with read() giving the same bytes.
local function fallback_reader(m, fb)
  if fb.space then
    local cpu = m.devices[fb.space]
    if not cpu then return nil end
    local space = cpu.spaces["program"]
    local count = fb.words
    return { device = fb.space, name = string.format("bus 0x%X", fb.start), size = count * 2, read = function()
      -- read_range gives the same little-endian words as the loop below, ~800 times faster (64 KB: 0.2 ms)
      if space.read_range then return space:read_range(fb.start, fb.start + count * 2 - 1, 16, 2) end
      local parts = {}
      for i = 0, count - 1, 512 do
        local t = {}
        for j = i, math.min(i + 511, count - 1) do t[#t + 1] = space:read_u16(fb.start + j * 2) end
        parts[#parts + 1] = string.pack("<" .. string.rep("I2", #t), table.unpack(t))
      end
      return table.concat(parts)
    end }
  elseif fb.constant then
    local blob = string.rep("\0", fb.bytes)
    return { device = "", name = "constant", size = fb.bytes, read = function() return blob end }
  elseif fb.device then
    local dev = m.devices[fb.device]
    local index = dev and dev.items and dev.items[fb.name]
    if not index then return nil end
    local obj = emu.item(index)
    return { device = fb.device, name = fb.name, size = 1, read = function()
      return string.char(string.byte(obj:read_block(0, obj.size)) & (fb.mask or 0xFF))
    end }
  end
  return nil
end

local spritegrab = exports
local subs = {}
local st

local function safe_tag(tag) return (tag:gsub("^:", ""):gsub("[:/]", "_")) end

local function json_str(s) return '"' .. tostring(s):gsub('\\', '\\\\'):gsub('"', '\\"') .. '"' end

local function parse_sample_windows(raw)
  local windows = {}
  for item in (raw or ""):gmatch("[^,]+") do
    local first, last = item:match("^%s*(%d+)%s*%-%s*(%d+)%s*$")
    first, last = tonumber(first), tonumber(last)
    assert(first and last and first > 0 and last >= first,
      "spritegrab: intervallo SG_SAMPLE_WINDOWS non valido: " .. item)
    windows[#windows + 1] = { first, last }
  end
  return windows
end

local function should_sample(n)
  if st.sample_every > 0 and (n - st.sample_phase) % st.sample_every == 0 then return true end
  for _, window in ipairs(st.sample_windows) do
    if n >= window[1] and n <= window[2] then return true end
  end
  return false
end

local function read_all(obj, size)
  local parts, buf = {}, {}
  for i = 0, size - 1 do
    buf[#buf + 1] = obj:read_u8(i)
    if #buf == 4096 then parts[#parts + 1] = string.char(table.unpack(buf)); buf = {} end
  end
  if #buf > 0 then parts[#parts + 1] = string.char(table.unpack(buf)) end
  return table.concat(parts)
end

local function write_file(path, data)
  local f = assert(io.open(path, "wb")); f:write(data); f:close()
end

local function copy_table(source)
  local result = {}
  for key, value in pairs(source or {}) do result[key] = value end
  return result
end

local function board_cfg(m)
  local name = m.system.name
  local own = BOARDS[name] or BOARDS[m.system.parent]
  local family_name = own and own.family
  if not own or family_name then
    local source = tostring(m.system.source_file or "")
    for key, family in pairs(FAMILIES) do
      if key == family_name or (not family_name and source:match(family.source)) then family_name = key end
    end
  end
  local cfg
  if family_name and FAMILIES[family_name] then
    cfg = copy_table(FAMILIES[family_name])
    for key, value in pairs(own or {}) do
      if key == "reads" and cfg.reads then
        -- set-specific reads (e.g. the level byte) are added to the family's own (e.g. the Neo Geo BIOS mode)
        local merged = copy_table(cfg.reads)
        for _, read in ipairs(value) do merged[#merged + 1] = read end
        cfg.reads = merged
      else
        cfg[key] = value                                            -- set-specific additions
      end
    end
    cfg.family = family_name
  else
    cfg = copy_table(own or { shares = {}, palette = nil, screen = nil })
  end
  local env = os.getenv("SG_SHARES")
  if env and #env > 0 then
    cfg.shares = {}
    for t in env:gmatch("[^,]+") do cfg.shares[#cfg.shares + 1] = t end
  end
  -- SG_READS "tag@cpu:address:size[,...]" (e.g. "level@:maincpu:0x10E3B7:1"): per-game CPU reads from the game
  -- profile (the level byte); a read with the same tag as a built-in one replaces it
  for item in (os.getenv("SG_READS") or ""):gmatch("[^,]+") do
    local tag, cpu, address, size = item:match("^%s*([%w_]+)@(:[^:]+):(%w+):(%d+)%s*$")
    assert(tag, "spritegrab: SG_READS non valido: " .. item)
    local reads = {}
    for _, read in ipairs(cfg.reads or {}) do
      if read.tag ~= tag then reads[#reads + 1] = read end
    end
    reads[#reads + 1] = { tag = tag, cpu = cpu, start = tonumber(address), size = tonumber(size) }
    cfg.reads = reads
  end
  return cfg
end

local function start()
  if st then return end
  local out = os.getenv("SG_OUT")
  if not out then emu.print_error("spritegrab: SG_OUT non impostata, plugin inattivo"); return end
  local m = manager.machine
  local cfg = board_cfg(m)
  os.execute('mkdir "' .. out:gsub("/", "\\") .. '\\regions" 2>nul')
  os.execute('mkdir "' .. out:gsub("/", "\\") .. '\\shots" 2>nul')

  st = {
    out = out, cfg = cfg, frame = 0,
    max_frames = tonumber(os.getenv("SG_FRAMES") or "0"),
    stop_file = out .. "/stop_request",   -- created by the app (e.g. disk almost full): clean exit
    shot_every = tonumber(os.getenv("SG_SHOT_EVERY") or "300"),
    shot_from = tonumber(os.getenv("SG_SHOT_FROM") or "0") or 0,   -- no screenshots before this frame
    sample_every = tonumber(os.getenv("SG_SAMPLE_EVERY") or "0"),
    sample_phase = tonumber(os.getenv("SG_SAMPLE_PHASE") or "0"),
    sample_windows = parse_sample_windows(os.getenv("SG_SAMPLE_WINDOWS")),
    share_every = tonumber(os.getenv("SG_SHARE_EVERY") or "0") or 0,
    share_phase = tonumber(os.getenv("SG_SHARE_PHASE") or "1") or 1,
    share_files = {}, share_sizes = {}, sampled_share_files = {}, sampled_share_sizes = {},
    sampled_frames = {}, read_files = {},
    pal_ids = {}, pal_count = 0,
  }

  -- regioni: una volta sola
  st.regions = {}
  for tag, r in pairs(m.memory.regions) do
    write_file(out .. "/regions/" .. safe_tag(tag) .. ".bin", read_all(r, r.size))
    st.regions[#st.regions + 1] = { tag = tag, size = r.size }
  end

  for _, tag in ipairs(cfg.shares) do
    local s = m.memory.shares[tag]
    if s then
      st.share_files[tag] = assert(io.open(out .. "/share_" .. safe_tag(tag) .. ".bin", "wb"))
      st.share_sizes[tag] = s.size
    else
      emu.print_error("spritegrab: share non trovata " .. tag)
    end
  end
  if st.sample_every > 0 or #st.sample_windows > 0 then
    for _, tag in ipairs(cfg.sampled_shares or {}) do
      local s = m.memory.shares[tag]
      if s then
        st.sampled_share_files[tag] = assert(
          io.open(out .. "/sampled_share_" .. safe_tag(tag) .. ".bin", "wb")
        )
        st.sampled_share_sizes[tag] = s.size
      else
        emu.print_error("spritegrab: share campionata non trovata " .. tag)
      end
    end
  end
  for _, r in ipairs(cfg.reads or {}) do
    local cpu = m.devices[r.cpu]
    if cpu then
      local filename = "read_" .. r.tag .. ".bin"
      st.read_files[#st.read_files + 1] = {
        tag = r.tag, cpu = r.cpu, start = r.start, size = r.size, file = filename,
        space = cpu.spaces["program"], handle = assert(io.open(out .. "/" .. filename, "wb")),
      }
    else
      emu.print_error("spritegrab: CPU non trovata per la lettura " .. r.tag .. ": " .. r.cpu)
    end
  end
  local tap = cfg.display_tap
  if tap then
    local cpu = m.devices[tap.cpu]
    local vdp = m.devices[tap.vdp]
    local index = vdp and vdp.items and vdp.items[tap.regs]
    if cpu and index then
      local regs = emu.item(index)
      local function display_on() return (regs:read(tap.reg) & tap.bit) ~= 0 end
      local filename = "read_" .. tap.tag .. ".bin"
      local entry = {
        tag = tap.tag, cpu = tap.vdp, start = tap.reg, size = 1, file = filename,
        handle = assert(io.open(out .. "/" .. filename, "wb")), seen = display_on(),
      }
      -- a register write is the word 100r rrrr dddd dddd
      entry.tap = cpu.spaces["program"]:install_write_tap(tap.lo, tap.hi, "sg_display", function(offset, data, mask)
        if mask == 0xffff and (data & 0xE000) == 0x8000 and ((data >> 8) & 0x1F) == tap.reg
            and (data & tap.bit) ~= 0 then
          entry.seen = true
        end
      end)
      -- value of the frame just ended; the next frame starts with the display as it is now
      entry.value = function()
        local seen = entry.seen and 1 or 0
        entry.seen = display_on()
        return seen
      end
      st.read_files[#st.read_files + 1] = entry
    else
      emu.print_error("spritegrab: VDP non trovato per " .. tap.tag)
    end
  end
  -- Frame read "buttons": bit 0 = a Start button held, bit 1 = a coin inserted. Tells the intro and the demo of a
  -- recorded game from the game itself.
  local starts, coins = {}, {}
  for _, port in pairs(m.ioport.ports) do
    for name, field in pairs(port.fields) do
      local class = field.type_class
      if class ~= "dipswitch" and class ~= "config" then
        if name:match("^%d Players? Start$") or name:match("^P%d Start$") then
          starts[#starts + 1] = { port = port, field = field }
        elseif name:match("^Coin %d+$") then
          coins[#coins + 1] = { port = port, field = field }
        end
      end
    end
  end
  if #starts > 0 then
    local function held(list)
      for _, one in ipairs(list) do
        if ((one.port:read() ~ one.field.defvalue) & one.field.mask) ~= 0 then return true end
      end
      return false
    end
    st.read_files[#st.read_files + 1] = {
      tag = "buttons", cpu = ":maincpu", start = 0, size = 1, file = "read_buttons.bin",
      handle = assert(io.open(out .. "/read_buttons.bin", "wb")),
      value = function() return (held(starts) and 1 or 0) + (held(coins) and 2 or 0) end,
    }
  end
  local owner_cpu, owner_table, owner_entries, owner_stride, owner_register =
    string.match(os.getenv("SG_SPRITE_OWNER") or "", "^(.-):(%w+):(%d+):(%d+):(%w+)$")
  if owner_cpu then
    local cpu = m.devices[owner_cpu]
    local register = cpu and cpu.state[owner_register]
    if register then
      local first, entries, stride = tonumber(owner_table), tonumber(owner_entries), tonumber(owner_stride)
      local owners = {}
      for slot = 1, entries do owners[slot] = 0 end
      local filename = "read_sprite_owner.bin"
      local entry = {
        tag = "sprite_owner", cpu = owner_cpu, start = first, size = entries * 4, file = filename,
        handle = assert(io.open(out .. "/" .. filename, "wb")),
      }
      entry.tap = cpu.spaces["program"]:install_write_tap(first, first + entries * stride - 1, "sg_owner",
        function(offset, data, mask)
          local relative = offset - first
          if relative % stride == 0 then owners[relative // stride + 1] = register.value & 0xFFFFFFFF end
        end)
      entry.blob = function()
        local parts = {}
        for slot = 1, entries do parts[slot] = string.pack("<I4", owners[slot]) end
        return table.concat(parts)
      end
      st.read_files[#st.read_files + 1] = entry
      emu.print_info("spritegrab: sprite owners from " .. owner_register .. " at " .. owner_table)
    else
      emu.print_error("spritegrab: SG_SPRITE_OWNER non valido: " .. os.getenv("SG_SPRITE_OWNER"))
    end
  end
  st.items = {}
  for _, it in ipairs(cfg.items or {}) do
    local dev = m.devices[it.device]
    local index = dev and dev.items and dev.items[it.name]
    local entry
    if index then
      local obj = emu.item(index)
      entry = { device = it.device, name = it.name, item = obj, size = obj.count * obj.size }
    elseif it.fallback then
      entry = fallback_reader(m, it.fallback)
    end
    if entry then
      entry.tag, entry.sparse, entry.dedupe, entry.file = it.tag, it.sparse, it.dedupe, "item_" .. it.tag .. ".bin"
      entry.handle = assert(io.open(out .. "/" .. entry.file, "wb"))
      if it.dedupe then
        entry.index_file = "item_" .. it.tag .. ".idx"
        entry.index_handle = assert(io.open(out .. "/" .. entry.index_file, "wb"))
        entry.ids, entry.count = {}, 0
      end
      st.items[#st.items + 1] = entry
    else
      emu.print_error("spritegrab: save item non trovato " .. it.device .. " " .. it.name)
    end
  end
  st.watch = {}
  for _, w in ipairs(cfg.watch or {}) do
    local cpu = m.devices[w[1]]
    if cpu then
      local wst = { tag = w[1], lo = w[2], hi = w[3], vals = {} }
      for a = w[2], w[3] do wst.vals[a] = 0 end
      wst.tap = cpu.spaces["program"]:install_write_tap(w[2], w[3], "sg_watch", function(offset, data, mask)
        wst.vals[offset] = data & 0xff
      end)
      wst.file = assert(io.open(string.format("%s/watch_%04x_%04x.bin", out, w[2], w[3]), "wb"))
      st.watch[#st.watch + 1] = wst
    end
  end
  st.pal = cfg.palette and m.palettes[cfg.palette]
  st.pal_file = assert(io.open(out .. "/palettes.bin", "wb"))
  st.frames_file = assert(io.open(out .. "/frames.jsonl", "w"))
  st.screen = cfg.screen and m.screens[cfg.screen] or nil
  if cfg.screen and not st.screen then
    -- other machines of the same family may name their screen differently: use the only / first one
    for _, s in pairs(m.screens) do st.screen = s; break end
  end
  if not st.screen then for _, s in pairs(m.screens) do st.screen = s; break end end
  emu.print_info("spritegrab: cattura attiva su " .. m.system.name .. (cfg.family and (" (famiglia " .. cfg.family .. ")") or "")
    .. " -> " .. out)
end

local function on_frame()
  if not st then return end
  local m = manager.machine
  st.frame = st.frame + 1
  local n = st.frame
  if n == 1 and st.screen then
    -- screen frame number - plugin frame (CPS-1 star colours cycle with the screen frame number)
    local ok, number = pcall(function() return st.screen:frame_number() end)
    if ok and type(number) == "number" then st.frame_number_offset = number - n end
  end

  local sparse_frame = st.share_every <= 0
    or (n >= st.share_phase and (n - st.share_phase) % st.share_every == 0)
  for tag, f in pairs(st.share_files) do
    if sparse_frame or not st.cfg.sparse_shares or not st.cfg.sparse_shares[tag] then
      f:write(read_all(m.memory.shares[tag], st.share_sizes[tag]))
    end
  end
  if should_sample(n) then
    for tag, f in pairs(st.sampled_share_files) do
      f:write(read_all(m.memory.shares[tag], st.sampled_share_sizes[tag]))
    end
    st.sampled_frames[#st.sampled_frames + 1] = n
  end
  for _, r in ipairs(st.read_files) do
    local b = {}
    if r.blob then
      r.handle:write(r.blob())     -- bytes computed by the plugin (sprite_owner)
    elseif r.value then
      -- a value computed by the plugin (e.g. the Mega Drive display_seen), one byte per frame
      r.last = r.value()
      r.handle:write(string.char(r.last))
    else
      for address = r.start, r.start + r.size - 1 do
        b[#b + 1] = r.space:read_u8(address)
        if #b == 4096 then
          r.handle:write(string.char(table.unpack(b)))
          b = {}
        end
      end
      if #b > 0 then r.handle:write(string.char(table.unpack(b))) end
      if r.size == 1 then r.last = b[1] end
    end
  end
  for _, it in ipairs(st.items) do
    if not it.sparse or sparse_frame then
      local blob = it.read and it.read() or it.item:read_block(0, it.size)   -- second argument in bytes
      if it.dedupe then
        local id
        if blob == it.last_blob then id = it.last_id else id = it.ids[blob] end
        if not id then
          id = it.count
          it.ids[blob] = id
          it.count = it.count + 1
          it.handle:write(blob)
        end
        it.last_blob, it.last_id = blob, id
        it.index_handle:write(string.pack("<I4", id))
      else
        it.handle:write(blob)
      end
    end
  end
  for _, w in ipairs(st.watch) do
    local b = {}
    for a = w.lo, w.hi do b[#b + 1] = w.vals[a] end
    w.file:write(string.char(table.unpack(b)))
  end

  local pal_id = -1
  if st.pal then
    local vals = {}
    for i = 0, st.pal.entries - 1 do vals[#vals + 1] = string.pack("<I4", st.pal:pen_color(i)) end
    local blob = table.concat(vals)
    pal_id = st.pal_ids[blob]
    if not pal_id then
      pal_id = st.pal_count
      st.pal_ids[blob] = pal_id
      st.pal_count = st.pal_count + 1
      st.pal_file:write(blob)
    end
  end

  local shot = "null"
  if st.shot_every > 0 and n % st.shot_every == 0 and n >= st.shot_from and st.screen then
    local rel = string.format("shots/%06d.argb", n)
    local pixels = st.screen:pixels()
    local expected = st.screen.width * st.screen.height * 4
    if #pixels < expected then error("spritegrab: screen:pixels() ha restituito dati incompleti") end
    write_file(st.out .. "/" .. rel, pixels:sub(1, expected))
    shot = json_str(rel)
    local reads = {}
    for _, r in ipairs(st.read_files) do
      if r.last then reads[#reads + 1] = string.format("%s:%d", json_str(r.tag), r.last) end
    end
    -- written to a temporary file and renamed, so the app never reads a half-written preview
    local ok_turn, turn = pcall(function() return manager.machine.system.orientation end)
    write_file(st.out .. "/preview.json.tmp", string.format(
      '{"frame":%d,"shot":%s,"width":%d,"height":%d,"orientation":%s,"reads":{%s}}\n',
      n, shot, st.screen.width, st.screen.height, json_str(ok_turn and tostring(turn) or ""), table.concat(reads, ",")))
    os.remove(st.out .. "/preview.json")
    os.rename(st.out .. "/preview.json.tmp", st.out .. "/preview.json")
  end
  st.frames_file:write(string.format('{"frame":%d,"pal":%d,"shot":%s}\n', n, pal_id, shot))

  if st.max_frames > 0 and n >= st.max_frames then m:exit() end
  -- a stop request from outside (the app's disk space watch): exit like at the end, so the manifest is written
  if n % 60 == 0 then
    local request = io.open(st.stop_file, "r")
    if request then
      request:close()
      emu.print_info("spritegrab: stop requested at frame " .. n)
      m:exit()
    end
  end
end

local function stop()
  if not st then return end
  local m = manager.machine
  for _, f in pairs(st.share_files) do f:close() end
  for _, f in pairs(st.sampled_share_files) do f:close() end
  for _, r in ipairs(st.read_files) do
    r.handle:close()
    if r.tap then r.tap:remove() end
  end
  local items = {}
  for _, it in ipairs(st.items) do
    it.handle:close()
    local extra = ""
    if it.dedupe then
      it.index_handle:close()
      extra = string.format(',"index_file":%s,"unique":%d', json_str(it.index_file), it.count)
    elseif it.sparse and st.share_every > 0 then
      extra = string.format(',"every":%d,"phase":%d', st.share_every, st.share_phase)
    end
    items[#items + 1] = string.format('{"tag":%s,"device":%s,"name":%s,"file":%s,"size":%d%s}',
      json_str(it.tag), json_str(it.device), json_str(it.name), json_str(it.file), it.size, extra)
  end
  local watches = {}
  for _, w in ipairs(st.watch) do
    w.file:close()
    if w.tap then w.tap:remove() end
    watches[#watches + 1] = string.format('{"cpu":%s,"start":%d,"end":%d,"file":%s}', json_str(w.tag), w.lo, w.hi,
      json_str(string.format("watch_%04x_%04x.bin", w.lo, w.hi)))
  end
  st.pal_file:close()
  st.frames_file:close()
  local regions, shares, sampled_shares = {}, {}, {}
  local reads = {}
  for _, r in ipairs(st.regions) do
    regions[#regions + 1] = string.format('{"tag":%s,"file":%s,"size":%d}', json_str(r.tag),
      json_str("regions/" .. safe_tag(r.tag) .. ".bin"), r.size)
  end
  for tag, size in pairs(st.share_sizes) do
    local sparse = ""
    if st.share_every > 0 and st.cfg.sparse_shares and st.cfg.sparse_shares[tag] then
      -- one block per frame phase, phase + every, ... (frame numbers as in frames.jsonl)
      sparse = string.format(',"every":%d,"phase":%d', st.share_every, st.share_phase)
    end
    shares[#shares + 1] = string.format('{"tag":%s,"file":%s,"size":%d%s}', json_str(tag),
      json_str("share_" .. safe_tag(tag) .. ".bin"), size, sparse)
  end
  local sample_frames = {}
  for _, frame in ipairs(st.sampled_frames) do
    sample_frames[#sample_frames + 1] = tostring(frame)
  end
  for tag, size in pairs(st.sampled_share_sizes) do
    sampled_shares[#sampled_shares + 1] = string.format(
      '{"tag":%s,"file":%s,"size":%d,"frames":[%s]}',
      json_str(tag), json_str("sampled_share_" .. safe_tag(tag) .. ".bin"),
      size, table.concat(sample_frames, ","))
  end
  for _, r in ipairs(st.read_files) do
    reads[#reads + 1] = string.format(
      '{"tag":%s,"cpu":%s,"start":%d,"size":%d,"file":%s}',
      json_str(r.tag), json_str(r.cpu), r.start, r.size, json_str(r.file))
  end
  local w, h = 0, 0
  if st.screen then w, h = st.screen.width, st.screen.height end
  -- refresh rate (Hz): the game's real time for frame numbers (Neo Geo 59.19, not 60)
  local refresh = ""
  if st.frame_number_offset then refresh = ',"frame_number_offset":' .. st.frame_number_offset end
  if st.screen then
    local ok, hz = pcall(function() return st.screen.refresh end)
    if ok and type(hz) == "number" and hz > 0 then refresh = refresh .. ',"refresh":' .. (string.format('%.6f', hz):gsub(',', '.')) end  -- '.' whatever the locale
  end
  -- how the monitor is mounted ("rot270"): the pictures in video memory may lie on their side
  local ok_turn, turn = pcall(function() return m.system.orientation end)
  if ok_turn and type(turn) == "string" then refresh = refresh .. ',"orientation":' .. json_str(turn) end
  -- a cartridge (capture.ps1 -Machine): the session belongs to the cartridge, not to the system that runs it
  local setname = os.getenv("SG_SETNAME")
  local machine = ""
  if setname and #setname > 0 then
    machine = ',\n "machine":' .. json_str(m.system.name)
  else
    setname = m.system.name
  end
  local man = string.format(
    '{\n "schema":1%s,\n "setname":%s,\n "parent":%s,\n "mame_version":%s,\n "frames":%d,\n' ..
    ' "screen":{"width":%d,"height":%d%s},\n "palette_entries":%d,\n "palettes":%d,\n' ..
    ' "regions":[%s],\n "frame_shares":[%s],\n "sampled_frame_shares":[%s],\n' ..
    ' "frame_reads":[%s],\n "frame_items":[%s],\n "watches":[%s]%s\n}\n',
    machine, json_str(setname), json_str(m.system.parent), json_str(emu.app_version()), st.frame,
    w, h, refresh, st.pal and st.pal.entries or 0, st.pal_count,
    table.concat(regions, ","), table.concat(shares, ","), table.concat(sampled_shares, ","),
    table.concat(reads, ","), table.concat(items, ","), table.concat(watches, ","),
    st.cfg.family and (',\n "family":' .. json_str(st.cfg.family)) or "")
  write_file(st.out .. "/manifest.json", man)
  emu.print_info(string.format("spritegrab: %d frame, %d palette uniche", st.frame, st.pal_count))
  st = nil
end

function spritegrab.startplugin()
  subs.reset = emu.add_machine_reset_notifier(start)
  subs.frame = emu.add_machine_frame_notifier(on_frame)
  subs.stop = emu.add_machine_stop_notifier(stop)
end

return exports
