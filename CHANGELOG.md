# Changelog

All notable changes to Arcadeology are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the version numbers follow
[Semantic Versioning](https://semver.org/).

The version number lives in `pysg/__init__.py`: the app shows it in the title bar and the release package is named
after it.

## [Unreleased]

## [0.6.0] - 2026-12-18

Fonts of the games.

### Added

- **Fonts of the text layer** for CPS-1, CPS-2 and Neo Geo games (button "Extract the fonts"; `pysg fonts`): the
  alphabets drawn by the layer of the texts are found in the graphics ROM, with no data of the game. The letters are
  recognised by their shape, in tables of 8x8, 8x16 and 16x16 characters, in ASCII order or in an order of their own;
  digits and lowercase letters are added when they are there, drop shadows, dark outlines and the boxes behind the
  letters are taken away. Every font is saved as a picture of its characters with transparency and a bitmap font
  description (`.fnt`, AngelCode BMFont text format, read by many game engines), plus a preview and a sheet of the
  whole text layer, where the characters never seen on screen have a red frame. The fonts of the Neo Geo BIOS come
  after the game's own. The fonts are shown in the Sprites tab, folder `fonts`.


## [0.5.0] - 2026-12-17

Maps of the levels, and upright pictures for the games with a turned monitor.

### Added

- **Upright sprites and animations** for CPS-1 and CPS-2 games with a turned monitor: sprite sheets, animations,
  the windows that correct a sprite or pick an object, and the live preview of a capture show the game as on the
  cabinet. The corrections already made stay valid. The sheets of the background tiles keep the order of the ROM, where
  the pictures go on from one cell to the next: the maps show the backgrounds upright.
- **Maps of the levels** for CPS-1, CPS-2, Neo Geo and Mega Drive games (button "Rebuild the maps", tab Maps;
  `pysg maps`): one transparent picture per zone and scroll layer, plus an overview of all the layers. Scores, titles and other short fixed screens
  are left out; what comes before the Start press (title, intro, demo) goes to its own folder `attract`. The Start
  press is recorded by the new captures.
  The Neo Geo has no scroll planes: the rows of sprites that make the backgrounds are found by the way they go round
  while the level scrolls, with no data of the game; scenery drawn with sprites of its own is added where it stands,
  and a background whose colours change while it is in view (a sunset) keeps one set of colours. The demo is told
  from the game by the BIOS.
  On the Mega Drive the tiles are known by their pixels, the window plane (scores) is left out and the overview shows
  the backdrop colour (often the sky) where no plane draws.
  In the overview a thing in a slower background is drawn as whole as possible, stretches that repeat are shortened
  and empty borders removed; the pictures of the single layers keep the exact geometry. Games with a turned monitor
  have upright maps, as on the cabinet.
  The Maps tab zooms up to 400%, also with Ctrl and the mouse wheel; in the Maps, Sprites and Animations tabs a click
  on a branch of the list opens it.
  The layers of an overview can be switched on and off in the Maps tab. Places seen in several levels (briefings,
  results) go to a folder `interludes`, the demo that follows the end of a game goes to `attract`.
- **Sprite corrections in the animations** of CPS-2, Neo Geo and Mega Drive games too: divided characters stay
  apart, missing parts are attached, removed pieces disappear. A discarded sprite is left out of the animations only
  when it is on its own, not when it is a piece of a character. Extract the animations again to see a new correction.
- **Reflections in the water are left out** of the sprites and animations of Neo Geo games: a character that stands in
  the water is no longer joined to its upside-down copy. The rule holds for every Neo Geo game that draws
  reflections as squashed copies; symmetric objects stay whole.
- **Windows notifications**: when a job longer than 30 seconds ends or fails, or the laptop goes on battery while it
  runs, and the app is not in the foreground. A click opens the app. They can be turned off in Settings.
- **Progress on the taskbar button** while a job runs; yellow when the laptop's power settings slow it down, red
  if it failed while the app was in the background. A job that went well no longer makes the button ask for
  attention: the notification tells about it.

### Fixed

- CPS-1 games drawn tile by tile: characters divided by a correction were joined again in the
  animations.
- `pysg check-game` reported a missing `profile.json` for a game whose local folder holds only additions, such as the
  sprite corrections.

## [0.4.0] - 2026-12-17

Capcom CPS-1 support, and wrong sprites can be corrected in the app.

### Added

- **Capcom CPS-1 family**: the settings of each game's board (layer control, priority masks, graphics ROM mapper)
  come from MAME 0.282. Sprite sheets, the three background layers, the star fields,
  animations and **Identify animation**, and automatic audio extraction for the boards with the usual sound latch
  and for those with QSound. The rebuilt scene matches MAME at 100% on the attract modes of the four
  games tried. The flipped screen (Flip Screen DIP switch) is not reproduced: the app
  warns about it. A game profile is included.
- **Sprite corrections**, for all the families: in the **Sprites** tab click a wrong sprite to divide characters
  merged into one, add its missing parts by picking them on a moment of the capture, remove an extra piece, or
  discard it. Ctrl + click and Shift + click choose several sprites to discard or restore. Corrections are kept per
  game, applied (also mirrored) every time the sheets are generated, and can be reviewed and removed from
  **Corrections**. **Apply the corrections** makes only the sprite sheets again, usually in seconds. On CPS-1 they
  are used by the animations too. Sheets made with earlier versions must be generated once more before they can be
  corrected; background sheets cannot be corrected.

### Changed

- **CPS-2 sprites are whole characters** in the games that draw them in several blocks, with their shields and weapons. The app chooses the grouping by itself for each game; a
  profile can set it (`object_grouping`: `auto`, `blocks`, `contact`).
- CPS-1 and CPS-2 sprites are in graphics ROM order, so the poses of a character stay together.
- Mega Drive sheets keep one value of a number that runs on the screen (score counters, bonus totals) instead of a
  sprite for each value.
- Sessions table: the highlighted rows are the ticked ones, and opening a game ticks the sessions its sheets came
  from. The app warns when only animation stretches are selected for the sheets.
- ROM check: a set whose only differences are programmable logic (PAL) dumps counts as verified, with a note, since
  MAME runs it.
- Background sheets are generated faster.

## [0.3.0] - 2026-12-15

Sega Mega Drive support, from the sprites to the music.

### Added

- **Sega Mega Drive cartridges**: a new family. Cartridges are recognised by their checksum through MAME's
  `megadriv` software list (`hash\megadriv.xml` of the MAME folder), whatever their file name: a `.zip`, `.md`,
  `.bin` or `.gen` file in the ROM folder or in its `megadriv` subfolder. Each one runs on the console of its region
  (Europe `megadriv`, USA `genesis`, Japan `megadrij`).
- **Mega Drive graphics**: capture of the video chip (VRAM, colours, scroll, registers), rebuilt scene checked pixel
  by pixel against MAME (100% on the games tried), sprite sheets of the game objects and background sheets of the
  two planes and the window. A game profile can choose how sprites are grouped into objects: by video memory block
  (default), by contact, or by the game object that drew them (`sprite_owner`: the game's own sprite list in RAM).
- **Mega Drive animations**: cycles, actions and one-shot animations, and **Identify animation** by clicking an
  object, as for the arcade families.
- **Mega Drive audio**, for the games with a profile: the sound test drives sound drivers run by the Z80 (protocol
  `mailbox`) or by the 68000 itself (protocol `call`), and can record **live tracks**, the game's own sound while it
  runs freely (music it plays only with the whole game running). Two game profiles are
  included, with their audio configuration.
- **System** menu next to the game search: shows only the games of one system, with how many there are.
- **Battery warning**: on a laptop running on battery Windows slows the processor down and jobs can take up to ten
  times longer. The app says so before a long job (with "Do not show again") and in the status bar while it runs;
  the audio extraction shows MAME's speed.

### Changed

- Animations play with the refresh rate of the session's screen (Neo Geo 59.19 Hz, CPS-2 59.64 Hz, a European Mega
  Drive 49.70 Hz) instead of 60 frames a second.
- Audio player: a click on the time bar jumps there; dragging seeks when the button is released.
- Shared game profiles keep `sound.json` and `tracks.txt` when the family cannot rebuild them by itself.

### Fixed

- Audio tracks whose silence rests at a constant level other than zero (the Mega Drive sound chip in MAME) were
  never trimmed and their effects never recognised as silent or identical.

## [0.2.2] - 2026-12-12

Neo Geo homebrew cartridges and steadier animation cycles.

### Added

- **Neo Geo cartridges from software lists**: homebrew games (for example those built with ngdevkit) placed with
  their `neogeo.xml` list in the ROM folder or in one of its subfolders are listed as **Cartridge** and captured with
  the Neo Geo family parameters (MAME runs the `neogeo` system with the cartridge in `cart1`). Demo, game, sheets and
  animations work as for any family game; audio extraction is not available for cartridges yet.
- **Log** button in the status bar to show or hide the log panel.

### Changed

- The title bar follows the colours of the theme (Windows 11).

### Fixed

- A walk cycle was dropped when a one-shot animation (the character walking off the screen) contained its poses:
  a repeating cycle is now kept.
- The first or last pose of a cycle cut by the start or end of the capture no longer gets a too short duration
  (for example "1f"): each pose takes its usual duration over the repetitions.

## [0.2.1] - 2026-12-10

Animations from demos and a tidier game card.

### Added

- **Extract animations** works on **Demo** sessions too: the demo is played again up to the stretch chosen and
  checked against the capture before the analysis. New demo captures start from an empty NVRAM (high scores,
  counters), so they play again identically; for an older demo that no longer matches, the app says to capture it
  again.

### Changed

- Games that use the parameters of their hardware family (a draft without a profile of its own) are marked
  **Family profile** instead of *Experimental*, with the usual "Generate sprite sheets" button: the family
  parameters are validated (CPS-2 scene 100% on 1,532 screenshots); what is missing is the game's own data
  (sheets by level, cheats, automatic tour).
- Compact game card: the set name beside the title, the draft buttons on the title row, the state as chips
  (family, status, ROMs verified or incomplete, automatic tour, audio tracks), one note only when there is something
  to do, and the technical details (MAME driver, candidate profiles, inventory, hardware report) folded under
  **Details**.

## [0.2.0] - 2026-12-09

Character animations.

### Added

- **Extract animations** (Neo Geo and CPS-2): choose a stretch of a recorded game or of an automatic tour on a
  timeline with two handles over the game's screenshots, with timecodes at the real refresh rate; the stretch is
  played again and saved frame by frame (a tour is checked against its saved video or object RAM). The dialog shows
  the expected wait (capture and analysis) and the longest stretch the free memory allows; one minute is proposed.
  Cancelling deletes the partial stretch and its animations.
- **Animations** tab and activity bar view: cycles, actions, part cycles and one-shot animations found in the
  stretch, each marked *Reliable* or *To check* with the reasons for doubt, played with the game's own timing
  (pause, pose by pose, speed, zoom). "Only reliable" hides the doubtful ones. Animations that only repeat the poses
  of a richer one, also mirrored, are dropped.
- **Identify animation…**: click an object on a screenshot of the stretch, keep the steps you want and name the
  animation (APNG, strip and JSON). **Export GIF…**, **Rename…** and **Delete** (to the Recycle Bin).
- Sessions table: Animations column; the session animations are being taken from shows "In progress · NN%".
- Automatic tour for two players, so the second character is captured too.
- Disk space check before and during captures: a capture stops cleanly when less than 2 GB would be left.
- Neo Geo games whose MAME driver does not expose the palette: it is read from the bus.

### Changed

- Sessions are stored compressed after each capture and read back as they are (format v2, `pysg pack-session` for
  older sessions): a complete automatic tour takes tens of megabytes instead of gigabytes.
- CPS-2 reports are short summaries: switching to a game with big reports takes a fraction of a second.
- Sheets are split into pages by area as well as by height; variant rows have no empty cells.

### Fixed

- Sparse captures with phase 0 saved the wrong first frame.

## [0.1.0] - 2026-12-06

First public edition.

### Added

- Windows desktop app (PySide6): game list with search and status, game card, sessions table, Settings window,
  Sprites and Audio result tabs, progress with elapsed time and estimated end, Cancel for every long job.
- Dark theme (default, the colours of the website) and light theme (Settings → Appearance), status bar coloured by
  state (idle, task running, task failed) with the version number. The light theme follows the pictures of the app
  on the website (white, warm greys, orange accent).
- Layout in the style of VS Code: activity bar on the left (Games, Sessions, Sprites, Audio, Log, Settings), game
  list in a side panel that can be resized and hidden (Ctrl+B), game card with title and chips (machine family,
  status, automatic tour); panel and view are remembered between runs.
- Log in a bottom panel, as the Output panel of VS Code: resizable, shown or hidden with the activity bar or Ctrl+J,
  opened by itself when a task fails; Sessions, Sprites and Audio stay as tabs in the central area, and the
  Sprites (or Audio) tab opens by itself when the sheets (or the audio tracks) are ready.
- Machine families **Capcom CPS-2** and **SNK Neo Geo (MVS)**: capture, sprite and background sheets, pixel-exact
  scene validation (100% on 1,532 CPS-2 screenshots, 99.96% on Neo Geo).
- Capture of the attract mode, of a recorded game (deterministic replay) and **automatic tour** of the whole game.
- Capture preview: while MAME runs hidden, the game card shows its latest screenshot with the frame and the level
  (or "attract mode"). PowerShell and MAME run without console windows.
- Sprite sheets split by level, background layers, colour variants, red frame on elements of unknown colour.
- Audio extraction through the game's own sound program: loop detection, sound effect scan, de-duplication and
  listening groups; built-in player.
- **Portable Windows edition** (`Arcadeology-<version>-win64-portable.zip`, no Python needed): `Arcadeology.exe`, the engine
  `arcadeology-cli.exe`, the program in `app\` and the user's data in `data\` (own profiles, sessions, output,
  `settings.ini`), created at the first start and never part of a package: a new version can be unpacked over the
  old one. Built by `tools/build_release.py --exe` (PyInstaller).
- License and terms notice at the first start (license, no warranty, ROMs, extracted material, trademarks,
  privacy) with the choice of the update check; it can be read again from Settings → About Arcadeology and is shown
  once more when its text changes. Texts in `pysg/texts/notice.<language>.md`.
- Check for new versions, at most once a day and only when allowed: one anonymous request to the GitHub API; a newer
  version appears as a link in the status bar. Nothing is downloaded or installed by itself.
- Three ready-made game profiles included: automatic tour, sheets by level, cheats.
- Three-level profiles (families, community `games/`, user `local/`), `pysg check-game` and `pysg export-game`.
- Interface in English and Italian (gettext).
- Website [arcadeology.dev](https://arcadeology.dev).

[0.6.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.6.0
[0.5.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.5.0
[0.4.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.4.0
[0.3.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.3.0
[0.2.2]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.2.2
[0.2.1]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.2.1
[0.2.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.2.0
[0.1.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.1.0
