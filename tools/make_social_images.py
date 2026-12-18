r"""Pictures for the social profiles (Facebook page, Instagram), original art only: the logo, the sprite sheet
mock-up of the website and the pixel-art robot. No material from games.

    .venv\Scripts\python.exe tools\make_social_images.py [output folder, default dist\social]

- profile.png (1080x1080): profile picture; the logo stays inside the circle Facebook and Instagram cut out.
- post_launch.png (1080x1350): picture of the first post, portrait as Instagram likes it.
- post_0_3_0.png (1080x1350): picture of the 0.3.0 post (Sega Mega Drive), with a generic pixel-art cartridge.
- post_0_4_0.png (1080x1350): picture of the 0.4.0 post (Capcom CPS-1, sprite corrections), with the robot corrected.
- post_0_5_0.png (1080x1350): picture of the 0.5.0 post (maps of the levels), with the map of the demo cartridge.
- facebook_cover.png (1640x624, twice the 820x312 Facebook shows on a computer): text and pictures stay in the middle
  1110 px, the part phones show, and away from the bottom left corner covered by the profile picture.
"""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs" / "assets"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "social"
BG = "#0d0f1a"
ROBOT = ["....kkkk....", "...kooook...", "...kowwok...", "...kowtok...", "...kooook...", "....kkkk....",
         "..kkggggkk..", ".kgoggggogk.", ".kgoggggogk.", "..kkggggkk..", "...kggggk...", "...kk...kk..",
         "..kk....kk..", "..kkk...kkk."]
ROBOT_COLORS = {"k": "#f6f1ea", "o": "#ff5a1f", "w": BG, "g": "#8b847b", "t": "#3ad6c5"}

app = QGuiApplication(sys.argv[:1])


def canvas(width, height):
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(BG))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    return image, painter


def robot(painter, left, top, size):
    for y, row in enumerate(ROBOT):
        for x, c in enumerate(row):
            if c != ".":
                painter.fillRect(left + x * size, top + y * size, size, size, QColor(ROBOT_COLORS[c]))


def text(painter, rect, value, color, family, points, weight=QFont.Weight.Normal, flags=None):
    painter.setPen(QColor(color))
    painter.setFont(QFont(family, points, weight))
    painter.drawText(QRectF(*rect), flags if flags is not None else Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                     value)


OUT.mkdir(parents=True, exist_ok=True)

# profile picture: the logo without its frame (readable at the small sizes of comments), inside the circle
image, p = canvas(1080, 1080)
unit = 918 / 16
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)  # no seams between the pixels
# one unit to the left: the A and the cyan block together are centred
QSvgRenderer(str(ASSETS / "logo.svg")).render(p, QRectF(81 - unit, 81, 918, 918))
for rect in ((0, 0, 1080, 81 + 2 * unit), (0, 999 - 2 * unit, 1080, 81 + 2 * unit),
             (0, 0, 81 + unit, 1080), (999 - 3 * unit, 0, 81 + 3 * unit, 1080)):
    p.fillRect(QRectF(*rect), QColor(BG))
p.end()
image.save(str(OUT / "profile.png"))

def demo_sheet(painter: QPainter, x: float, y: float, width: float) -> None:
    """The real sprite sheet of the demo cartridge (tools/make_site_demo.py, CC0 art) in place of the old mock-up."""
    sheet = QImage(str(ASSETS.parent / "img" / "demo" / "hero-still.png"))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(QRectF(x, y, width, width * sheet.height() / sheet.width()), sheet)
    painter.restore()


# Facebook cover
image, p = canvas(1640, 624)
demo_sheet(p, 880, 120, 495)
text(p, (300, 140, 620, 140), "Arcadeology", "#ffffff", "Segoe UI", 66, QFont.Weight.Bold)
text(p, (304, 268, 560, 130), "Sprites, backgrounds, animations and music\nfrom arcade games running in MAME",
     "#c9cde0", "Segoe UI", 21)
text(p, (304, 390, 600, 40), "CPS-1 · CPS-2 · NEO GEO · MEGA DRIVE", "#3ad6c5", "Consolas", 17, QFont.Weight.Bold)
text(p, (304, 432, 600, 44), "arcadeology.dev", "#ffcc33", "Consolas", 22, QFont.Weight.Bold)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
robot(p, 1410, 302, 9)
p.end()
image.save(str(OUT / "facebook_cover.png"))

# first post (Instagram portrait 1080x1350, also fine on Facebook)
LEGS = [["...kk..kk...", "...kk..kk...", "..kkk..kkk.."], ["...kk...kk..", "..kk....kk..", "..kkk...kkk."],
        ["....kkkk....", "....kkkk....", "...kkkkkk..."], ["..kk...kk...", "..kk....kk..", ".kkk....kkk."]]
NOTE = ["......kkkk", "....kkkkkk", "....kk..kk", "....k....k", "....k....k", "....k....k", "..kkk..kkk",
        ".kkkk.kkkk", ".kkk..kkk."]


def pixels(painter, rows, left, top, size, colors):
    for y, row in enumerate(rows):
        for x, c in enumerate(row):
            if c != ".":
                painter.fillRect(left + x * size, top + y * size, size, size, QColor(colors[c]))


def card(painter, x, y, w, h):
    painter.setPen(QColor("#2a3150"))
    painter.setBrush(QColor("#141829"))
    painter.drawRoundedRect(QRectF(x, y, w, h), 22, 22)
    painter.setBrush(Qt.BrushStyle.NoBrush)


image, p = canvas(1080, 1350)
centre = Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
QSvgRenderer(str(ASSETS / "logo.svg")).render(p, QRectF(476, 70, 128, 128))
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (0, 215, 1080, 120), "Arcadeology", "#ffffff", "Segoe UI", 60, QFont.Weight.Bold, centre)
text(p, (90, 335, 900, 110), "Sprites, backgrounds, animations and music\nfrom arcade games running in MAME",
     "#c9cde0", "Segoe UI", 21, flags=centre)
demo_sheet(p, 91, 465, 898)
card(p, 91, 1065, 590, 140)
card(p, 701, 1065, 288, 140)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
for i, legs in enumerate(LEGS):
    pixels(p, ROBOT[:11] + legs, 116 + i * 92, 1086, 7, ROBOT_COLORS)
pixels(p, NOTE, 726, 1090, 10, {"k": "#3ad6c5"})
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (490, 1112, 190, 60), "Animations", "#ffffff", "Segoe UI", 20, QFont.Weight.Bold)
text(p, (846, 1112, 140, 60), "Music", "#ffffff", "Segoe UI", 20, QFont.Weight.Bold)
text(p, (0, 1228, 1080, 40), "CPS-2 · NEO GEO · MORE SYSTEMS TO COME", "#3ad6c5", "Consolas", 17, QFont.Weight.Bold,
     centre)
text(p, (0, 1272, 1080, 50), "arcadeology.dev", "#ffcc33", "Consolas", 24, QFont.Weight.Bold, centre)
p.end()
image.save(str(OUT / "post_launch.png"))
# 0.3.0 post: a generic cartridge drawn in pixels (no console maker's shape or logo), the robot plugging it in
def _cartridge_rows(inner_rows):
    """Rows of the cartridge: every inner row (18 pixels) between the two side edges."""
    return ["..kkkkkkkkkkkkkkkkkk.."] + [".k" + row + "k." for row in inner_rows] + ["..kkkkkkkkkkkkkkkkkk.."]


CARTRIDGE = _cartridge_rows(["g" * 18, "gwwwwwwwwwwwwwwwwg", "gwoooooooooooooowg", "gwoyyyyyyyyyyyyowg",
                             "gwoyttttttttttyowg", "gwoyttttttttttyowg", "gwoyyyyyyyyyyyyowg",
                             "gwoooooooooooooowg", "gwwwwwwwwwwwwwwwwg", "g" * 18, "ggggkkkkkkkkkkgggg",
                             "ggggkddddddddkgggg", "ggggkddddddddkgggg", "g" * 18]) + \
    ["..kkyykyykyykyykyykk..", "..kkkkkkkkkkkkkkkkkk.."]
CARTRIDGE_COLORS = {"k": "#f6f1ea", "g": "#4a5072", "w": "#1c2138", "o": "#ff5a1f", "y": "#ffcc33", "t": "#3ad6c5",
                    "d": "#2a3150"}
image, p = canvas(1080, 1350)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
QSvgRenderer(str(ASSETS / "logo.svg")).render(p, QRectF(476, 70, 128, 128))
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (0, 215, 1080, 110), "Arcadeology 0.3.0", "#ffffff", "Segoe UI", 56, QFont.Weight.Bold, centre)
text(p, (0, 330, 1080, 70), "Now with the Sega Mega Drive", "#ffcc33", "Segoe UI", 34, QFont.Weight.Bold, centre)
card(p, 91, 440, 898, 470)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
pixels(p, CARTRIDGE, 190, 495, 17, CARTRIDGE_COLORS)
robot(p, 700, 530, 22)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (91, 860, 898, 40), "CARTRIDGES RECOGNISED BY THEIR CHECKSUM", "#8b847b", "Consolas", 15,
     QFont.Weight.Bold, centre)
for i, (title, sub) in enumerate((("Sprites", "and backgrounds"), ("Animations", "with their timing"),
                                  ("Music", "and sound effects"))):
    x = 91 + i * 306
    card(p, x, 945, 286, 150)
    text(p, (x, 975, 286, 50), title, "#ffffff", "Segoe UI", 24, QFont.Weight.Bold, centre)
    text(p, (x, 1030, 286, 40), sub, "#c9cde0", "Segoe UI", 16, flags=centre)
text(p, (0, 1145, 1080, 40), "CPS-2 · NEO GEO · MEGA DRIVE", "#3ad6c5", "Consolas", 19, QFont.Weight.Bold, centre)
text(p, (0, 1190, 1080, 40), "Free for study and preservation · bring your own MAME and games", "#c9cde0",
     "Segoe UI", 16, flags=centre)
text(p, (0, 1250, 1080, 50), "arcadeology.dev", "#ffcc33", "Consolas", 24, QFont.Weight.Bold, centre)
p.end()
image.save(str(OUT / "post_0_3_0.png"))

# 0.4.0 post: two sprite corrections, before and after, on the robot and its twin
TWIN_COLORS = {**ROBOT_COLORS, "o": "#3ad6c5", "t": "#ff5a1f"}
WRONG, RIGHT = "#ff4d5e", "#35c46a"


def cell(painter, x, y, w, h, color):
    """A cell of a sheet with the frame the app draws around it."""
    painter.fillRect(x, y, w, h, QColor(color))
    painter.fillRect(x + 4, y + 4, w - 8, h - 8, QColor("#1c2138"))


def arrow(painter, x, y):
    pixels(painter, ["...k...", "...kk..", "kkkkkk.", "kkkkkkk", "kkkkkk.", "...kk..", "...k..."], x, y, 9, {"k": "#ffcc33"})


image, p = canvas(1080, 1350)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
QSvgRenderer(str(ASSETS / "logo.svg")).render(p, QRectF(476, 60, 128, 128))
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (0, 200, 1080, 110), "Arcadeology 0.4.0", "#ffffff", "Segoe UI", 56, QFont.Weight.Bold, centre)
text(p, (0, 310, 1080, 70), "Now with Capcom CPS-1", "#ffcc33", "Segoe UI", 34, QFont.Weight.Bold, centre)
for top, title in ((405, "Split characters stuck together"), (785, "Add a missing part")):
    card(p, 91, top, 898, 360)
    text(p, (91, top + 20, 898, 50), title, "#ffffff", "Segoe UI", 23, QFont.Weight.Bold, centre)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
SIZE = 14       # the robot is 12 x 14 pixels: 168 x 196
y = 405 + 100
cell(p, 161, y, 254, 228, WRONG)
pixels(p, ROBOT, 239, y + 16, SIZE, TWIN_COLORS)
pixels(p, ROBOT, 169, y + 16, SIZE, ROBOT_COLORS)
arrow(p, 445, y + 82)
for x, colors in ((538, ROBOT_COLORS), (734, TWIN_COLORS)):
    cell(p, x, y, 184, 228, RIGHT)
    pixels(p, ROBOT, x + 8, y + 16, SIZE, colors)
y = 785 + 100
cell(p, 284, y, 184, 228, WRONG)
pixels(p, ROBOT[:6], 292, y + 16, SIZE, ROBOT_COLORS)
arrow(p, 508, y + 82)
cell(p, 611, y, 184, 228, RIGHT)
pixels(p, ROBOT, 619, y + 16, SIZE, ROBOT_COLORS)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (0, 1172, 1080, 40), "CPS-1 · CPS-2 · NEO GEO · MEGA DRIVE", "#3ad6c5", "Consolas", 19, QFont.Weight.Bold, centre)
text(p, (0, 1214, 1080, 40), "Free for personal study · bring your own MAME and games", "#c9cde0",
     "Segoe UI", 16, flags=centre)
text(p, (0, 1264, 1080, 50), "arcadeology.dev", "#ffcc33", "Consolas", 24, QFont.Weight.Bold, centre)
p.end()
image.save(str(OUT / "post_0_4_0.png"))
# 0.5.0 post: the layers of the demo cartridge's map (tools/make_site_demo.py --maps, CC0 art) and their overview
def map_strip(painter, name, x, y, width, height, left, top=0, scale=2):
    """A stretch of a map, `scale` times larger, on the dark ground of the app's viewer."""
    painter.fillRect(x - 4, y - 4, width + 8, height + 8, QColor("#2a3150"))
    painter.fillRect(x, y, width, height, QColor("#1c2138"))
    picture = QImage(str(ASSETS.parent / "img" / "demo" / name))
    painter.drawImage(QRectF(x, y, width, height), picture, QRectF(left, top, width / scale, height / scale))


image, p = canvas(1080, 1350)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
QSvgRenderer(str(ASSETS / "logo.svg")).render(p, QRectF(476, 50, 128, 128))
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (0, 182, 1080, 110), "Arcadeology 0.5.0", "#ffffff", "Segoe UI", 56, QFont.Weight.Bold, centre)
text(p, (0, 290, 1080, 70), "Now with maps of the levels", "#ffcc33", "Segoe UI", 34, QFont.Weight.Bold, centre)
card(p, 91, 375, 898, 330)
card(p, 91, 725, 898, 430)
text(p, (91, 385, 898, 45), "Every background layer on its own", "#ffffff", "Segoe UI", 21, QFont.Weight.Bold, centre)
text(p, (91, 735, 898, 45), "or all the layers together", "#ffffff", "Segoe UI", 21, QFont.Weight.Bold, centre)
p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
for i, (name, left) in enumerate((("map-sky.png", 70), ("map-mountains.png", 60), ("map-ground.png", 165))):
    map_strip(p, name, 121 + i * 287, 445, 264, 240, left, 12 if i == 0 else 78)
map_strip(p, "tab-map.png", 167, 790, 746, 344, 0, 20)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
text(p, (0, 1172, 1080, 40), "CPS-1 · CPS-2 · NEO GEO · MEGA DRIVE", "#3ad6c5", "Consolas", 19, QFont.Weight.Bold, centre)
text(p, (0, 1214, 1080, 40), "Free for personal study · bring your own MAME and games", "#c9cde0",
     "Segoe UI", 16, flags=centre)
text(p, (0, 1264, 1080, 50), "arcadeology.dev", "#ffcc33", "Consolas", 24, QFont.Weight.Bold, centre)
p.end()
image.save(str(OUT / "post_0_5_0.png"))
for name in ("profile.png", "facebook_cover.png", "post_launch.png", "post_0_3_0.png", "post_0_4_0.png",
             "post_0_5_0.png"):
    print("written", OUT / name)
