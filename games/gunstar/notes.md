# Gunstar Heroes (Europe), Mega Drive cartridge

- Checked with MAME 0.282. Cartridge recognised by its checksum (`gunstar` of MAME's `megadriv` software list), run
  on the European Mega Drive (`megadriv`).
- The game switches the display off during the vertical blank: sessions need the plugin's `display_seen`
  (captures from Arcadeology 0.3.0 on).
- `sprite_owner`: the game builds its sprite list in RAM at 0xFFE000 (80 entries x 8 bytes, copied to the VDP in
  the vertical blank of the same frame) with the routines at 0x1F2C / 0x1FDE / 0x20A2; while it writes an entry,
  A5 points to the game object (0x60 bytes each: soldiers 0xFFCB00..., Blue 0xFFA400, explosions 0xFFD400...).
  `object_grouping: owner` groups the sprites of the same object that touch: two soldiers side by side stay apart,
  and the jointed enemies (sprites from different places of the VRAM) stay whole.
- Audio: the music is played by the 68000 itself, with a Sega SMPS-style driver at 0x65600 (update, called once per
  frame; 0x65604 = reset), RAM 0xFFF800-0xFFFB8F. Requests are queued in 0xFFF80A-0xFFF80D (game routine 0x31A8).
  Codes: 0x81-0x9B music (0x9B is silent), 0xA0-0xDF FM effects, 0xE0-0xF5 Z80 sample effects, 0xF9 stops
  everything. The sound test (`sound.json`, protocol `call`) stops the game and every frame lets the 68000 run only
  the driver. The tracks have no names: there is no track list for this game.
- Sources: everything checked with the MAME debugger, Lua probes and the captures of this project.
- Trademarks: the game title and the names of its characters are trademarks of their owners. This folder holds only
  data (memory addresses and settings): no ROM, graphics, sound or other material from the game.
