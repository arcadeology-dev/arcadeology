# Third-party notices

## Python packages (installed with `pip install -r requirements.txt`, not included in this package)

| Package | License | Use |
|---|---|---|
| PySide6 / Qt 6 | LGPL-3.0 (Qt for Python) | desktop interface, audio player; Qt Multimedia uses FFmpeg (LGPL) |
| NumPy | BSD-3-Clause | image and audio processing |
| Pillow | MIT-CMU (HPND) | PNG sheets |

The application only imports these libraries; if a future release bundles them (e.g. an executable), their license
texts must ship with it and the Qt libraries must stay replaceable by the user (LGPL).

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
