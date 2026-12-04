# Changelog

All notable changes to Arcadeology are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the version numbers follow
[Semantic Versioning](https://semver.org/).

The version number lives in `pysg/__init__.py`: the app shows it in the title bar and the release package is named
after it.

## [0.1.0] - unreleased

First public edition.

### Added

- Windows desktop app (PySide6): game list with search and status, game card, sessions table, Settings window,
  Sprites and Audio result tabs, progress with elapsed time and estimated end, Cancel for every long job.
- Dark theme (default, the colours of the website) and light theme (Settings → Appearance), status bar coloured by
  state (idle, task running, task failed) with the version number.
- Machine families **Capcom CPS-2** and **SNK Neo Geo (MVS)**: capture, sprite and background sheets, pixel-exact
  scene validation (100% on 1,532 CPS-2 screenshots, 99.96% on Neo Geo).
- Capture of the attract mode, of a recorded game (deterministic replay) and **automatic tour** of the whole game.
- Sprite sheets split by level, background layers, colour variants, red frame on elements of unknown colour.
- Audio extraction through the game's own sound program: loop detection, sound effect scan, de-duplication and
  listening groups; built-in player.
- Three-level profiles (families, community `games/`, user `local/`), `pysg check-game` and `pysg export-game`.
- Interface in English and Italian (gettext).
- Website [arcadeology.dev](https://arcadeology.dev).

[0.1.0]: https://github.com/arcadeology-dev/arcadeology/releases/tag/v0.1.0
