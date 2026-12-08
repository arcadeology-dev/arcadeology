"""Raccolta (codice, colore, versione palette) dai layer tilemap catturati e generazione degli sheet a griglia."""
from __future__ import annotations

import hashlib
from collections import Counter, defaultdict

import numpy as np

from .layout import HIGHLIGHT, Cell, Panel, Sheet, gray_pens, tile_image

LEGEND_TILEMAP_LINE2 = "Colours: most frequent in game. RED frame = never seen (unknown colour). Empty = blank."


def visible_indices_fg(rows=32, cols=32, tile=8, y0=16, h=224):
    """Indici (scan rows) dei tile fg visibili sullo schermo (fg non scrolla)."""
    r0, r1 = y0 // tile, (y0 + h + tile - 1) // tile
    return np.array([r * cols + c for r in range(r0, r1) for c in range(cols)])


def visible_indices_bg(sx, sy, rows=32, cols=32, tile=16, w=256, h=224, y0=16):
    """Indici (scan cols) dei tile bg visibili dato lo scroll."""
    cs = {((sx + x) & 511) // tile for x in range(0, w + tile, tile)} | {((sx + w - 1) & 511) // tile}
    rs = {((sy + y0 + y) & 511) // tile for y in range(0, h + tile, tile)} | {((sy + y0 + h - 1) & 511) // tile}
    return np.array([c * rows + r for c in cs for r in rs])


def pal_key(pal_row: np.ndarray, base: int, n: int) -> str:
    return hashlib.sha1(pal_row[base:base + n].tobytes()).hexdigest()[:12]


def collect(entries, min_frames: int = 10):
    """entries: iterabile di (code, color, palkey), uno per frame. Conta i frame per combinazione e scarta
    quelle viste per meno di min_frames frame (rumore del test RAM all'accensione)."""
    cnt = Counter()
    for code, color, pk in entries:
        cnt[(code, color, pk)] += 1
    return {k: v for k, v in cnt.items() if v >= min_frames}


def build_sheets(gfxset: np.ndarray, usage: dict, palettes: dict, pen_base: int, gran: int, cols: int,
                 transparent: int | None, name: str, scale: int = 2):
    """Sheet principale (variante piu' frequente per codice, non visti in grigio) e sheet delle varianti
    (una riga per codice: principale + altre combinazioni colore/palette, con didascalia)."""
    n, th, tw = gfxset.shape
    npens = int(gfxset.max()) + 1
    by_code = defaultdict(list)
    for (code, color, pk), f in usage.items():
        by_code[code].append((f, color, pk))
    for v in by_code.values():
        v.sort(reverse=True)
    # versioni di palette numerate per ordine di prima apparizione: P1, P2, ...
    used = {pk for (_, _, pk) in usage}
    pnum = {pk: i + 1 for i, pk in enumerate(k for k in palettes if k in used)}
    gray = gray_pens(npens)
    empty = np.array([((g != transparent).sum() if transparent is not None else (g != 0).sum()) == 0 for g in gfxset])

    def img(code, color, pk):
        pens = palettes[pk][pen_base + color * gran: pen_base + color * gran + gran]
        return tile_image(gfxset[code], pens, transparent)

    # combinazioni completamente nere = layer "spento" azzerando la palette (titolo, accensione, cambi scena):
    # l'elemento e' in memoria ma invisibile. Si scartano se esiste almeno una versione visibile.
    def all_black(code, color, pk):
        im = img(code, color, pk)
        opaque = (im >> 24) != 0
        return opaque.any() and not (im[opaque] & 0xFFFFFF).any()

    for c in list(by_code):
        vis = [e for e in by_code[c] if not all_black(c, e[1], e[2])]
        if vis:
            by_code[c] = vis

    cells = []
    for code in range(n):
        if empty[code]:
            cells.append(Cell(None))
        elif code in by_code:
            _, color, pk = by_code[code][0]
            cells.append(Cell(img(code, color, pk)))
        else:
            cells.append(Cell(tile_image(gfxset[code], gray, transparent), border=HIGHLIGHT))
    rows = (n + cols - 1) // cols
    main = Sheet([Panel(cells, cols, tw, th, title=f"{name}: {n} elements, ROM order",
                        row_labels=[f"{r * cols:03X}" for r in range(rows)])],
                 legend=[f"{name}: each cell = one element (code = row + column, hexadecimal).",
                         LEGEND_TILEMAP_LINE2],
                 scale=scale)

    # varianti: solo elementi non vuoti, e solo combinazioni che producono un'immagine diversa (versioni di
    # palette che differiscono in colori non usati da quell'elemento sono doppioni visivi e vengono scartate)
    for c in list(by_code):
        if empty[c]:
            continue
        seen, uniq = set(), []
        for f, color, pk in by_code[c]:
            h = img(c, color, pk).tobytes()
            if h not in seen:
                seen.add(h)
                uniq.append((f, color, pk))
        by_code[c] = uniq
    var_codes = [c for c in sorted(by_code) if len(by_code[c]) > 1 and not empty[c]]
    var_sheet = None
    if var_codes:
        vcols = min(16, max(len(by_code[c]) for c in var_codes))
        vcells, vlabels = [], []
        for c in var_codes:
            items = by_code[c]
            for start in range(0, len(items), vcols):
                chunk = items[start:start + vcols]
                vlabels.append(f"{c:03X}" if start == 0 else f"{c:03X}+")
                for k, (_, color, pk) in enumerate(chunk):
                    tag = "*" if start + k == 0 else ""
                    vcells.append(Cell(img(c, color, pk), caption=f"{tag}c{color:X} P{pnum[pk]}"))
                vcells.extend(Cell(None) for _ in range(vcols - len(chunk)))
        var_sheet = Sheet([Panel(vcells, vcols, tw, th, title=f"{name}: observed colour variants",
                                 col_labels=["main"] + [f"var{i}" for i in range(1, vcols)], row_labels=vlabels,
                                 hide_empty=True)],
                          legend=[f"{name}: one row per element (code on the left); first cell (*) = version shown in the main sheet.",
                                  "Caption cN = layer colour N (tile attribute), PN = palette version N (changes between levels/screens)."],
                          scale=scale)
    seen_nonempty = sum(1 for c in by_code if not empty[c])     # i blocchi vuoti visti in gioco non contano
    stats = {"elementi": n, "non_vuoti": int((~empty).sum()), "visti": seen_nonempty,
             "visti_vuoti": len(by_code) - seen_nonempty,
             "con_varianti": len(var_codes), "combinazioni_extra": sum(len(by_code[c]) - 1 for c in var_codes),
             "copertura_pct": round(100 * seen_nonempty / max(int((~empty).sum()), 1), 1)}
    return main, var_sheet, stats, pnum
