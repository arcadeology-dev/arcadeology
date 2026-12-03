"""Generate the site's pixel-art SVGs (logo + hero sheet mock-up). Original generic icons only."""
import sys
from pathlib import Path

OUT = Path(sys.argv[1])

GLYPHS = {
    "coin": ("..####..|.#oooo#.|#oo##oo#|#o#oo#o#|#o#oo#o#|#oo##oo#|.#oooo#.|..####..", {"#": "#b37a00", "o": "#ffcc33"}),
    "heart": ("........|.##..##.|#oo##oo#|#oooooo#|#oooooo#|.#oooo#.|..#oo#..|...##...", {"#": "#7a1020", "o": "#ff4d5e"}),
    "star": ("...##...|...oo...|#oooooo#|.#oooo#.|..oooo..|.oo..oo.|.o....o.|........", {"#": "#ffe680", "o": "#ffcc33"}),
    "gem": ("..####..|.#oowo#.|#oowooo#|#oooooo#|.#oooo#.|..#oo#..|...##...|........", {"#": "#106e66", "o": "#3ad6c5", "w": "#e6fffb"}),
    "key": ("........|.###....|#o.o#...|#o.o#####|.###..#.#|......#.#|........|........", {"#": "#b37a00", "o": "#ffcc33"}),
    "potion": ("...##...|...oo...|..#oo#..|.#pppp#.|#pwpppp#|#pppppp#|.#pppp#.|..####..", {"#": "#3b2a6e", "o": "#9aa1bd", "p": "#9a6bff", "w": "#ffffff"}),
    "bolt": ("....##..|...##...|..##....|.######.|....##..|...##...|..##....|.##.....", {"#": "#ffcc33"}),
    "shield": ("########|#oooooo#|#oowwoo#|#owwwwo#|#oowwoo#|.#oooo#.|..#oo#..|...##...", {"#": "#2a3150", "o": "#5a78ff", "w": "#e6e8f2"}),
    "bomb": ("......w.|.....#..|..####..|.#oooo#.|#owoooo#|#oooooo#|.#oooo#.|..####..", {"#": "#000000", "o": "#3a3f55", "w": "#ffcc33"}),
    "arrow": ("...#....|..##....|.#o#####|#ooooooo|.#o#####|..##....|...#....|........", {"#": "#106e66", "o": "#3ad6c5"}),
    "sword": (".......w|......w#|.....w#.|....w#..|.#.w#...|..##....|.#o#....|#.......", {"#": "#9aa1bd", "w": "#e6e8f2", "o": "#b37a00"}),
    "flower": ("..#.#...|.#o#o#..|..#y#...|.#o#o#..|..#.#...|...g....|..gg.g..|...gg...", {"#": "#ff7a9a", "o": "#ff4d5e", "y": "#ffcc33", "g": "#3ad66a"}),
    "skull": ("..####..|.######.|##.##.##|##.##.##|.######.|..#..#..|..####..|........", {"#": "#e6e8f2"}),
    "note": ("...####.|...#..#.|...#..#.|...#..#.|.###.###|####.###|.##..##.|........", {"#": "#3ad6c5"}),
    "cherry": ("....g...|...g.g..|..g...g.|.##...##|#oo#.#oo|#ow#.#ow|.##...##|........", {"#": "#7a1020", "o": "#ff4d5e", "w": "#ffd0d6", "g": "#3ad66a"}),
    "block": ("########|#oooooo#|#o####o#|#o#oo#o#|#o#oo#o#|#o####o#|#oooooo#|########", {"#": "#b35a00", "o": "#ff9a33"}),
}

GRID = "#50506e"
BG = "#141829"
HEAD = "#1a1f35"


def glyph_rects(name, ox, oy, px, grey=False):
    pattern, colours = GLYPHS[name]
    out = []
    for y, row in enumerate(pattern.split("|")):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            colour = colours[ch]
            if grey:
                r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
                v = int(.3 * r + .59 * g + .11 * b)
                colour = f"#{v:02x}{v:02x}{v:02x}"
            out.append(f'<rect x="{ox + x * px}" y="{oy + y * px}" width="{px}" height="{px}" fill="{colour}"/>')
    return out


def hero():
    cols, rows, cell, px = 8, 4, 40, 4
    left, top = 44, 70
    w = left + cols * (cell + 1) + 12
    h = top + rows * (cell + 1) + 14
    layout = [
        ["coin", "coin", None, "heart", "star", "gem", None, "key"],
        ["potion", "bolt", "shield", "bomb", None, "arrow", "sword", None],
        ["flower", None, "skull", "note", "cherry", "block", "?gem", "gem"],
        [None, "heart", "star", None, "coin", "?potion", "bolt", "arrow"],
    ]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w * 1.4:.0f}" height="{h * 1.4:.0f}" '
        'shape-rendering="crispEdges" role="img" aria-label="Sprite sheet mock-up: a grid of cells with hexadecimal '
        'headers, one cell framed in red for an unknown colour">',
        '<defs><pattern id="chk" width="8" height="8" patternUnits="userSpaceOnUse">'
        '<rect width="8" height="8" fill="#20253d"/><rect width="4" height="4" fill="#262c47"/>'
        '<rect x="4" y="4" width="4" height="4" fill="#262c47"/></pattern></defs>',
        f'<rect width="{w}" height="{h}" rx="6" fill="{BG}" stroke="#2a3150"/>',
        f'<text x="12" y="22" font-family="Consolas,monospace" font-size="12" font-weight="700" fill="#e6e8f2">sheet_sprites.png</text>',
        f'<text x="12" y="38" font-family="Consolas,monospace" font-size="9" fill="#9aa1bd">observed colours · '
        f'<tspan fill="#ff4d5e">red frame</tspan> = colour unknown</text>',
    ]
    for c in range(cols):
        x = left + c * (cell + 1)
        parts.append(f'<rect x="{x}" y="{top - 18}" width="{cell}" height="16" fill="{HEAD}"/>')
        parts.append(f'<text x="{x + cell / 2}" y="{top - 6}" text-anchor="middle" font-family="Consolas,monospace" '
                     f'font-size="10" fill="#9aa1bd">{c:X}</text>')
    for r in range(rows):
        y = top + r * (cell + 1)
        parts.append(f'<rect x="8" y="{y}" width="{left - 10}" height="{cell}" fill="{HEAD}"/>')
        parts.append(f'<text x="{8 + (left - 10) / 2}" y="{y + cell / 2 + 4}" text-anchor="middle" '
                     f'font-family="Consolas,monospace" font-size="10" fill="#9aa1bd">{r * 8:03X}</text>')
    parts.append(f'<rect x="{left - 1}" y="{top - 1}" width="{cols * (cell + 1) + 1}" height="{rows * (cell + 1) + 1}" fill="{GRID}"/>')
    framed = []
    for r, row in enumerate(layout):
        for c, name in enumerate(row):
            x, y = left + c * (cell + 1), top + r * (cell + 1)
            parts.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" fill="url(#chk)"/>')
            if not name:
                continue
            grey = name.startswith("?")
            name = name.lstrip("?")
            off = (cell - 8 * px) // 2
            parts += glyph_rects(name, x + off, y + off, px, grey)
            if grey:
                framed.append((x, y))
    for x, y in framed:
        parts.append(f'<rect x="{x + 1}" y="{y + 1}" width="{cell - 2}" height="{cell - 2}" fill="none" stroke="#ff4d5e" stroke-width="2"/>')
    parts.append("</svg>")
    (OUT / "sheet.svg").write_text("\n".join(parts), encoding="utf-8")


def logo():
    rects = ["6,3,4,1", "5,4,2,1", "9,4,2,1", "4,5,2,8", "10,5,2,8", "6,8,4,1"]
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="64" height="64" shape-rendering="crispEdges">',
             '<rect width="16" height="16" rx="2" fill="#0d0f1a"/>',
             '<rect x="1" y="1" width="14" height="14" fill="none" stroke="#2a3150" stroke-width="1"/>']
    for r in rects:
        x, y, w, h = r.split(",")
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#ffcc33"/>')
    parts.append('<rect x="12" y="11" width="2" height="2" fill="#3ad6c5"/>')
    parts.append("</svg>")
    (OUT / "logo.svg").write_text("\n".join(parts), encoding="utf-8")


hero()
logo()
print("ok")
