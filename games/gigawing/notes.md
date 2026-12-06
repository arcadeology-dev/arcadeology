# Giga Wing (gigawing)

- Checked with MAME 0.282.
- Level: byte 0xFF7341 = stage - 1 (cheat "Select Starting Stage Level" of gigawing.xml); 7 = demonstration stage,
  shown in the "tutorial" folder (`level_names` 8).
- Invincibility: word 0xFFAE3A = 0x0003 and bit 0x40 of 0xFFADEB.
- Automatic tour (template shmup): completes the 7 stages with the four characters. Scene validation 99.94%: the
  rest are scroll changes in the middle of the screen (CPS-2 raster interrupt), not decoder errors.
- Audio: automatic CPS-2 (QSound) setup from the user's BridgeM1 list.
- Sources: cheats from gigawing.xml of the MAME cheat collection 0.264 (Pugsy).
- Trademarks: the game title and the names of its characters are trademarks of their owners. This folder holds only
  data (memory addresses and settings): no ROM, graphics, sound or other material from the game.
