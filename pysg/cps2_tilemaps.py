"""CPS-2 scroll layer sheets built from sparse GFX RAM samples.

The CPS-2 graphics ROM is shared by sprites and the three scroll layers, so the code range a layer can address
is mostly other graphics. The main sheet therefore shows only the 256-code blocks that contain at least one
tile observed on screen; inside those blocks, tiles never observed are grey with a RED frame.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np

from .boards import capcom_cps2 as cps2_board
from .layout import HIGHLIGHT, Cell, Panel, Sheet, gray_pens, tile_image

BLOCK_CODES = 256
LAYER_NAMES = {1: "scroll1", 2: "scroll2", 3: "scroll3"}
LAYER_COLUMNS = {1: 32, 2: 16, 3: 8}  # scroll1: 16 codes per row, left and right 8x8 halves side by side
VARIANT_COLUMNS = 16


def prefer_stable_palettes(options, stable: set[int] | None, palette_of):
    """Drop options whose palette was active only briefly (fades, colour-cycling steps), unless that would
    leave nothing: an element seen only during a fade keeps its observed colour instead of becoming unknown."""
    options = list(options)
    if stable is None:
        return options
    kept = [option for option in options if palette_of(option) in stable]
    return kept or options


@dataclass
class TilemapUsage:
    """Observation counts per layer: (element, colour group, global palette id) -> samples."""

    counts: dict[int, Counter]
    samples: int
    # per layer: element -> lowest level in which it was seen (only for sessions with a level read)
    levels: dict[int, dict[int, int]] | None = None


def element_index(layer: int, code: int, gfx_set: int, board=cps2_board) -> int:
    """Sheet element for a tile: code relative to the layer's ROM offset (scroll1: two halves per code)."""
    relative = code - board.TILEMAP_CODE_OFFSET[layer]
    return relative * 2 + gfx_set if layer == 1 else relative


def element_pixels(graphics: cps2_board.Cps2TileGraphics, layer: int, element: int, board=cps2_board) -> np.ndarray:
    sets = board.tilemap_decoded_sets(graphics, layer)
    if layer == 1:
        code, gfx_set = divmod(element, 2)
    else:
        code, gfx_set = element, 0
    return sets[gfx_set][code + board.TILEMAP_CODE_OFFSET[layer]]


def element_count(graphics: cps2_board.Cps2TileGraphics, layer: int, board=cps2_board) -> int:
    sets = board.tilemap_decoded_sets(graphics, layer)
    codes = len(sets[0]) - board.TILEMAP_CODE_OFFSET[layer]
    codes = min(codes, 0x4000 if layer == 3 else 0x10000)
    return codes * len(sets)


def session_has_tilemap_samples(session) -> bool:
    shares = {share["tag"] for share in session.manifest.get("sampled_frame_shares", [])}
    return {":gfxram", ":cps_a_regs"} <= shares and session.has_share(":cps_b_regs")


def visible_tiles(view) -> list[tuple[int, int, int]]:
    """Distinct (code, gfx set, colour group) of the pixels of a layer, sorted. One number per pixel, and only where it
    differs from the pixel on its left: sorting rows of three values for every pixel took half of the whole run."""
    keys = (view.code.astype(np.int64) << 8) | (view.gfx_set.astype(np.int64) << 5) | (view.attr & 0x1f)
    changes = np.ones(keys.shape, dtype=bool)
    changes[:, 1:] = keys[:, 1:] != keys[:, :-1]
    return [(key >> 8, (key >> 5) & 7, key & 0x1f) for key in np.unique(keys[changes]).tolist()]


def collect_tilemap_usage(
    sessions, palette_maps, graphics: cps2_board.Cps2TileGraphics, level_maps=None, board=cps2_board, layers=None
) -> TilemapUsage:
    """Count, per sample, every non-empty tile visible in each enabled scroll layer (only `layers`, if given).

    `level_maps`: per session, the level number of every frame (or None); tiles keep the lowest level seen."""
    layers = tuple(layers or board.TILEMAP_LAYERS)
    counts = {layer: Counter() for layer in board.TILEMAP_LAYERS}
    levels = {layer: {} for layer in board.TILEMAP_LAYERS}
    level_maps = level_maps or [None] * len(sessions)
    samples = 0
    nonempty = {
        layer: [np.any(decoded != board.TRANSPARENT, axis=(1, 2)) for decoded in board.tilemap_decoded_sets(graphics, layer)]
        for layer in layers
    }
    for session, palette_map, frame_levels in zip(sessions, palette_maps, level_maps):
        if not session_has_tilemap_samples(session):
            continue
        width = int(session.manifest["screen"]["width"])
        height = int(session.manifest["screen"]["height"])
        gfx_frames, gfx_samples = session.sampled_share_frames(":gfxram")
        regs_frames, regs_samples = session.sampled_share_frames(":cps_a_regs")
        if not np.array_equal(gfx_frames, regs_frames):
            raise ValueError(f"{session.path}: sampled :gfxram and :cps_a_regs frames differ")
        cps_b = session.share_frames(":cps_b_regs")
        frame_index = {int(frame["frame"]): index for index, frame in enumerate(session.frames)}
        for sample, frame_number in enumerate(gfx_frames):
            index = frame_index.get(int(frame_number))
            if index is None or index >= len(cps_b):
                continue
            shown = min(index + board.TILEMAP_LAG_FRAMES, session.nframes - 1)
            palette_id = palette_map.get(int(session.frames[shown].get("pal", -1)), -1)
            level = int(frame_levels[index]) if frame_levels is not None and index < len(frame_levels) else None
            if palette_id < 0:
                continue
            regs = regs_samples[sample]
            layer_control = int(np.asarray(cps_b[index], np.uint8).view(">u2")[board.LAYER_CONTROL_OFFSET // 2])
            video_control = int(np.asarray(regs, np.uint8).view(">u2")[0x22 // 2])
            samples += 1
            for layer, enabled in board.enabled_tilemap_layers(layer_control, video_control).items():
                if not enabled or layer not in layers:
                    continue
                view = board.tilemap_view(gfx_samples[sample], regs, layer, width, height)
                for code, gfx_set, group in visible_tiles(view):
                    flags = nonempty[layer][gfx_set]
                    if code >= len(flags) or not flags[code]:
                        continue
                    element = element_index(layer, code, gfx_set, board)
                    counts[layer][(element, group, palette_id)] += 1
                    if level is not None and level < levels[layer].get(element, level + 1):
                        levels[layer][element] = level
    return TilemapUsage(counts=counts, samples=samples, levels=levels)


def build_layer_sheets(
    graphics: cps2_board.Cps2TileGraphics,
    layer: int,
    usage: Counter,
    palettes: np.ndarray,
    game_label: str,
    scale: int,
    stable_palettes: set[int] | None = None,
    selected: set[int] | None = None,
    board=cps2_board,
):
    """Return (main sheet, variants sheet or None, stats) for one scroll layer, or (None, None, stats).

    With `stable_palettes`, observations under briefly active palettes are ignored for elements that were
    also seen under a stable one (see prefer_stable_palettes). With `selected` (e.g. the tiles of one level),
    only the ROM blocks containing those elements and their variants are shown; other observed tiles in the
    same blocks keep their colour."""
    name = LAYER_NAMES[layer]
    size = board.TILEMAP_TILE_SIZE[layer]
    cols = LAYER_COLUMNS[layer]
    elements_per_block = BLOCK_CODES * (2 if layer == 1 else 1)
    color_base = board.TILEMAP_COLOR_BASE[layer]
    gray = gray_pens(16)

    def image(element: int, group: int, palette_id: int) -> np.ndarray:
        base = (color_base + group) * board.COLOR_GRANULARITY
        pens = palettes[palette_id][base:base + board.COLOR_GRANULARITY]
        return tile_image(element_pixels(graphics, layer, element, board), pens, board.TRANSPARENT)

    def all_black(picture: np.ndarray) -> bool:
        opaque = (picture >> 24) != 0
        return bool(opaque.any() and not (picture[opaque] & 0xFFFFFF).any())

    by_element = defaultdict(list)
    for (element, group, palette_id), samples in usage.items():
        by_element[element].append((samples, group, palette_id))
    variants = {}
    only_transient = 0
    for element, options in by_element.items():
        if stable_palettes is not None and not any(option[2] in stable_palettes for option in options):
            only_transient += 1
        options = prefer_stable_palettes(options, stable_palettes, palette_of=lambda option: option[2])
        options.sort(key=lambda item: (-item[0], item[1], item[2]))
        seen, unique = {}, []
        for samples, group, palette_id in options:
            picture = image(element, group, palette_id)
            digest = picture.tobytes()
            if digest in seen:
                continue
            seen[digest] = True
            unique.append((picture, group, palette_id))
        visible = [item for item in unique if not all_black(item[0])]
        variants[element] = visible or unique

    shown_elements = set(variants) if selected is None else set(variants) & selected
    stats = {
        "elements_addressable": element_count(graphics, layer, board),
        "elements_observed": len(shown_elements),
        "elements_with_variants": sum(len(variants[element]) > 1 for element in shown_elements),
        "elements_seen_only_with_transient_palettes": only_transient,
        "blocks_shown": 0,
        "elements_shown_nonempty": 0,
        "elements_unseen_in_blocks": 0,
    }
    if not shown_elements:
        return None, None, stats

    blocks = sorted({element // elements_per_block for element in shown_elements})
    cells, labels = [], []
    for block in blocks:
        start = block * elements_per_block
        for row_start in range(start, start + elements_per_block, cols):
            code = row_start // 2 if layer == 1 else row_start
            labels.append(f"{code:04X}")
            for element in range(row_start, row_start + cols):
                pixels = element_pixels(graphics, layer, element, board)
                if not np.any(pixels != board.TRANSPARENT):
                    cells.append(Cell(None))
                    continue
                stats["elements_shown_nonempty"] += 1
                if element in variants:
                    cells.append(Cell(variants[element][0][0]))
                else:
                    stats["elements_unseen_in_blocks"] += 1
                    cells.append(Cell(tile_image(pixels, gray, board.TRANSPARENT), border=HIGHLIGHT))
    stats["blocks_shown"] = len(blocks)
    code_note = (
        "code = row + column digit, each code = left and right 8x8 half side by side"
        if layer == 1
        else "code = row + column, hex"
    )
    main = Sheet(
        [
            Panel(
                cells,
                cols,
                size,
                size,
                title=(
                    f"{game_label} {name} ({size}x{size}): {len(blocks)} ROM blocks of {BLOCK_CODES} codes "
                    "with observed tiles"
                ),
                row_labels=labels,
                # scroll1: one hex digit per code over its left half; the right half's column stays unlabelled
                col_labels=[f"{column // 2:X}" if column % 2 == 0 else "" for column in range(cols)] if layer == 1 else None,
            )
        ],
        legend=[
            f"{name}: each cell = one tile, {code_note}, relative to the layer's ROM base. "
            "Only blocks with observed tiles are shown.",
            "Colours: most frequent in game. RED frame = never observed (unknown colour). Empty = blank.",
        ],
        scale=scale,
    )

    rows = [
        (element, items) for element, items in sorted(variants.items())
        if len(items) > 1 and element in shown_elements
    ]
    variant_sheet = None
    if rows:
        vcols = min(VARIANT_COLUMNS, max(len(items) for _, items in rows))
        vcells, vlabels = [], []
        for element, items in rows:
            label = f"{element // 2:04X}{'LR'[element % 2]}" if layer == 1 else f"{element:04X}"
            for start in range(0, len(items), vcols):
                chunk = items[start:start + vcols]
                vlabels.append(label if start == 0 else label + "+")
                for offset, (picture, group, palette_id) in enumerate(chunk):
                    tag = "*" if start + offset == 0 else ""
                    vcells.append(Cell(picture, caption=f"{tag}c{group:X} P{palette_id}"))
                vcells.extend(Cell(None) for _ in range(vcols - len(chunk)))
        variant_sheet = Sheet(
            [
                Panel(
                    vcells,
                    vcols,
                    size,
                    size,
                    title=f"{game_label} {name}: observed colour variants",
                    row_labels=vlabels,
                    col_labels=["main"] + [f"var{i}" for i in range(1, vcols)],
                    hide_empty=True,
                )
            ],
            legend=[
                f"{name}: one row per tile (code on the left); first cell (*) = version shown in the main sheet.",
                "Caption cN = layer colour N (tile attribute), PN = observed palette version N (same numbering "
                "as the sprite sheets).",
            ],
            scale=scale,
        )
    return main, variant_sheet, stats
