r"""Writes docs/assets/social-preview.png (1280x640), the picture GitHub shows when the repository is linked
(Settings -> General -> Social preview). Original or free art only: the logo, the real sprite sheet of the demo cartridge (CC0 art, see
tools/make_site_demo.py) and the pixel-art robot of tools/make_site_vignettes.py; no material from commercial games.

    .venv\Scripts\python.exe tools\make_social_preview.py
"""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs" / "assets"
app = QGuiApplication(sys.argv)

ROBOT = ["....kkkk....", "...kooook...", "...kowwok...", "...kowtok...", "...kooook...", "....kkkk....",
         "..kkggggkk..", ".kgoggggogk.", ".kgoggggogk.", "..kkggggkk..", "...kggggk...", "...kk...kk..",
         "..kk....kk..", "..kkk...kkk."]
COLORS = {"k": "#f6f1ea", "o": "#ff5a1f", "w": "#0d0f1a", "g": "#8b847b", "t": "#3ad6c5"}

image = QImage(1280, 640, QImage.Format.Format_ARGB32)
image.fill(QColor("#0d0f1a"))
p = QPainter(image)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
# the real sprite sheet of the demo cartridge (tools/make_site_demo.py), CC0 art
sheet = QImage(str(ASSETS.parent / "img" / "demo" / "hero-still.png"))
p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
p.drawImage(QRectF(690, 100, 538, 538 * sheet.height() / sheet.width()), sheet)
QSvgRenderer(str(ASSETS / "logo.svg")).render(p, QRectF(80, 110, 112, 112))
p.setPen(QColor("#ffffff"))
p.setFont(QFont("Segoe UI", 64, QFont.Weight.Bold))
p.drawText(QRectF(80, 230, 640, 120), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Arcadeology")
p.setPen(QColor("#c9cde0"))
p.setFont(QFont("Segoe UI", 24))
p.drawText(QRectF(82, 350, 600, 140), Qt.TextFlag.TextWordWrap,
           "Sprites, backgrounds, animations and music from arcade games running in MAME")
p.setPen(QColor("#ffcc33"))
p.setFont(QFont("Consolas", 20, QFont.Weight.Bold))
p.drawText(QRectF(82, 500, 600, 40), Qt.AlignmentFlag.AlignLeft, "CPS-2 · NEO GEO · arcadeology.dev")
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
size = 9
for y, row in enumerate(ROBOT):
    for x, c in enumerate(row):
        if c != ".":
            p.fillRect(1120 + x * size, 470 + y * size, size, size, QColor(COLORS[c]))
p.end()
out = ASSETS / "social-preview.png"
image.save(str(out))
print("written", out)
