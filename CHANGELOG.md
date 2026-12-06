# Changelog

All notable changes to Arcadeology are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the version numbers follow
[Semantic Versioning](https://semver.org/).

The version number lives in `pysg/__init__.py`: the app shows it in the title bar and the release package is named
after it.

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

[0.1.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.1.0
