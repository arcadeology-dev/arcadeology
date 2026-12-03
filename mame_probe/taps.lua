-- M4: chi scrive la sprite RAM? Write tap su un intervallo della CPU principale, log del PC.
-- Env: SG_OUT (dir), SG_FRAMES (stop), SG_START, SG_END (intervallo, default 0x1e00-0x1fff)
--      SG_WATCH_BANK (indirizzo del registro di bank da tracciare, opzionale)
local OUT = os.getenv("SG_OUT") or "."
local MAXF = tonumber(os.getenv("SG_FRAMES") or "3000")
local A0 = tonumber(os.getenv("SG_START") or "0x1e00")
local A1 = tonumber(os.getenv("SG_END") or "0x1fff")
local BANKREG = os.getenv("SG_WATCH_BANK") and tonumber(os.getenv("SG_WATCH_BANK"))

local cpu = manager.machine.devices[":maincpu"]
local space = cpu.spaces["program"]
local st = cpu.state
local pc_item = st["CURPC"] or st["PC"]

local frame = 0
local counts = {}   -- pc -> {n=, first=, offs_min=, offs_max=}
local samples = io.open(OUT .. "/taps_samples.txt", "w")
local nsamples = 0
local bank_writes = {}

tap = space:install_write_tap(A0, A1, "sg_tap", function(offset, data, mask)
  local pc = pc_item.value
  local c = counts[pc]
  if not c then
    c = { n = 0, first = frame, lo = offset, hi = offset }
    counts[pc] = c
  end
  c.n = c.n + 1
  if offset < c.lo then c.lo = offset end
  if offset > c.hi then c.hi = offset end
  if nsamples < 4000 then
    samples:write(string.format("f=%d pc=%04x addr=%04x data=%02x\n", frame, pc, offset, data & 0xff))
    nsamples = nsamples + 1
  end
end)

if BANKREG then
  tap_bank = space:install_write_tap(BANKREG, BANKREG, "sg_bank", function(offset, data, mask)
    local v = data & 0xff
    bank_writes[v] = (bank_writes[v] or 0) + 1
  end)
end

sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  if frame >= MAXF then
    samples:close()
    local f = io.open(OUT .. "/taps_pc.txt", "w")
    local keys = {}
    for pc in pairs(counts) do keys[#keys + 1] = pc end
    table.sort(keys, function(a, b) return counts[a].n > counts[b].n end)
    for _, pc in ipairs(keys) do
      local c = counts[pc]
      f:write(string.format("pc=%04x writes=%d first_frame=%d range=%04x-%04x\n", pc, c.n, c.first, c.lo, c.hi))
    end
    for v, n in pairs(bank_writes) do f:write(string.format("bank %02x writes=%d\n", v, n)) end
    f:close()
    manager.machine:exit()
  end
end)
