-- Game data lookup shared by the probe and tour scripts (same rule as pysg/game_data.py):
-- local/<set>/<name> (the user's own profiles) wins over games/<set>/<name> (community profiles).
-- Usage: dofile(root .. "/mame_probe/sg_paths.lua"); local path = sg_game_file(root, emu.romname(), "cheats.lua")
function sg_game_file(root, setname, name)
  for _, layer in ipairs({ "local", "games" }) do
    local path = root .. "/" .. layer .. "/" .. setname .. "/" .. name
    local handle = io.open(path, "r")
    if handle then
      handle:close()
      return path
    end
  end
  return nil
end

-- Load the set's deterministic cheats: cheats.lua (hand-written, local only) or cheats.txt (data, applied by
-- sg_cheats.lua). Returns the file used, or nil when the set has none.
function sg_load_cheats(root, setname)
  local script = sg_game_file(root, setname, "cheats.lua")
  if script then
    dofile(script)
    return script
  end
  local data = sg_game_file(root, setname, "cheats.txt")
  if data then
    SG_CHEATS_PATH = data
    dofile(root .. "/mame_probe/sg_cheats.lua")
    return data
  end
  return nil
end
