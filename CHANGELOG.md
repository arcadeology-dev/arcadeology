# Changelog

All notable changes to Arcadeology are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the version numbers follow
[Semantic Versioning](https://semver.org/).

The version number lives in `pysg/__init__.py`: the app shows it in the title bar and the release package is named
after it.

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
- Automatic tour for two players (Metal Slug), so the second character is captured too.
- Disk space check before and during captures: a capture stops cleanly when less than 2 GB would be left.
- Metal Slug 2 as a Neo Geo draft: the palette is read from the bus when the driver does not expose it.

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
- Profiles of **Metal Slug**, **19XX** and **Giga Wing** included: automatic tour, sheets by level, cheats.
- Three-level profiles (families, community `games/`, user `local/`), `pysg check-game` and `pysg export-game`.
- Interface in English and Italian (gettext).
- Website [arcadeology.dev](https://arcadeology.dev).

[0.2.1]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.2.1
[0.2.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.2.0
[0.1.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.1.0
