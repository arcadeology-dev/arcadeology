# Metal Slug - Super Vehicle-001 (mslug)

- Checked with MAME 0.282.
- Level: byte 0x10E3B7 = mission - 1 (cheat "Select Starting Mission" of mslug.xml); 7 = ending.
- Game running / attract mode: BIOS_USER_MODE 0x10FDAF (Neo Geo family; also confirmed by `pysg find-game-flag`).
- Automatic tour (template run_and_gun): with `SG_TOUR_PROGRESS_ADDR` 0x106E98 (scroll position) it walks back when
  the scrolling stops; after 15,000 frames on the same level it writes the cheat "Finish this mission now"
  (0x106ED2 = 0), only while 0x106ECA = 0. It completes missions 1-6; it does not always beat the bosses of missions
  2 and 6 (recorded games are needed for those).
- Audio (automatic Neo Geo setup): stop 0x03; 0x00 only switches the music bank and does not stop the music. Effect
  scan: 110 codes play a sound, 73 different sounds (two sounds answer 14 and 24 codes, in steps of 5).
- Sources: cheats from mslug.xml of the MAME cheat collection 0.264 (Pugsy); everything else checked with the MAME
  debugger and the captures of this project.
- Trademarks: the game title and the names of its characters are trademarks of their owners. This folder holds only
  data (memory addresses and settings): no ROM, graphics, sound or other material from the game.
