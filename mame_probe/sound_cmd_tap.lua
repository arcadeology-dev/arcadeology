-- Registra le scritture della CPU principale in un intervallo (default 0xFA00-0xFA7F, comando sonoro di bublbobl):
-- frame, PC, indirizzo, valore. Env: SG_OUT, SG_FRAMES, SG_START, SG_END, SG_CPU (default :maincpu)
local OUT = os.getenv("SG_OUT") or "."
local MAXF = tonumber(os.getenv("SG_FRAMES") or "3000")
local A0 = tonumber(os.getenv("SG_START") or "0xfa00")
local A1 = tonumber(os.getenv("SG_END") or "0xfa7f")
local cpu = manager.machine.devices[os.getenv("SG_CPU") or ":maincpu"]
local pcI = cpu.state["CURPC"] or cpu.state["PC"]
local frame = 0
local f = assert(io.open(OUT .. "/sound_cmds.txt", "w"))
sg_tap = cpu.spaces["program"]:install_write_tap(A0, A1, "sg_sndtap", function(offset, data, mask)
  f:write(string.format("frame=%d pc=%04x addr=%04x value=%d (0x%02x)\n", frame, pcI.value, offset, data & 0xff, data & 0xff))
end)
sg_sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  if frame >= MAXF then f:close(); manager.machine:exit() end
end)
