<p align="center">
  <img src="docs/assets/logo.svg" alt="Arcadeology logo" width="96" height="96">
</p>

<h1 align="center">Arcadeology</h1>

<p align="center">
  <b>Extract (rip) sprites, level maps, fonts, animations and music from arcade games running in MAME — Capcom CPS-1 and CPS-2, SNK Neo Geo and Sega Mega Drive.</b><br>
  A tool for studying and preserving arcade game graphics and audio.
</p>

<p align="center">
  <a href="https://github.com/arcadeology-dev/arcadeology/releases/latest"><img src="https://img.shields.io/github/v/release/arcadeology-dev/arcadeology?label=download&color=1d1b19" alt="Latest release"></a>
  <a href="https://arcadeology.dev"><img src="https://img.shields.io/badge/website-arcadeology.dev-ffcc33" alt="Website: arcadeology.dev"></a>
  <a href="https://www.facebook.com/arcadeology/"><img src="https://img.shields.io/badge/Facebook-arcadeology-1877f2?logo=facebook&logoColor=white" alt="Facebook: arcadeology"></a>
  <a href="https://www.instagram.com/arcadeology.dev/"><img src="https://img.shields.io/badge/Instagram-arcadeology.dev-e1306c?logo=instagram&logoColor=white" alt="Instagram: arcadeology.dev"></a>
  <img src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078d4" alt="Platform: Windows 10 | 11">
  <img src="https://img.shields.io/badge/MAME-0.282-3ad6c5" alt="MAME 0.282">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-PolyForm%20Noncommercial-ff4d5e" alt="License: PolyForm Noncommercial 1.0.0"></a>
</p>

<p align="center">🇮🇹 <i>Versione italiana: <a href="LEGGIMI.md">LEGGIMI.md</a></i></p>

Arcadeology is a Windows desktop tool that turns what MAME shows into material you can study: **sprite sheets**,
**maps of the levels**, **character animations** and **audio tracks** of arcade games. It does not read the ROMs by itself: MAME runs the game, a capture
plugin records the video memory frame by frame, and the app rebuilds every sprite exactly as the hardware draws it
(checked pixel by pixel against MAME's own screenshots).

<p align="center">
  <img src="docs/img/app-main.png" alt="The Arcadeology main window: game list, game card and sessions table" width="820">
</p>

## ✨ What it can do

- 🕹️ **Machine families**: Capcom CPS-1, Capcom CPS-2 and SNK Neo Geo (MVS). Any game of these families can be captured and
  processed with the family settings; a small game profile (level address, cheats) adds sheets split by level and
  the automatic tour.
- 📼 **Sega Mega Drive cartridges**: cartridges are recognised by their checksum through MAME's
  `megadriv` software list (a `.zip`, `.md`, `.bin` or `.gen` file in the ROM folder or in `roms\megadriv`, any
  file name) and captured on the right console for their region. Sprite and background sheets, animations and, for
  the games with a profile, audio (profiles of Gods and Gunstar Heroes included).
- 🧪 **Homebrew cartridges**: Neo Geo homebrew games listed in a `neogeo.xml` software list (for
  example those built with ngdevkit) are captured like any family game.
- 🎬 **Capture**: the attract mode (demo), a game you play and record, or an **automatic tour** that completes the
  game by itself with infinite lives.
- 🧩 **Sprite sheets**: every observed sprite pattern with its colours and variants, one folder per level; background
  layers; a pixel-exact validation of the rebuilt scene.
- 🗺️ **Maps of the levels** (new in 0.5.0): the backgrounds seen while the levels scroll are put together into one
  picture per zone and scroll layer, plus an overview whose layers can be switched on and off. Scores and titles are
  left out, the intro and the demo are kept apart.
- 🔤 **Fonts** (new in 0.6.0): the alphabets of the text layer of CPS-1, CPS-2 and Neo Geo games, found by the
  shape of their letters, saved as a picture with transparency and a bitmap font (`.fnt`, BMFont) for game engines,
  with a preview.
- 🔄 **Upright pictures** (new in 0.5.0): games with a turned monitor have sprites, animations and maps as on
  the cabinet.
- ✂️ **Sprite corrections**: click a wrong sprite to divide merged characters, add missing parts, remove an extra
  piece or discard it; the corrections are remembered and applied to the sheets and to the animations.
- 🏃 **Animations**: pick a stretch of a recorded game or of a tour; walk cycles, actions and
  one-shot animations are found by themselves with the game's own timing and marked *reliable* or *to check*.
  Click an object to identify its animation; export it as a GIF.
- 🎵 **Audio**: a sound test drives the game's own sound program and records every track; loops are found and cut to
  intro + two loops, sound effects are scanned, de-duplicated and grouped for listening. On the Mega Drive the sound
  test also drives music drivers run by the main processor (Gunstar Heroes) and records the game's own music while
  it runs (tracks it plays only with the whole game running).
- 💾 **Compact sessions**: captures are stored compressed (a complete automatic tour takes tens of megabytes).
- 🔔 **Windows notifications** (new in 0.5.0) when a long job ends, and its progress on the taskbar button.
- 🌍 **Interface in English and Italian** (Settings → Language); more languages can be added (see `locale/README.md`).

## 📋 Requirements

- Windows 10 or 11 (64-bit).
- On a laptop, keep the charger plugged in: on battery Windows slows the processor down and captures, sound
  tests and sheet generation can take up to ten times longer. The app warns you when it happens.
- Only to run from the sources: [Python 3.12](https://www.python.org/) (64-bit).
- [MAME](https://www.mamedev.org/) (tested with 0.282), installed separately.
- The ROM sets of the games, **which you must own legally** (see below). The tool does not include or download any
  ROM.
- Optional: BridgeM1 (the M1 arcade music player front-end) for the track names used by the automatic audio setup.

## 📦 Installation

**Portable executable (recommended):** download `Arcadeology-<version>-win64-portable.zip` from the
[latest release](https://github.com/arcadeology-dev/arcadeology/releases/latest), unzip it anywhere and run `Arcadeology.exe`. Settings, sessions and output stay in the
`data` folder next to it.

**From the sources:**

    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

Start it with `Arcadeology.cmd` (double click). In both cases, in **Settings** set the MAME folder, the ROM folder, the output folder
and, if you have it, the BridgeM1 folder.

## 🚀 First steps

1. Pick a game in the list (🟢 supported profile, 🟡 draft, ⚪ not configured yet); the **System** menu next to the
   search shows only the games of one system.
2. For a game without a profile: **Create draft profile**, then **Analyse hardware**. If the family is recognised,
   capture and extraction become available.
3. **Capture → Demo** for a first test, or **Automatic tour** / **Game** for full coverage.
4. Tick the sessions and press **Generate sprite sheets**; **Rebuild the maps** for the levels, **Extract the fonts**
   for the alphabets, **Extract audio** for the sound.
5. Results are in the **Sprites** (fonts included), **Maps** and **Audio** tabs and in the output folder.
6. For animations: select a recorded game or an automatic tour and press **Extract animations…**; the results are
   in the **Animations** tab.

## 🗂️ Game profiles and contributions

The families are in `families/`. Profiles of single games go in `games/<set>/` (shared, data only) and your own
ones in `local/<set>/` (never distributed). How to write and check a profile: `games/README.en.md`.

## ⚖️ Legal notice

- Use this tool **only for personal study and preservation**, with games and ROMs you own legally. You are
  responsible for how you use it and for what you do with the extracted material.
- Sprites, backgrounds and music belong to their rights holders (Capcom, SNK, Sega and the others). **Do not distribute the
  extracted material.** The project does not include any of it.
- This project is not affiliated with or endorsed by Capcom, SNK, Sega, the MAME team or any other rights holder. Game and
  company names are used only to describe compatibility.
- MAME is a separate program with its own license; it is not part of this package.

## 📜 License

Arcadeology is **source available** under the [PolyForm Noncommercial License 1.0.0](LICENSE):

- 🆓 **free** for personal use, study, research, hobby projects, preservation and non-profit organisations;
- 💼 **commercial use** (companies, paid products or services, remasters and re-releases) needs a separate license
  from the author: see [COMMERCIAL.md](COMMERCIAL.md).

If Arcadeology helped your project, a mention is always appreciated (a request, not an obligation).

## 🤝 Contributing

Game profiles, translations and code are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Contributions need the
[Contributor License Agreement](CLA.md) (you keep ownership of your work).

## 🙏 Credits and third-party notices

- Parts of the graphics decoders reimplement the behaviour of MAME drivers (BSD-3-Clause): see
  `THIRD_PARTY_NOTICES.md`.
- Cheat addresses come from the MAME cheat collection (Pugsy); sources are cited in each game's `notes.md`.
- Game titles and character names are trademarks of their respective owners, used only to identify the games;
  Arcadeology is not affiliated with them and includes no ROMs and no material from the games.
