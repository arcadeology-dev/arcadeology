# Third-party notices

## Python and Python packages

From the sources they are installed by the user (`pip install -r requirements.txt`). The portable Windows edition
(`Arcadeology-<version>-win64-portable`) bundles them in `app\`; their license texts are in its `licenses\` folder.

| Component | License | Use |
|---|---|---|
| Python 3.12 | PSF License 2.0 | runtime of the portable edition |
| PySide6, Shiboken6 / Qt 6 | LGPL-3.0 (Qt for Python) | desktop interface, audio player; Qt Multimedia uses FFmpeg (LGPL) |
| NumPy (with OpenBLAS and the other libraries listed in its license file) | BSD-3-Clause | image and audio processing |
| Pillow (with the image libraries listed in its license file) | MIT-CMU (HPND) | PNG sheets |
| PyInstaller bootloader | GPL-2.0-or-later with the bootloader exception | starts the portable edition |
| OpenSSL, libffi, bzip2, xz, the Microsoft Visual C++ runtime | their own licenses (shipped with Python) | parts of the Python runtime |

**Qt (LGPL-3.0).** Arcadeology uses Qt through PySide6 without modifying it. In the portable edition the Qt and
PySide6 libraries are separate files (`app\PySide6\*.dll`, `*.pyd`): you may replace them with other compatible
builds, including builds you made yourself. The Qt source code is available from https://download.qt.io and the
PySide6 source code from https://code.qt.io/cgit/pyside/pyside-setup.git (version 6.12.0).

## Cheat data of the included game profiles

The memory addresses and values in `games/<set>/cheats.txt` and `profile.json` (levels, lives, invincibility,
choices) come from the MAME cheat collection by Pugsy (version 0.264, `<set>.xml`), rewritten as plain data and
checked with MAME. Each game's `notes.md` names its sources. The cheat files themselves are not included.

## Trademarks

Game titles, character names, company names and logos mentioned in this project (in the game profiles, the
documentation and the interface) are trademarks of their respective owners, used only to identify the games. This
project is not affiliated with or endorsed by them. It includes no ROMs and no graphics, sound or other material
from the games: the user provides MAME and the games, and is responsible for the use of what is extracted from them.

## MAME

Some hardware decoders in this project reimplement, in Python, the behaviour of MAME drivers (graphics formats,
sprite list rules, palette resistor networks, the Neo Geo horizontal zoom table). They were written against the
MAME 0.282 source and validated against its output. The MAME files involved are all distributed under the
BSD-3-Clause license:

| Our module | MAME source (0.282) | Copyright holders |
|---|---|---|
| `pysg/boards/snk_neogeo.py` | `src/mame/neogeo/neogeo.cpp`, `neogeo_spr.cpp`, `neogeo_v.cpp` | Bryan McPhail, Ernesto Corvi, Andrew Prime, Zsolt Vasvari |
| `pysg/boards/capcom_cps2.py`, `pysg/cps2_tilemaps.py` | `src/mame/capcom/cps1_v.cpp`, `cps2.cpp` | Paul Leaman, Andreas Naive, Nicola Salmoria |
| `pysg/boards/bublbobl.py` | `src/mame/taito/bublbobl_v.cpp` | Chris Moore, Nicola Salmoria |
| `pysg/boards/gng.py` | `src/mame/capcom/gng.cpp` | Pierpaolo Prazzoli |
| `pysg/boards/konami88.py` | `src/mame/konami/88games.cpp`, `k051960.cpp`, `k052109.cpp` | Nicola Salmoria; Fabio Priuli, Acho A. Tang, R. Belmont |
| `pysg/gfx.py` | `src/emu/drawgfx.cpp` (gfx_layout semantics) | Nicola Salmoria, Aaron Giles |
| `pysg/boards/snk_neogeo.py` (palette) | `src/emu/video/resnet.cpp` (compute_resistor_weights) | Couriersud |

MAME as a whole is distributed under the GNU General Public License version 2; individual source files may use
less restrictive licenses, as stated in their headers. The files above state `license:BSD-3-Clause`. MAME itself is
not included in this project: the user installs it separately.

```
Copyright (c) the copyright holders listed above (MAMEdev and contributors)

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the
following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following
   disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the
   following disclaimer in the documentation and/or other materials provided with the distribution.
3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote
   products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY,
WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```
