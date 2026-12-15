-- Sound test generico: zittisce il programma principale (patch ROM), poi per ogni traccia invia il codice al registro
-- del comando sonoro e registra l'uscita audio in WAV.
-- Env obbligatorie:
--   SG_TRACKS  file di testo, una riga per traccia: "codice|nome_file.wav|secondi_max"
--   SG_OUT     cartella di destinazione (percorso assoluto, con /)
--   SG_CMD     indirizzo del comando sonoro nello spazio della CPU principale (es. 0xfa00)
--   SG_IRQ     (opz.) indirizzo a cui scrivere per notificare la CPU audio del comando
-- Env opzionali:
--   SG_RESET   indirizzo del reset della CPU audio (scritto 0xFF poi 0x00) prima di ogni traccia
--   SG_INIT    codici inviati 3 frame dopo il reset, separati da virgola
--   SG_STOP    codici di stop inviati prima di ogni traccia (uno per frame), separati da virgola (es. "0x00")
--   SG_GAP     frame di attesa tra lo stop e la traccia (default 60)
--   SG_IDLE    (opz.) valore "nessun comando" scritto il frame dopo ogni comando (es. 0xff per gng)
--   SG_PATCH   patch ROM "offset:hexbytes[;...]" nella regione :maincpu, applicate dopo SG_BOOT frame
--   SG_BOOT    frame da attendere prima di iniziare (default 300)
--   SG_HALT    ottimizzazione: ferma le CPU inutili dopo il boot. "tag:indirizzo:hexbytes[;...]": scrive i byte
--              (un loop di halt) nello spazio programma della CPU e vi porta il PC. Es. ":subcpu:0xf7f0:f376"
--   SG_KICK    indirizzi da scrivere a ogni frame (watchdog) se la CPU principale e' ferma, separati da virgola
--   SG_EARLY   1 = interruzione anticipata: registra a blocchi da SG_CHUNK secondi (default 5) in OUT/chunks/,
--              rilegge ogni blocco e si ferma su silenzio prolungato o, per le musiche, dopo aver riconosciuto il giro
--              (registra fino a ~intro + 2 giri + 5 s). Il WAV finale si ricompone con `python -m pysg audio`.
-- QSound protocol (CPS-1.5/CPS-2), SG_PROTOCOL=qsound: the command goes where the game puts it, in the shared RAM
-- the audio CPU sees at SG_QS_CMD (default 0xC000; the 68000 sees it at 0x618000, one byte per word): 16-bit code
-- high byte at SG_QS_CMD, low byte at SG_QS_CMD+1, then 0 at SG_QS_CMD+0x0F (the audio CPU answers 0xFF). The other
-- parameter bytes are left as the game's last command set them, so SG_QS_WAIT (68000 address of the trigger, e.g.
-- 0x61801E) makes the test start only after the game has sent its first sound command (or after SG_QS_WAIT_MAX
-- frames). Codes and stop as in the M1 lists (stop 0xFF00).
-- Mailbox protocol (Mega Drive drivers such as Gods'), SG_PROTOCOL=mailbox: the audio CPU (SG_MB_CPU, e.g.
-- ":genesis_snd_z80") reads command bytes from its own RAM, where the main CPU leaves them. Music codes and the stop
-- codes go to SG_MB_MUSIC, the tracks named sfx_* to SG_MB_SFX; the audio CPU sets them back to 0xFF itself.
-- SG_MB_READY "addr=value" is written to the audio CPU RAM every frame once the test runs (the main CPU's "new
-- commands" handshake: Gods' Z80 waits in its interrupt until 0x1FAD is 0). SG_POKE16 "addr=value[,...]": 16-bit
-- writes to the main CPU space, once after SG_HALT (e.g. release the Z80 bus the halted 68000 may hold).
-- Call protocol (sound drivers run by the main CPU itself, such as Gunstar Heroes' 68000 SMPS driver),
-- SG_PROTOCOL=call: the code goes to the driver's request byte SG_CALL_QUEUE (main CPU space); after SG_HALT the
-- main CPU runs only the driver: every frame it is sent to a stub written at SG_CALL_STUB (default 0xFF0000,
-- "jsr SG_CALL; bra *") with its stack at SG_CALL_STACK (default 0xFFF000) and interrupts masked.
-- SG_LEARN_STOP=1 (latch protocol): the boot waits for the game's own first sound command (any value but SG_IDLE,
-- up to SG_QS_WAIT_MAX frames) and adds it to the stop codes: CPS-1 games silence everything with it at power on
-- (Final Fight 0xF0), while the stop of the M1 lists (0xF7) ends the music only and leaves looping effects playing.
-- SG_HALT ":tag:scan": stops the CPU cleanly on the first "bra *" (0x60FE) of its decrypted opcode space, with
-- interrupts masked (SR 0x2700): no exception handler runs (CPS-2 cannot execute a loop written in work RAM).
local OUT = assert(os.getenv("SG_OUT"), "SG_OUT mancante")
local PROTOCOL = os.getenv("SG_PROTOCOL") or "latch"
local CMD = PROTOCOL == "latch" and tonumber((assert(os.getenv("SG_CMD"), "SG_CMD mancante"))) or nil
local IRQ = os.getenv("SG_IRQ") and tonumber(os.getenv("SG_IRQ"))
local QS_CMD = tonumber(os.getenv("SG_QS_CMD") or "0xC000")
local QS_WAIT = os.getenv("SG_QS_WAIT") and tonumber(os.getenv("SG_QS_WAIT"))
local QS_WAIT_MAX = tonumber(os.getenv("SG_QS_WAIT_MAX") or "3600")
local LEARN_STOP = PROTOCOL == "latch" and os.getenv("SG_LEARN_STOP") == "1"
local game_sent_sound = QS_WAIT == nil and not LEARN_STOP
local learned_stop
local RESET = os.getenv("SG_RESET") and tonumber(os.getenv("SG_RESET"))
local function list(env)
  local t = {}
  for v in (os.getenv(env) or ""):gmatch("[^,]+") do t[#t + 1] = tonumber(v) end
  return t
end
local INIT, STOP, KICK = list("SG_INIT"), list("SG_STOP"), list("SG_KICK")
local BOOT = tonumber(os.getenv("SG_BOOT") or "300")
local GAP = tonumber(os.getenv("SG_GAP") or "60")
local EARLY = os.getenv("SG_EARLY") == "1"
local IDLE = os.getenv("SG_IDLE") and tonumber(os.getenv("SG_IDLE"))
local idle_pending = false
local MB_MUSIC = os.getenv("SG_MB_MUSIC") and tonumber(os.getenv("SG_MB_MUSIC"))
local MB_SFX = os.getenv("SG_MB_SFX") and tonumber(os.getenv("SG_MB_SFX"))
local MB_READY_ADDR, MB_READY_VALUE
do
  local a, v = (os.getenv("SG_MB_READY") or ""):match("^%s*([^=]+)=([^=]+)%s*$")
  if a then MB_READY_ADDR, MB_READY_VALUE = tonumber(a), tonumber(v) end
end
local mb_ready = false     -- the handshake starts with the test, after the boot
local CALL = os.getenv("SG_CALL") and tonumber(os.getenv("SG_CALL"))
local CALL_QUEUE = os.getenv("SG_CALL_QUEUE") and tonumber(os.getenv("SG_CALL_QUEUE"))
local CALL_STUB = tonumber(os.getenv("SG_CALL_STUB") or "0xFF0000")
local CALL_STACK = tonumber(os.getenv("SG_CALL_STACK") or "0xFFF000")
local call_ready, call_busy = false, -1     -- -1: the first call starts from the halt loop
local function mailbox_space()
  return manager.machine.devices[os.getenv("SG_MB_CPU") or ":audiocpu"].spaces["program"]
end
local function send(v, effect)
  if PROTOCOL == "call" then
    manager.machine.devices[":maincpu"].spaces["program"]:write_u8((assert(CALL_QUEUE, "SG_CALL_QUEUE mancante")), v)
    return
  end
  if PROTOCOL == "mailbox" then
    local slot = effect and MB_SFX or MB_MUSIC
    assert(slot, "SG_MB_MUSIC / SG_MB_SFX mancante")
    mailbox_space():write_u8(slot, v)
    return
  end
  if PROTOCOL == "qsound" then
    local audio = manager.machine.devices[":audiocpu"].spaces["program"]
    audio:write_u8(QS_CMD, (v >> 8) & 0xFF)
    audio:write_u8(QS_CMD + 1, v & 0xFF)
    audio:write_u8(QS_CMD + 0x0F, 0x00)
    return
  end
  local space = manager.machine.devices[":maincpu"].spaces["program"]
  space:write_u8(CMD, v)
  if IRQ then space:write_u8(IRQ, v) end
  idle_pending = IDLE ~= nil
end
local CHUNK_S = tonumber(os.getenv("SG_CHUNK") or "5")
local m = manager.machine
local screen = m.screens[":screen"]
if not screen then for _, sc in pairs(m.screens) do screen = sc; break end end
local FPS = 1 / screen.frame_period

-- Live tracks, code "live" or "live:<frame>": the game's own sound, recorded while it runs freely from that frame
-- (default 1) for the track's seconds, before the main CPU is stopped (music the game plays with the help of its main
-- CPU, e.g. Gods' title theme). They are recorded first, in their order, during the boot; the boot waits for them.
local tracks, lives = {}, {}
for line in io.lines((assert(os.getenv("SG_TRACKS"), "SG_TRACKS mancante"))) do
  local code, name, secs = line:match("^%s*([^|]+)|([^|]+)|([^|]+)")
  if code then
    local from = code:match("^%s*live%s*:?%s*(%d*)%s*$")
    if from then
      lives[#lives + 1] = { name = name, max_s = tonumber(secs), from = tonumber(from) or 1 }
    else
      tracks[#tracks + 1] = { code = tonumber(code), name = name, max_s = tonumber(secs) }
    end
  end
end
local live_i, live_t0 = 1, nil

local space = m.devices[":maincpu"].spaces["program"]
local log = assert(io.open(OUT .. "/soundtest_log.txt", "w"))
local function p(...) log:write(string.format(...) .. "\n"); log:flush() end
-- wait for the game's own first sound command, so the parameter bytes of the command area hold its values
wait_tap = nil
if QS_WAIT then
  wait_tap = space:install_write_tap(QS_WAIT, QS_WAIT + 1, "sg_qs_wait", function()
    game_sent_sound = true
  end)
end
if LEARN_STOP then
  -- the latch is one byte of a 16-bit word (CPS-1: 0x800181, the low byte)
  wait_tap = space:install_write_tap(CMD & ~1, CMD | 1, "sg_learn_stop", function(offset, data, mask)
    local value = (CMD & 1 == 1) and (data & 0xFF) or ((data >> 8) & 0xFF)
    if learned_stop == nil and value ~= IDLE then
      learned_stop = value
      game_sent_sound = true
    end
  end)
end
p("tracce: %d, fps %.3f, early=%s", #tracks + #lives, FPS, tostring(EARLY))
if EARLY then os.execute('mkdir "' .. OUT:gsub("/", "\\") .. '\\chunks" 2>nul') end

local function patch()
  local spec = os.getenv("SG_PATCH")
  if spec then
    local rom = m.memory.regions[":maincpu"]
    for item in spec:gmatch("[^;]+") do
      local off, hex = item:match("^%s*([^:]+):(%x+)%s*$")
      off = tonumber(off)
      for i = 0, #hex / 2 - 1 do rom:write_u8(off + i, tonumber(hex:sub(2 * i + 1, 2 * i + 2), 16)) end
    end
    p("patch ROM applicate")
  end
  local halt = os.getenv("SG_HALT")
  if halt then
    for item in halt:gmatch("[^;]+") do
      local scan_tag = item:match("^%s*(:[^:]+):scan%s*$")
      if scan_tag then
        local dev = m.devices[scan_tag]
        local ops = dev.spaces["opcodes"] or dev.spaces["program"]
        local loop_at
        for addr = 0x400, 0x3FFFFE, 2 do
          if ops:read_u16(addr) == 0x60FE then loop_at = addr; break end
        end
        assert(loop_at, "nessun 'bra *' trovato per fermare " .. scan_tag)
        dev.state["SR"].value = 0x2700
        dev.state["PC"].value = loop_at
        p("CPU %s fermata su bra * a 0x%x (SR 0x2700)", scan_tag, loop_at)
      else
        local tag, addr, hex = item:match("^%s*(:[^:]+):([^:]+):(%x+)%s*$")
        addr = tonumber(addr)
        local dev = m.devices[tag]
        local sp = dev.spaces["program"]
        for i = 0, #hex / 2 - 1 do sp:write_u8(addr + i, tonumber(hex:sub(2 * i + 1, 2 * i + 2), 16)) end
        dev.state["PC"].value = addr
        p("CPU %s fermata a 0x%x", tag, addr)
      end
    end
  end
  for a, v in (os.getenv("SG_POKE16") or ""):gmatch("([^=,%s]+)=([^=,%s]+)") do
    space:write_u16(tonumber(a), tonumber(v))
    p("poke16 0x%x = 0x%x", tonumber(a), tonumber(v))
  end
  mb_ready = MB_READY_ADDR ~= nil
  if PROTOCOL == "call" then
    assert(CALL, "SG_CALL mancante")
    local stub = { 0x4E, 0xB9, (CALL >> 24) & 0xFF, (CALL >> 16) & 0xFF, (CALL >> 8) & 0xFF, CALL & 0xFF, 0x60, 0xFE }
    for i, b in ipairs(stub) do space:write_u8(CALL_STUB + i - 1, b) end
    call_ready = true
    p("driver 0x%x chiamato a ogni frame dallo stub a 0x%x", CALL, CALL_STUB)
  end
end

-- one driver call per frame: from the stub's "bra *" (or the halt loop, the first time) back to the "jsr"
local function call_driver()
  local cpu = m.devices[":maincpu"]
  local pc = cpu.state["CURPC"].value
  if call_busy >= 0 and pc ~= CALL_STUB + 6 then         -- the previous call has not returned yet
    call_busy = call_busy + 1
    if call_busy % 60 == 0 then p("il driver non ha finito in %d frame (PC 0x%x)", call_busy, pc) end
    return
  end
  cpu.state["SR"].value = 0x2700
  cpu.state["SP"].value = CALL_STACK
  cpu.state["PC"].value = CALL_STUB
  call_busy = 0
end

---------------------------------------------------------------- analisi dei blocchi (interruzione anticipata)
local WIN = 0.05
local env = {}            -- inviluppo RMS (finestre da 50 ms) della traccia corrente
local function read_chunk(path)
  local f = io.open(path, "rb")
  if not f then return end
  local data = f:read("a"); f:close()
  local pcm = data:sub(45)
  local w = math.floor(48000 * WIN)
  local n = #pcm // 2
  local fmt = "<" .. string.rep("i2", w)
  for s = 0, n - w, w do
    local vals = { string.unpack(fmt, pcm, s * 2 + 1) }
    local acc = 0
    for i = 1, w do acc = acc + vals[i] * vals[i] end
    env[#env + 1] = math.sqrt(acc / w)
  end
end

local function corr(a0, b0, len)
  local sa, sb, saa, sbb, sab = 0, 0, 0, 0, 0
  for i = 0, len - 1 do
    local x, y = env[a0 + i], env[b0 + i]
    sa = sa + x; sb = sb + y; saa = saa + x * x; sbb = sbb + y * y; sab = sab + x * y
  end
  local va, vb = saa - sa * sa / len, sbb - sb * sb / len
  if va <= 1e-6 or vb <= 1e-6 then return 0 end
  return (sab - sa * sb / len) / math.sqrt(va * vb)
end

-- cerca un giro: l'ultima finestra di 20 s confrontata con tutte le posizioni precedenti
local MATCH_W, MIN_LOOP = math.floor(20 / WIN), math.floor(6 / WIN)
local function detect_loop()
  local n = #env
  if n < MATCH_W + MIN_LOOP + 1 then return nil end
  local b0 = n - MATCH_W + 1
  local best, bestlag = -1, nil
  local cands = {}
  for lag = MIN_LOOP, b0 - 1 do
    local c = corr(b0 - lag, b0, MATCH_W)
    cands[#cands + 1] = { c, lag }
    if c > best then best, bestlag = c, lag end
  end
  if best < 0.97 then return nil end
  local lag = bestlag
  for _, cl in ipairs(cands) do if cl[1] >= best - 0.01 and cl[2] < lag then lag = cl[2] end end
  return lag
end

local function silent_tail(seconds)
  local k = math.floor(seconds / WIN)
  if #env < k then return false end
  for i = #env - k + 1, #env do if env[i] > 40 then return false end end
  return true
end

---------------------------------------------------------------- macchina a stati
local frame, idx, phase, t0, stop_i = 0, 0, "boot", 0, 1
local chunk_no, chunk_t0, rec_frames, target_frames, loop_found

local function chunk_path(no) return string.format("%s/chunks/%s.part%03d.wav", OUT, tracks[idx].name, no) end

sg_st_sub = emu.add_machine_frame_notifier(function()
  frame = frame + 1
  for _, a in ipairs(KICK) do space:write_u8(a, 0) end
  if mb_ready then mailbox_space():write_u8(MB_READY_ADDR, MB_READY_VALUE) end
  if call_ready then call_driver() end
  if idle_pending then space:write_u8(CMD, IDLE); idle_pending = false; return end
  if phase == "boot" then
    local lt = lives[live_i]
    if lt then
      if not live_t0 and frame >= lt.from then
        m.sound:start_recording(OUT .. "/" .. lt.name); live_t0 = frame
      elseif live_t0 and frame - live_t0 >= lt.max_s * FPS then
        m.sound:stop_recording()
        p("traccia %d codice live -> %s: %.1f s registrati", live_i, lt.name, (frame - live_t0) / FPS)
        live_i, live_t0 = live_i + 1, nil
      end
      return
    end
    if game_sent_sound and QS_WAIT and not logged_wait then
      logged_wait = true; p("primo comando audio del gioco entro il frame %d", frame)
    end
    if frame >= BOOT and (game_sent_sound or frame >= QS_WAIT_MAX) then
      if not game_sent_sound then p("nessun comando audio del gioco entro %d frame: si procede comunque", QS_WAIT_MAX) end
      if wait_tap then wait_tap:remove(); wait_tap = nil end
      if learned_stop then
        local known = false
        for _, v in ipairs(STOP) do known = known or v == learned_stop end
        if not known then STOP[#STOP + 1] = learned_stop end
        p("primo comando del gioco 0x%02x: usato anche come stop", learned_stop)
      end
      patch(); phase = "next"
    end
    return
  end
  if phase == "next" then
    idx = idx + 1
    if idx > #tracks then p("fine al frame %d", frame); log:close(); m:exit(); return end
    if RESET then space:write_u8(RESET, 0xFF); space:write_u8(RESET, 0x00) end
    phase, t0, stop_i = "init", frame, 1
    return
  end
  if phase == "init" then
    if stop_i <= #STOP then send(STOP[stop_i]); stop_i = stop_i + 1 end
    if frame - t0 == 3 then for _, v in ipairs(INIT) do space:write_u8(CMD, v) end end
    if frame - t0 >= GAP then
      local tr = tracks[idx]
      env, chunk_no, loop_found = {}, 0, nil
      target_frames = math.floor(tr.max_s * FPS)
      if EARLY then m.sound:start_recording(chunk_path(0)) else m.sound:start_recording(OUT .. "/" .. tr.name) end
      send(tr.code, tr.name:match("^sfx_") ~= nil)
      phase, t0, chunk_t0 = "rec", frame, frame
    end
    return
  end
  if phase == "rec" then
    local tr = tracks[idx]
    rec_frames = frame - t0
    local done = rec_frames >= target_frames
    if EARLY and (frame - chunk_t0 >= math.floor(CHUNK_S * FPS) or done) then
      m.sound:stop_recording()
      read_chunk(chunk_path(chunk_no))
      local secs = #env * WIN
      if tr.name:match("^music_") then
        if silent_tail(3.0) then done = true end
        if not loop_found and secs >= 30 then
          local lag = detect_loop()
          if lag then
            loop_found = lag
            -- intro <= t - 20 s - giro  =>  servono al massimo t + giro - 15 s; margine 5 s
            local need_s = secs + lag * WIN - 10
            target_frames = math.min(target_frames, math.floor(need_s * FPS))
            p("  giro %.2f s riconosciuto a %.1f s, registro fino a %.1f s", lag * WIN, secs, need_s)
          end
        end
      else
        if silent_tail(1.0) then done = true end
      end
      if frame - t0 >= target_frames then done = true end
      if not done then
        chunk_no = chunk_no + 1
        m.sound:start_recording(chunk_path(chunk_no))
        chunk_t0 = frame
      end
    end
    if done then
      if not EARLY then m.sound:stop_recording() end
      p("traccia %d codice %d -> %s: %.1f s registrati", idx + #lives, tr.code, tr.name, (frame - t0) / FPS)
      phase = "next"
    end
  end
end)
