# Gods (Europe), Mega Drive cartridge

- Checked with MAME 0.282. Cartridge `gods` of MAME's `megadriv` software list (CRC 6c415016), run on the European
  Mega Drive (`megadriv`).
- Cheats from `megadriv/gods.xml` of the MAME cheat collection 0.264 (Pugsy): infinite lives, energy, invincibility.
  There is no starting-level cheat: the game's passwords choose the world.
- Audio: the Z80 driver reads its commands in its own RAM: music code at 0x1F81 (0-15, 10 = silence), effects as
  (parameter, code) pairs from 0x1F82/0x1F83; it waits until the 68000 writes 0 to 0x1FAD every frame. The sound
  test (`sound.json`, protocol `mailbox`) stops the 68000, releases the Z80 bus and writes that handshake itself.
  The title theme needs the 68000 running: it is a live track (`live:505`, the game's own attract mode). The
  effects list keeps one code per distinct sound.
- Sources: cheats as above; everything else checked with the MAME debugger, Lua probes and the captures of this
  project.
- Trademarks: the game title is a trademark of its owners. This folder holds only data (memory addresses and
  settings): no ROM, graphics, sound or other material from the game.
