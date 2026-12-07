"""CLI: python -m pysg {validate,sheet,m4,tilemaps,cps2} ...

  validate <sessione>                              ricostruzione sprite vs screenshot
  validate-cps2-layers <sessione>                  CPS-2: ricostruisce layer e priorità vs screenshot
  sheet <sessioni...> [--observed J] [--out D]     sheet sprite dalle sole osservazioni (generico)
  m4 <sessioni...> [--observed J] [--out D]        gng: sprite da osservazioni + script ROM, 4 alternative per gli ignoti
  tilemaps <sessioni...> [--out D]                 gng: sheet di tiles (sfondi) e chars (testi)
  cps2 <sessione> [--out D]                        CPS-2: tavole sperimentali (default in sprites/work/<sessione>)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from . import game_data, gfx, paths, render
from .i18n import tr
from .boards.capcom_cps2 import Cps2LayerImage, Cps2Sprite
from .boards import gng as board
from .session import Session, SparseShareFrames, share_has_frame

ROOT = paths.DATA_DIR      # sessions/ and output/ (the project folder from the sources)

# Regola dell'utente: ogni elemento di colore ignoto (grigio) ha la cornice ROSSA in tutti gli sheet.
LEGEND_BUBLBOBL_LINE2 = ("Cell code = row + column label (hex). Colours = most frequent per char; grey = never seen; "
                         "RED frame = group with unseen chars.")


def legend_sprites_line2(n_unknown: int, n_manual: int = 0) -> str:
    text = (f"Verified colours (in game or from ROM); RED frame = unknown colour ({n_unknown}), "
            f"see sheet_sprites_alternatives.png.")
    if n_manual:
        text += f" ORANGE frame = colour assigned by hand ({n_manual})."
    return text


def load_palette_hints(path: Path | None) -> dict[int, dict]:
    """Manual palette assignments: {code: {"color": n, "note": "..."}} from a JSON file
    {"hints": [{"codes": ["0x042", ...], "color": 0, "note": "why"}]}. Missing file -> no hints."""
    if not path or not Path(path).exists():
        return {}
    hints = {}
    for h in json.loads(Path(path).read_text(encoding="utf-8"))["hints"]:
        for c in h["codes"]:
            hints[int(c, 16)] = {"color": int(h["color"]), "note": h.get("note", "")}
    return hints


def load_common(path: str):
    s = Session.load(path)
    tiles = gfx.decode(s.region(board.SPRITE_REGION), board.SPRITE_LAYOUT)[: board.NCODES]
    rams = s.share_frames(board.SPRITERAM_SHARE)
    out = s.path / "out"
    out.mkdir(exist_ok=True)
    return s, tiles, rams, out


def compose(spr, tiles, pens, w, h) -> np.ndarray:
    buf = np.zeros((h, w), np.uint32)
    for e in spr:
        if e["code"] >= len(tiles):
            continue
        base = board.PEN_BASE + e["color"] * board.COLOR_GRAN
        render.blit(buf, tiles[e["code"]], e["x"], e["y"], pens[base:base + board.COLOR_GRAN],
                    board.TRANSPARENT, e["flipx"], e["flipy"])
    return buf


def observe_one(s, tiles, rams) -> Counter:
    """(code, color) -> numero di frame in cui e' visibile."""
    w, h = s.manifest["screen"]["width"], s.manifest["screen"]["height"]
    lat = board.SPRITERAM_LATENCY
    nonempty = (tiles != board.TRANSPARENT).any(axis=(1, 2))
    usage = Counter()
    for i in range(lat, s.nframes):
        spr = board.parse_spriteram(rams[i - lat])
        spr = spr[board.visible(spr, w, h) & (spr["code"] < board.NCODES)]
        for code, color in {(int(c), int(k)) for c, k in zip(spr["code"], spr["color"])}:
            if nonempty[code]:
                usage[(code, color)] += 1
    return usage


def by_code_from(usage: Counter) -> dict:
    by_code = {}
    for (code, color), n in usage.items():
        by_code.setdefault(code, []).append((n, color))
    for v in by_code.values():
        v.sort(reverse=True)
    return by_code


def load_many(paths: list[str], observed_json: list[str] | None = None):
    """Unisce piu' sessioni dello stesso gioco (piu' eventuali osservazioni salvate in JSON, formato report.json).
    Ritorna tiles, osservazioni unite, palette di riferimento, info."""
    tiles = ref_pal = None
    region_hash = None
    usage = Counter()
    info = []
    for j in observed_json or []:
        rep = json.loads(Path(j).read_text(encoding="utf-8"))
        for k, v in rep["codici"].items():
            for e in v:
                usage[(int(k, 16), e["color"])] += e["frames"]
        info.append({"sessione": f"osservazioni salvate: {Path(j).name}", "frame": 0, "codici": len(rep["codici"])})
    for p in paths:
        s, t, rams, _ = load_common(p)
        h = hashlib.sha1(s.region(board.SPRITE_REGION).tobytes()).hexdigest()
        if region_hash is None:
            tiles, region_hash = t, h
            main_pal = Counter(f["pal"] for f in s.frames).most_common(1)[0][0]
            ref_pal = s.palettes[main_pal]
        elif h != region_hash:
            raise SystemExit(f"{p}: ROM sprite diversa dalla prima sessione")
        else:
            main_pal = Counter(f["pal"] for f in s.frames).most_common(1)[0][0]
            sp = slice(board.PEN_BASE, board.PEN_BASE + board.NCOLORS * board.COLOR_GRAN)
            if not np.array_equal(s.palettes[main_pal][sp], ref_pal[sp]):
                print(f"ATTENZIONE: {p}: palette sprite diversa dalla prima sessione (uso la prima)")
        u = observe_one(s, t, rams)
        info.append({"sessione": s.path.name, "frame": s.nframes, "codici": len({c for c, _ in u})})
        usage.update(u)
    return tiles, by_code_from(usage), ref_pal, info


def game_dir(args) -> Path:
    """output\\<gioco>, dove <gioco> e' il setname della prima sessione (dal manifest)."""
    try:
        name = json.loads((Path(args.sessions[0]) / "manifest.json").read_text(encoding="utf-8"))["setname"]
    except (OSError, KeyError, ValueError):
        name = Path(args.sessions[0]).name.split("_")[0]
    return ROOT / "output" / name


def out_dir(args) -> Path:
    """Cartella degli output grafici: --out se indicato, altrimenti output\\<gioco>\\sprites
    (l'audio va in output\\<gioco>\\audio, vedi comando 'audio')."""
    d = Path(args.out) if args.out else game_dir(args) / "sprites"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cps2_out_dir(args, sessions: Session | list[Session]) -> Path:
    """Default: output\\<set>\\sprites\\work\\<session>; several sessions share
    work\\combined_<hash of the session names>, so the same batch always lands in the same folder."""
    if not isinstance(sessions, (list, tuple)):
        sessions = [sessions]
    if args.out:
        output = Path(args.out)
    else:
        session = sessions[0]
        if len(sessions) == 1:
            folder = session.path.name
        else:
            names = "\n".join(sorted(current.path.name for current in sessions))
            folder = "combined_" + hashlib.sha1(names.encode("utf-8")).hexdigest()[:8]
        output = cps2_publish_dir(args, session) / "work" / folder
    output.mkdir(parents=True, exist_ok=True)
    return output


def cps2_publish_dir(args, session) -> Path:
    """output\\<set>\\sprites under --output-root (the app's configured output folder) or the project's output."""
    setname = str(session.manifest.get("setname") or session.path.name.split("_")[0])
    root = Path(args.output_root) if getattr(args, "output_root", None) else ROOT / "output"
    return root / setname / "sprites"


def load_cps2_sessions(paths: list[str]) -> list[Session]:
    """Load the sessions of one CPS-2 batch and check they describe the same game and graphics ROM."""
    from .boards import capcom_cps2 as board

    sessions = []
    seen = set()
    for path in paths:
        current = Session.load(path)
        if current.path.resolve() in seen:
            raise SystemExit(f"{path}: sessione indicata più volte")
        seen.add(current.path.resolve())
        missing = [tag for tag in board.OBJECT_RAM_SHARES if not current.has_share(tag)]
        if missing:
            raise SystemExit(
                f"{path}: mancano le share runtime {', '.join(missing)}; "
                "cattura il gioco con il plugin spritegrab aggiornato"
            )
        sessions.append(current)

    first = sessions[0]
    setname = first.manifest.get("setname")
    region_digest = None
    for current in sessions:
        if current.manifest.get("setname") != setname:
            raise SystemExit(
                f"{current.path}: setname {current.manifest.get('setname')!r} diverso da {setname!r}"
            )
        if len(sessions) > 1:
            digest = hashlib.sha1(current.region(board.GFX_REGION).tobytes()).hexdigest()
            if region_digest is None:
                region_digest = digest
            elif digest != region_digest:
                raise SystemExit(f"{current.path}: la regione {board.GFX_REGION} differisce dalla prima sessione")
    return sessions


CPS2_MIN_PALETTE_FRAMES = 120


def palette_frame_counts(sessions: list[Session], palette_maps: list[dict[int, int]]) -> Counter:
    """Frames during which each global palette id is active, summed over all sessions (every frame, not samples)."""
    counts: Counter = Counter()
    for current, palette_map in zip(sessions, palette_maps):
        for frame in current.frames:
            palette_id = palette_map.get(int(frame.get("pal", -1)))
            if palette_id is not None:
                counts[palette_id] += 1
    return counts


def session_levels(session: Session, tag: str | None) -> np.ndarray | None:
    """Level number (stored value + 1) per frame from the per-frame CPU read `tag`, or None if not captured."""
    if not tag or not any(read.get("tag") == tag for read in session.manifest.get("frame_reads", [])):
        return None
    data = session.read_frames(tag)
    if data.shape[1] != 1:
        raise SystemExit(f"{session.path}: la lettura {tag!r} deve essere di un byte, trovati {data.shape[1]}")
    return data[:, 0].astype(np.int64) + 1


TOUR_START_RE = re.compile(r"^start pressed at frame (\d+)$", re.MULTILINE)
TOUR_DEFAULT_START = 1300          # shmup_tour.lua START_FRAME default, used by the tours logged before 2026-12-03
ATTRACT_LEVEL_NUMBER = 99          # after every real level: the "lowest level" rule keeps shared sprites in the levels


def tour_start_frame(session: Session) -> int | None:
    """Frame of the Start press of an automatic tour (tour_log.txt), or None for other captures."""
    try:
        text = (session.path / "tour_log.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = TOUR_START_RE.search(text)
    if match:
        return int(match.group(1))
    # older logs (19xx_tour.lua, shmup_tour.lua before 2026-12-03) start with "<set> tour: ..." and used Start 1300
    return TOUR_DEFAULT_START if re.match(r"^\S+ tour: ", text) else None


def with_tour_attract(session: Session, levels: np.ndarray | None) -> np.ndarray | None:
    """Levels with the frames before an automatic tour's Start press (title, demo) set to ATTRACT_LEVEL_NUMBER."""
    start = tour_start_frame(session)
    if levels is None or start is None:
        return levels
    levels = np.array(levels, copy=True)
    levels[:max(0, start - 1)] = ATTRACT_LEVEL_NUMBER          # index 0 = frame 1
    return levels


LEVEL_NAMES: dict[int, str] = {}   # set by cmd_cps2 from --level-name (e.g. gigawing 8 = tutorial)


def level_label(level: int | None) -> str:
    """Folder name of a level: a configured name (--level-name) or levelN."""
    if level is None:
        return "level_unknown"
    return LEVEL_NAMES.get(level, f"level{level}")


def level_title(level: int | None) -> str:
    if level is None:
        return "unknown level"
    return LEVEL_NAMES.get(level, f"level {level}")


def merge_session_palettes(
    sessions: list[Session],
) -> tuple[np.ndarray, list[dict[int, int]], list[dict]]:
    """Number distinct palettes across sessions in order of first appearance.

    Returns the global palette table, one local-id -> global-id map per session and, for each global id,
    the session/local id where it was first seen. With one session the ids are unchanged."""
    table: list[np.ndarray] = []
    by_content: dict[bytes, int] = {}
    maps = []
    origins = []
    width = None
    for current in sessions:
        if current.palettes.size:
            if width is None:
                width = current.palettes.shape[1]
            elif current.palettes.shape[1] != width:
                raise SystemExit(f"{current.path}: numero di voci palette diverso dalla prima sessione")
        mapping = {}
        for local_id, palette in enumerate(current.palettes):
            key = palette.tobytes()
            global_id = by_content.get(key)
            if global_id is None:
                global_id = len(table)
                by_content[key] = global_id
                table.append(palette)
                origins.append({"session": current.path.name, "palette_id": local_id})
            mapping[local_id] = global_id
        maps.append(mapping)
    palettes = np.stack(table) if table else np.zeros((0, 0), dtype=np.uint32)
    return palettes, maps, origins


def save_sheet_pages(sheet, output: Path, name: str) -> list[str]:
    """Render and save a sheet; if it is taller than layout.MAX_SHEET_HEIGHT, save pages <stem>_001.png, ...

    `name` may contain a sub-folder (level3/sheet_sprites.png). Returns the relative names written."""
    from PIL import Image

    from .layout import render_sheet, split_sheet_pages

    # these are images we generate ourselves: Pillow's decompression-bomb guard does not apply (a page can exceed
    # its 179 M pixel limit when a single object is wider than the usual row budget)
    Image.MAX_IMAGE_PIXELS = None
    pages = split_sheet_pages(sheet)
    target = Path(name)
    if len(pages) == 1:
        names = [name]
    else:
        names = [str(target.with_name(f"{target.stem}_{number:03d}{target.suffix}")).replace("\\", "/")
                 for number in range(1, len(pages) + 1)]
    for page, page_name in zip(pages, names):
        render_sheet(page).save(output / page_name, optimize=True)
    return names


CPS2_VARIANT_SHEET = "sheet_sprites_grouped_variants.png"
CPS2_VARIANT_COLUMNS = 16


def remove_cps2_published_sheets(directory: Path) -> None:
    """Delete variant and scroll-layer sheets written by earlier runs (including the old paginated
    sheet_sprites_grouped_variants_NNN.png files), so stale sheets are never published next to new ones."""
    for pattern in (
        "sheet_sprites_grouped*.png",
        "sheet_sprites_level*.png",
        "sheet_scroll*.png",
        "sheet_sprites_rom_*.png",
        "sheet_cps2_sprites_*.png",  # name used for the ROM pages before 2026-11-29
    ):
        for path in directory.glob(pattern):
            path.unlink()
    # per-level folders (level1, ..., level_unknown, named ones such as tutorial): remove only the sheets this
    # command writes there; the work folder is left alone
    for folder in directory.iterdir():
        if not folder.is_dir() or folder.name == "work":
            continue
        for pattern in ("sheet_sprites*.png", "sheet_scroll*.png"):
            for path in folder.glob(pattern):
                path.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()


def _cps2_unknown_colour(variant: dict) -> bool:
    return variant["palette_ids"] == {-1}


def cps2_grouped_sheet(
    pattern_records: list[dict],
    cols: int,
    game_label: str,
    scale: int,
    coverage: str | None = None,
    variant_name: str = CPS2_VARIANT_SHEET,
):
    from .layout import HIGHLIGHT, Cell, Panel, Sheet

    cells = []
    unknown = 0
    for record in pattern_records:
        main = record["variants"][0]
        is_unknown = _cps2_unknown_colour(main)
        unknown += is_unknown
        cells.append(Cell(main["image"], border=HIGHLIGHT if is_unknown else None))
    rows = (len(cells) + cols - 1) // cols
    return Sheet(
        [
            Panel(
                cells,
                cols,
                16,
                16,
                title=f"{game_label}: {len(pattern_records)} observed CPS-2 object patterns",
                row_labels=[f"{row * cols:04X}" for row in range(rows)],
                variable_cells=True,
            )
        ],
        legend=[
            "One cell = one distinct multi-tile object pattern observed in CPS-2 object RAM "
            "(pattern index = row + column, hex).",
            "Colour = most frequent observed palette; grey + RED frame = unknown colour "
            f"({unknown}). Variants: {variant_name}.",
            *([coverage] if coverage else []),
        ],
        scale=scale,
    )


def cps2_variant_sheet(
    pattern_records: list[dict],
    cols: int,
    game_label: str,
    scale: int,
    grouped_name: str = "sheet_sprites_grouped.png",
):
    """Standard variants layout: one row per pattern (label = its index in the grouped sheet),
    first cell (*) = version shown in the grouped sheet, captions cN PM."""
    from .layout import Cell, Panel, Sheet

    rows_with_variants = [
        (index, record["variants"])
        for index, record in enumerate(pattern_records)
        if len(record["variants"]) > 1
    ]
    if not rows_with_variants:
        return None
    vcols = min(CPS2_VARIANT_COLUMNS, max(len(variants) for _, variants in rows_with_variants))
    cells, labels = [], []
    for index, variants in rows_with_variants:
        for start in range(0, len(variants), vcols):
            chunk = variants[start:start + vcols]
            labels.append(f"{index:04X}" if start == 0 else f"{index:04X}+")
            for offset, variant in enumerate(chunk):
                tag = "*" if start + offset == 0 else ""
                group = min(variant["color_groups"])
                palette_id = min(variant["palette_ids"])
                caption = f"{tag}c{group:X} P{palette_id}" if palette_id >= 0 else f"{tag}c{group:X} P?"
                cells.append(Cell(variant["image"], caption=caption))
            cells.extend(Cell(None) for _ in range(vcols - len(chunk)))
    return Sheet(
        [
            Panel(
                cells,
                vcols,
                16,
                16,
                title=f"{game_label}: observed CPS-2 palette variants per object pattern",
                row_labels=labels,
                variable_cells=True,
            )
        ],
        legend=[
            f"One row per object pattern (index in {grouped_name} on the left); "
            "first cell (*) = version in the grouped sheet.",
            "Caption cN = colour group N (object attribute), PN = observed palette version N; "
            "identical renderings are merged.",
        ],
        scale=scale,
    )


def publish_cps2_sheets(output: Path, session: Session, filenames: list[str], published: Path | None = None) -> Path:
    if published is None:
        setname = str(session.manifest.get("setname") or session.path.name.split("_")[0])
        published = ROOT / "output" / setname / "sprites"
    published.mkdir(parents=True, exist_ok=True)
    if published.resolve() != output.resolve():
        remove_cps2_published_sheets(published)
    for filename in filenames:
        source = output / filename
        destination = published / filename
        if source.resolve() != destination.resolve():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    return published


def pens_for(pal, color):
    base = board.PEN_BASE + color * board.COLOR_GRAN
    return pal[base:base + board.COLOR_GRAN]


# ------------------------------------------------------------------ validate
def cmd_validate(args) -> None:
    s, tiles, rams, out = load_common(args.session)
    w, h = s.manifest["screen"]["width"], s.manifest["screen"]["height"]
    vdir = out / "validate"
    vdir.mkdir(exist_ok=True)
    lats = (board.SPRITERAM_LATENCY - 1, board.SPRITERAM_LATENCY)
    totals = {lat: [0, 0] for lat in lats}
    print(f"{'frame':>6} {'pixel':>6} {'lat' + str(lats[0]):>7} {'lat' + str(lats[1]):>7}")
    for i, fr in enumerate(s.frames):
        scr = s.screen(i)
        if scr is None:
            continue
        pens = s.palettes[fr["pal"]]
        row = []
        for lat in lats:
            if i - lat < 0:
                row.append(None); continue
            buf = compose(board.parse_spriteram(rams[i - lat]), tiles, pens, w, h)
            m = buf != 0
            ok = int(((buf & 0xFFFFFF) == (scr & 0xFFFFFF))[m].sum())
            totals[lat][0] += ok; totals[lat][1] += int(m.sum())
            row.append((ok, int(m.sum()), buf))
            if lat == board.SPRITERAM_LATENCY and not args.no_png:
                render.save_png(buf, vdir / f"{fr['frame']:06d}_sprites.png")
                render.save_png(scr | 0xFF000000, vdir / f"{fr['frame']:06d}_screen.png")
        pct = [f"{100 * r[0] / r[1]:6.1f}%" if r and r[1] else "    n/a" for r in row]
        print(f"{fr['frame']:>6} {row[1][1] if row[1] else 0:>6} {pct[0]} {pct[1]}")
    for lat, (ok, tot) in totals.items():
        print(f"TOTALE latenza {lat}: {ok}/{tot} = {100 * ok / max(tot, 1):.2f}%")


def compose_cps2_sprites(
    sprites: list[Cps2Sprite],
    decoded: np.ndarray,
    palette: np.ndarray,
    width: int,
    height: int,
) -> np.ndarray:
    from .boards import capcom_cps2 as cps2

    image = np.zeros((height, width), dtype=np.uint32)
    for sprite in sprites:
        start = sprite.color_group * cps2.COLOR_GRANULARITY
        pens = palette[start:start + cps2.COLOR_GRANULARITY]
        for code, x, y in cps2.sprite_tile_positions(sprite):
            render.blit(
                image,
                decoded[code % len(decoded)],
                x,
                y,
                pens,
                cps2.TRANSPARENT,
                sprite.flip_x,
                sprite.flip_y,
            )
    return image


def _blit_cps2_sprite_with_priority(
    destination: np.ndarray,
    priority_bitmap: np.ndarray,
    tile: np.ndarray,
    x: int,
    y: int,
    pens: np.ndarray,
    transparent: int,
    flip_x: bool,
    flip_y: bool,
    priority_mask: int,
    claimed: np.ndarray,
    source_ids: np.ndarray | None = None,
) -> None:
    """Draw one tile like MAME's prio_transpen.

    Every opaque source pixel marks its position as claimed (MAME sets the priority bitmap to 31 and
    pmask always includes bit 31), even when the tilemap mask blocks it, so no later sprite can draw there.
    """
    if flip_x:
        tile = tile[:, ::-1]
    if flip_y:
        tile = tile[::-1, :]
    tile_height, tile_width = tile.shape
    screen_height, screen_width = destination.shape
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + tile_width, screen_width), min(y + tile_height, screen_height)
    if x0 >= x1 or y0 >= y1:
        return

    source = tile[y0 - y:y1 - y, x0 - x:x1 - x]
    target = destination[y0:y1, x0:x1]
    priority = priority_bitmap[y0:y1, x0:x1]
    claimed_region = claimed[y0:y1, x0:x1]
    opaque = source != transparent
    unblocked = (priority_mask & np.left_shift(1, priority.astype(np.uint32))) == 0
    visible = opaque & unblocked & ~claimed_region
    target[visible] = pens[source[visible]] | 0xff000000
    claimed_region |= opaque
    if source_ids is not None:
        source_ids[y0:y1, x0:x1][visible] = 4


def compose_cps2_scene(
    layers: dict[int, Cps2LayerImage],
    sprites: list[Cps2Sprite],
    decoded_sprites: np.ndarray,
    palette: np.ndarray,
    layer_control: int,
    sprite_priority: int,
    width: int,
    height: int,
    source_ids: np.ndarray | None = None,
) -> np.ndarray:
    from .boards import capcom_cps2 as cps2

    if source_ids is not None:
        if source_ids.shape != (height, width):
            raise ValueError(f"Expected source map shape {(height, width)}, got {source_ids.shape}")
        source_ids.fill(0)

    layer_order, priority_masks = cps2.cps2_priority_masks(layer_control, sprite_priority)
    image = np.full((height, width), 0xff000000, dtype=np.uint32)
    priority_bitmap = np.zeros((height, width), dtype=np.uint8)
    for order_index, (layer, _) in enumerate(layer_order):
        rendered = layers.get(layer)
        if rendered is None:
            continue
        image[rendered.opaque] = rendered.pixels[rendered.opaque]
        priority_bitmap[rendered.opaque] |= 1 << order_index
        if source_ids is not None:
            source_ids[rendered.opaque] = layer

    # MAME 0.282 cps2_render_sprites walks the buffer from the last entry down to entry 0; with the
    # claimed-pixel rule the highest object RAM entry ends up on top.
    claimed = np.zeros((height, width), dtype=bool)
    for sprite in reversed(sprites):
        start = sprite.color_group * cps2.COLOR_GRANULARITY
        pens = palette[start:start + cps2.COLOR_GRANULARITY]
        priority_mask = priority_masks[sprite.priority]
        for code, x, y in cps2.sprite_tile_positions(sprite):
            _blit_cps2_sprite_with_priority(
                image,
                priority_bitmap,
                decoded_sprites[code % len(decoded_sprites)],
                x,
                y,
                pens,
                cps2.TRANSPARENT,
                sprite.flip_x,
                sprite.flip_y,
                priority_mask,
                claimed,
                source_ids,
            )
    return image


def cmd_validate_cps2(args) -> None:
    from .boards import capcom_cps2 as cps2

    if args.lag_frames < 0:
        raise SystemExit("--lag-frames non può essere negativo")

    session = Session.load(args.session)
    required_shares = (*cps2.OBJECT_RAM_SHARES, ":output")
    missing = [tag for tag in required_shares if not session.has_share(tag)]
    if missing:
        raise SystemExit(
            f"{args.session}: mancano le share runtime {', '.join(missing)}"
        )
    try:
        bank_watch = session.watch(*cps2.OBJECT_RAM_BANK_WATCH)
    except KeyError as exc:
        raise SystemExit(
            f"{args.session}: manca il watch del banco object RAM CPS-2"
        ) from exc

    decoded = gfx.decode(session.region(cps2.GFX_REGION), cps2.SPRITE_LAYOUT)
    object_rams = [session.share_frames(tag) for tag in cps2.OBJECT_RAM_SHARES]
    output_frames = session.share_frames(":output")
    available_frames = min(
        session.nframes,
        len(bank_watch),
        len(output_frames),
        *(len(ram) for ram in object_rams),
    )
    width = int(session.manifest["screen"]["width"])
    height = int(session.manifest["screen"]["height"])
    output = (
        Path(args.out)
        if args.out
        else cps2_out_dir(args, session) / "validation"
    )
    output.mkdir(parents=True, exist_ok=True)

    frame_results = []
    total_predicted = 0
    total_matched = 0
    for frame_index, frame in enumerate(session.frames):
        if not frame.get("shot"):
            continue
        ram_index = frame_index - args.lag_frames
        if ram_index < 0 or ram_index >= available_frames:
            frame_results.append(
                {
                    "frame": frame["frame"],
                    "status": "skipped",
                    "reason": "object_ram_frame_unavailable",
                }
            )
            continue
        palette_id = int(frame["pal"])
        if not 0 <= palette_id < len(session.palettes):
            raise SystemExit(
                f"{args.session}: palette {palette_id} non valida al frame {frame['frame']}"
            )

        bank = cps2.decode_object_ram_bank(bank_watch[ram_index])
        if not share_has_frame(object_rams[bank], ram_index):
            frame_results.append(
                {"frame": frame["frame"], "status": "skipped", "reason": "object_ram_frame_not_saved"}
            )
            continue
        sprites = cps2.iter_sprite_objects(
            object_rams[bank][ram_index],
            output_frames[ram_index],
        )
        predicted = compose_cps2_sprites(
            sprites,
            decoded,
            session.palettes[palette_id],
            width,
            height,
        )
        screen = session.screen(frame_index)
        if screen is None:
            continue
        mask = predicted != 0
        matches = mask & ((predicted & 0xFFFFFF) == (screen & 0xFFFFFF))
        predicted_pixels = int(mask.sum())
        matched_pixels = int(matches.sum())
        total_predicted += predicted_pixels
        total_matched += matched_pixels
        frame_results.append(
            {
                "frame": frame["frame"],
                "ram_frame": session.frames[ram_index]["frame"],
                "object_ram_bank": cps2.OBJECT_RAM_SHARES[bank],
                "sprites": len(sprites),
                "predicted_sprite_pixels": predicted_pixels,
                "exact_rgb_matches": matched_pixels,
                "match_pct": (
                    round(100 * matched_pixels / predicted_pixels, 2)
                    if predicted_pixels
                    else None
                ),
            }
        )
        if not args.no_png:
            diff = np.zeros(screen.shape, dtype=np.uint32)
            diff[matches] = 0xFF00FF00
            diff[mask & ~matches] = 0xFFFF0055
            frame_number = int(frame["frame"])
            render.save_png(predicted, output / f"frame_{frame_number:06d}_sprites.png")
            render.save_png(diff, output / f"frame_{frame_number:06d}_diff.png")

    if not any(result.get("status") != "skipped" for result in frame_results):
        raise SystemExit(f"{args.session}: nessuno screenshot validabile trovato")
    report = {
        "setname": session.manifest.get("setname"),
        "session": session.path.name,
        "screenshots": len(frame_results),
        "lag_frames": args.lag_frames,
        "screen_origin_offset": {
            "x": cps2.SCREEN_ORIGIN_X,
            "y": cps2.SCREEN_ORIGIN_Y,
        },
        "comparison": (
            "Exact RGB matches among non-transparent rendered sprite pixels; "
            "background layers and CPS-2 sprite priority are not composited."
        ),
        "predicted_sprite_pixels": total_predicted,
        "exact_rgb_matches": total_matched,
        "match_pct": (
            round(100 * total_matched / total_predicted, 2)
            if total_predicted
            else None
        ),
        "frames": frame_results,
    }
    report_path = output / "cps2_validation.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"CPS-2 validation: {total_matched}/{total_predicted} pixel sprite "
        f"corrispondenti ({report['match_pct']}%) su {len(frame_results)} screenshot"
    )
    print(f"report in {report_path}")


class Cps2ValidationUnavailable(ValueError):
    """The session lacks the runtime data needed for a CPS-2 scene validation."""


def cmd_validate_cps2_layers(args) -> None:
    if args.lag_frames < 0:
        raise SystemExit("--lag-frames non può essere negativo")
    if args.sprite_lag_frames < 0:
        raise SystemExit("--sprite-lag-frames non può essere negativo")
    session = Session.load(args.session)
    output = Path(args.out) if args.out else cps2_out_dir(args, session) / "validation_layers"
    try:
        report = run_cps2_layer_validation(
            session, output, args.lag_frames, args.sprite_lag_frames, write_png=not args.no_png
        )
    except Cps2ValidationUnavailable as exc:
        raise SystemExit(f"{args.session}: {exc}") from exc
    print(
        f"CPS-2 layer validation: {report['exact_rgb_matches']}/{report['screen_pixels']} pixel schermo "
        f"corrispondenti ({report['match_pct']}%) su {report['screenshots']} screenshot"
    )
    print(f"report in {output / 'cps2_layers_validation.json'}")


def run_cps2_layer_validation(
    session: Session,
    output: Path,
    lag_frames: int,
    sprite_lag_frames: int,
    write_png: bool = False,
    decoded_graphics=None,
) -> dict:
    """Compose every screenshot's scene (tilemaps + sprites) and compare it with the screenshot.

    Writes cps2_layers_validation.json (and optional PNGs) into `output` and returns the report."""
    from .boards import capcom_cps2 as cps2

    required_shares = (*cps2.OBJECT_RAM_SHARES, ":output", ":cps_b_regs")
    missing = [tag for tag in required_shares if not session.has_share(tag)]
    if missing:
        raise Cps2ValidationUnavailable(f"mancano le share runtime {', '.join(missing)}")
    try:
        bank_watch = session.watch(*cps2.OBJECT_RAM_BANK_WATCH)
        gfx_frames, gfx_samples = session.sampled_share_frames(":gfxram")
        cps_a_frames, cps_a_samples = session.sampled_share_frames(":cps_a_regs")
    except KeyError as exc:
        raise Cps2ValidationUnavailable(
            "mancano i campioni CPS-2 dei tilemap; ricattura con SG_SAMPLE_EVERY e SG_SAMPLE_PHASE"
        ) from exc
    if not np.array_equal(gfx_frames, cps_a_frames):
        raise Cps2ValidationUnavailable("i frame campionati di :gfxram e :cps_a_regs non coincidono")

    sample_indexes = {int(frame): index for index, frame in enumerate(gfx_frames)}
    if decoded_graphics is None:
        decoded_graphics = cps2.decode_tile_graphics(session.region(cps2.GFX_REGION))
    object_rams = [session.share_frames(tag) for tag in cps2.OBJECT_RAM_SHARES]
    output_frames = session.share_frames(":output")
    cps_b_frames = session.share_frames(":cps_b_regs")
    available_frames = min(
        session.nframes,
        len(bank_watch),
        len(output_frames),
        len(cps_b_frames),
        *(len(ram) for ram in object_rams),
    )
    width = int(session.manifest["screen"]["width"])
    height = int(session.manifest["screen"]["height"])
    output.mkdir(parents=True, exist_ok=True)

    frame_results = []
    total_pixels = 0
    total_matches = 0
    source_names = {
        0: "background",
        1: "scroll1",
        2: "scroll2",
        3: "scroll3",
        4: "sprites",
    }
    source_totals = {
        name: {"pixels": 0, "exact_rgb_matches": 0}
        for name in source_names.values()
    }
    sprite_totals = {
        "predicted_pixels": 0,
        "sprite_only_matches": 0,
        "pixels_blocked_by_compositor": 0,
        "blocked_pixels_matching_screen": 0,
    }
    from .progress import ProgressReporter

    progress = ProgressReporter(sum(1 for frame in session.frames if frame.get("shot")),
                                tr("Validation {session}: screenshots").format(session=session.path.name))
    for frame_index, frame in enumerate(session.frames):
        if not frame.get("shot"):
            continue
        progress.advance()
        tilemap_index = frame_index - lag_frames
        sprite_index = frame_index - sprite_lag_frames
        if (
            tilemap_index < 0
            or tilemap_index >= available_frames
            or sprite_index < 0
            or sprite_index >= available_frames
        ):
            frame_results.append(
                {"frame": frame["frame"], "status": "skipped", "reason": "runtime_frame_unavailable"}
            )
            continue
        tilemap_frame = int(session.frames[tilemap_index]["frame"])
        sprite_frame = int(session.frames[sprite_index]["frame"])
        sample_index = sample_indexes.get(tilemap_frame)
        if sample_index is None:
            frame_results.append(
                {"frame": frame["frame"], "status": "skipped", "reason": "tilemap_sample_unavailable"}
            )
            continue

        palette_id = int(frame["pal"])
        if not 0 <= palette_id < len(session.palettes):
            raise Cps2ValidationUnavailable(f"palette {palette_id} non valida al frame {frame['frame']}")
        bank = cps2.decode_object_ram_bank(bank_watch[sprite_index])
        if not share_has_frame(object_rams[bank], sprite_index):
            frame_results.append(
                {"frame": frame["frame"], "status": "skipped", "reason": "object_ram_frame_not_saved"}
            )
            continue
        # MAME latches only the object RAM (and its bank) early; the CPS-B layer control and the output registers
        # (sprite priority, sprite offsets) are read when the frame is drawn, like the tilemaps: use their lag.
        # (19xx Sinden tour frame 149,700: layer control switched on at frame N-1, still off at N-2.)
        register_index = tilemap_index
        sprites = cps2.iter_sprite_objects(
            object_rams[bank][sprite_index],
            output_frames[register_index],
        )
        cps_a_regs = cps_a_samples[sample_index]
        cps_a_words = np.asarray(cps_a_regs, dtype=np.uint8).view(">u2")
        cps_b_words = np.asarray(cps_b_frames[register_index], dtype=np.uint8).view(">u2")
        output_words = np.asarray(output_frames[register_index], dtype=np.uint8).view(">u2")
        layer_control = int(cps_b_words[cps2.LAYER_CONTROL_OFFSET // 2])
        sprite_priority = int(output_words[cps2.SPRITE_PRIORITY_OFFSET // 2])
        video_control = int(cps_a_words[0x22 // 2])
        enabled = cps2.enabled_tilemap_layers(layer_control, video_control)
        layers = {
            layer: cps2.render_tilemap_layer(
                gfx_samples[sample_index],
                cps_a_regs,
                session.palettes[palette_id],
                decoded_graphics,
                layer,
                width,
                height,
            )
            for layer, is_enabled in enabled.items()
            if is_enabled
        }
        source_ids = np.zeros((height, width), dtype=np.uint8)
        rendered = compose_cps2_scene(
            layers,
            sprites,
            decoded_graphics.scroll2,
            session.palettes[palette_id],
            layer_control,
            sprite_priority,
            width,
            height,
            source_ids,
        )
        screen = session.screen(frame_index)
        if screen is None:
            continue
        matches = (rendered & 0xffffff) == (screen & 0xffffff)
        matched_pixels = int(matches.sum())
        pixel_count = int(matches.size)
        total_matches += matched_pixels
        total_pixels += pixel_count
        sprite_preview = compose_cps2_sprites(
            sprites,
            decoded_graphics.scroll2,
            session.palettes[palette_id],
            width,
            height,
        )
        sprite_mask = sprite_preview != 0
        sprite_only_matches = sprite_mask & (
            (sprite_preview & 0xffffff) == (screen & 0xffffff)
        )
        blocked_sprites = sprite_mask & (source_ids != 4)
        sprite_diagnostics = {
            "predicted_pixels": int(sprite_mask.sum()),
            "sprite_only_matches": int(sprite_only_matches.sum()),
            "pixels_blocked_by_compositor": int(blocked_sprites.sum()),
            "blocked_pixels_matching_screen": int(
                (blocked_sprites & sprite_only_matches).sum()
            ),
        }
        for key, value in sprite_diagnostics.items():
            sprite_totals[key] += value
        source_results = {}
        for source_id, name in source_names.items():
            source_mask = source_ids == source_id
            source_pixels = int(source_mask.sum())
            source_matches = int(matches[source_mask].sum())
            source_totals[name]["pixels"] += source_pixels
            source_totals[name]["exact_rgb_matches"] += source_matches
            source_results[name] = {
                "pixels": source_pixels,
                "exact_rgb_matches": source_matches,
                "match_pct": (
                    round(100 * source_matches / source_pixels, 2)
                    if source_pixels
                    else None
                ),
            }
        layer_order, _ = cps2.cps2_priority_masks(layer_control, sprite_priority)
        frame_results.append(
            {
                "frame": frame["frame"],
                "ram_frame": sprite_frame,
                "tilemap_frame": tilemap_frame,
                "object_ram_bank": cps2.OBJECT_RAM_SHARES[bank],
                "sprites": len(sprites),
                "layer_control": f"0x{layer_control:04x}",
                "sprite_priority": f"0x{sprite_priority:04x}",
                "layer_order": [layer for layer, _ in layer_order],
                "layer_priorities": [priority for _, priority in layer_order],
                "enabled_layers": [layer for layer, state in enabled.items() if state],
                "exact_rgb_matches": matched_pixels,
                "screen_pixels": pixel_count,
                "match_pct": round(100 * matched_pixels / pixel_count, 2),
                "sources": source_results,
                "sprite_priority_diagnostics": sprite_diagnostics,
            }
        )
        if write_png:
            frame_number = int(frame["frame"])
            for layer, rendered_layer in layers.items():
                render.save_png(
                    rendered_layer.pixels,
                    output / f"frame_{frame_number:06d}_layer_{layer}.png",
                )
            render.save_png(rendered, output / f"frame_{frame_number:06d}_composite.png")
            diff = np.zeros(screen.shape, dtype=np.uint32)
            diff[matches] = 0xff00ff00
            diff[~matches] = 0xffff0055
            render.save_png(diff, output / f"frame_{frame_number:06d}_scene_diff.png")

    validated = sum(1 for result in frame_results if result.get("status") != "skipped")
    if not validated:
        raise Cps2ValidationUnavailable("nessuno screenshot con i campioni CPS-2 necessari")
    report = {
        "setname": session.manifest.get("setname"),
        "session": session.path.name,
        "screenshots": len(frame_results),
        "screenshots_validated": validated,
        "lag_frames": lag_frames,
        "tilemap_lag_frames": lag_frames,
        "sprite_lag_frames": sprite_lag_frames,
        "comparison": "Exact RGB matches over the full visible screen after CPS-2 tilemap and sprite composition.",
        "exact_rgb_matches": total_matches,
        "screen_pixels": total_pixels,
        "match_pct": round(100 * total_matches / total_pixels, 2) if total_pixels else None,
        "sources": {
            name: {
                **totals,
                "match_pct": (
                    round(100 * totals["exact_rgb_matches"] / totals["pixels"], 2)
                    if totals["pixels"]
                    else None
                ),
            }
            for name, totals in source_totals.items()
        },
        "sprite_priority_diagnostics": sprite_totals,
        "frames": frame_results,
    }
    report_path = output / "cps2_layers_validation.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


# ------------------------------------------------------------------ sheet
def cmd_sheet(args) -> None:
    tiles, by_code, pal, info = load_many(args.sessions, args.observed)
    out = out_dir(args)
    nonempty = (tiles != board.TRANSPARENT).any(axis=(1, 2))
    gray = np.array([0xFF000000 | (g << 16) | (g << 8) | g for g in np.linspace(40, 230, 16).astype(int)], np.uint32)
    cols = args.cols
    rows = (board.NCODES + cols - 1) // cols
    sheet = np.zeros((rows * 16, cols * 16), np.uint32)
    for code in range(board.NCODES):
        x, y = (code % cols) * 16, (code // cols) * 16
        if code in by_code:
            pens = pens_for(pal, by_code[code][0][1])
            render.blit(sheet, tiles[code], x, y, pens, board.TRANSPARENT)
        elif nonempty[code]:
            render.blit(sheet, tiles[code], x, y, gray, board.TRANSPARENT)

    variants = [(code, color) for code, v in sorted(by_code.items()) for _, color in v[1:]]
    if variants:
        vrows = (len(variants) + cols - 1) // cols
        vsheet = np.zeros((vrows * 16, cols * 16), np.uint32)
        for j, (code, color) in enumerate(variants):
            render.blit(vsheet, tiles[code], (j % cols) * 16, (j // cols) * 16, pens_for(pal, color), board.TRANSPARENT)
        render.save_png(vsheet, out / "sheet_observed_variants.png")
    render.save_png(sheet, out / "sheet_observed.png")

    n_nonempty = int(nonempty.sum())
    report = {
        "sessioni": info,
        "codici_totali": board.NCODES,
        "codici_non_vuoti": n_nonempty,
        "codici_visti": len(by_code),
        "copertura_pct": round(100 * len(by_code) / n_nonempty, 1),
        "codici_multi_palette": len([c for c, v in by_code.items() if len(v) > 1]),
        "varianti": [{"code": f"0x{c:03x}", "color": k} for c, k in variants],
        "codici": {f"0x{c:03x}": [{"color": k, "frames": n} for n, k in v] for c, v in sorted(by_code.items())},
    }
    (out / "observed_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for i in info:
        print(f"  {i['sessione']}: {i['frame']} frame, {i['codici']} codici")
    for k in ("codici_non_vuoti", "codici_visti", "copertura_pct", "codici_multi_palette"):
        print(f"{k:>22}: {report[k]}")
    print(f"output in {out}")


# ------------------------------------------------------------------ m4 (statico gng)
def cmd_m4(args) -> None:
    from .static import gng as st
    tiles, by_code, pal, info = load_many(args.sessions, args.observed)
    out = out_dir(args)
    region = Session.load(args.sessions[0]).region(":maincpu")
    cpu = st.Cpu(region)
    nonempty = (tiles != board.TRANSPARENT).any(axis=(1, 2))
    seeds = json.loads(Path(args.seeds).read_text(encoding="utf-8"))["seeds"]

    static = {}                          # code -> Counter(color)
    n_ok = 0
    for sd in seeds:
        s = st.parse_script(cpu, int(sd["ptr"], 16), sd["shape"])
        if not st.plausible(s, nonempty, board.NCODES):
            continue
        n_ok += 1
        for f in s.frames:
            for c in f.codes:
                static.setdefault(c, Counter())[f.color] += 1
    verifiable = [c for c in static if c in by_code]
    agree = sum(1 for c in verifiable if static[c].most_common(1)[0][0] in {k for _, k in by_code[c]})

    from .layout import Cell, Panel, Sheet, HIGHLIGHT, MANUAL, gray_pens, render_sheet, tile_image
    hints = load_palette_hints(args.hints)
    cols = args.cols
    rows = (board.NCODES + cols - 1) // cols
    row_labels = [f"{r * cols:03X}" for r in range(rows)]
    gray = gray_pens(16)
    codes = {}
    for code in range(board.NCODES):
        if not nonempty[code]:
            continue
        if code in by_code:
            color, src = by_code[code][0][1], "osservato"
        elif code in static:
            color, src = static[code].most_common(1)[0][0], "statico"
        elif code in hints:              # hand-assigned colour: only for codes with no verified colour
            color, src = hints[code]["color"], "manual"
        else:
            color, src = None, "sconosciuto"
        codes[f"0x{code:03x}"] = {"color": color, "fonte": src,
                                   "statico": dict(static[code]) if code in static else None}
        if src == "manual":
            codes[f"0x{code:03x}"]["note"] = hints[code]["note"]

    def sprite(code, color):
        return tile_image(tiles[code], gray if color is None else pens_for(pal, color), board.TRANSPARENT)

    # sheet principale: una casella per codice
    cells = []
    for code in range(board.NCODES):
        c = codes.get(f"0x{code:03x}")
        if c is None:
            cells.append(Cell(None))
        elif c["color"] is None:
            cells.append(Cell(sprite(code, None), border=HIGHLIGHT))
        else:
            cells.append(Cell(sprite(code, c["color"]), border=MANUAL if c["fonte"] == "manual" else None))
    n_unknown = sum(1 for v in codes.values() if v["color"] is None)
    n_manual = sum(1 for v in codes.values() if v["fonte"] == "manual")
    render_sheet(Sheet([Panel(cells, cols, 16, 16, title="Sprites 16x16, ROM order (8 columns: objects stay assembled)",
                              row_labels=row_labels)],
                       legend=["Sprites: each cell = one element (code = row + column, hexadecimal).",
                               legend_sprites_line2(n_unknown, n_manual)],
                       scale=args.scale)).save(out / "sheet_sprites.png", optimize=True)

    # alternative: 4 pannelli, uno per palette, con titolo e striscia dei 16 colori; i codici di colore ignoto
    # sono disegnati con la palette del pannello e hanno la cornice gialla; gli altri sono uguali in tutti i pannelli.
    panels = []
    for k in range(board.NCOLORS):
        pcells = []
        for code in range(board.NCODES):
            c = codes.get(f"0x{code:03x}")
            if c is None:
                pcells.append(Cell(None))
            elif c["color"] is None:
                pcells.append(Cell(sprite(code, k), border=HIGHLIGHT))
            elif c["fonte"] == "manual":
                # hand-assigned colours are hypotheses too: show them with each panel's palette, orange frame
                pcells.append(Cell(sprite(code, k), border=MANUAL))
            else:
                pcells.append(Cell(sprite(code, c["color"])))
        base = board.PEN_BASE + k * board.COLOR_GRAN
        panels.append(Panel(pcells, cols, 16, 16, title=f"PALETTE {k}  (pen 0x{base:02X}-0x{base + 15:02X})",
                            row_labels=row_labels, swatch=list(pal[base:base + board.COLOR_GRAN])))
    render_sheet(Sheet(panels, legend=[
        "Sprites with unknown colour: 4 side-by-side hypotheses, one per palette (title and colours at the top of each panel).",
        "RED frame = unknown-colour sprite, ORANGE frame = hand-assigned colour; both drawn with the panel's palette. "
        "All other cells already have their verified colour and are identical in every panel."],
        scale=args.scale)).save(out / "sheet_sprites_alternatives.png", optimize=True)

    # varianti osservate: codici visti con piu' di una palette
    var_codes = [c for c in sorted(by_code) if len(by_code[c]) > 1]
    if var_codes:
        vcols = max(len(by_code[c]) for c in var_codes)
        vcells = []
        for c in var_codes:
            for j, (_, color) in enumerate(by_code[c]):
                vcells.append(Cell(sprite(c, color), caption=f"{'*' if j == 0 else ''}pal {color}"))
            vcells.extend(Cell(None) for _ in range(vcols - len(by_code[c])))
        render_sheet(Sheet([Panel(vcells, vcols, 16, 16, title="Sprites used with more than one palette",
                                  col_labels=["main"] + [f"var{i}" for i in range(1, vcols)],
                                  row_labels=[f"{c:03X}" for c in var_codes])],
                           legend=["One row per sprite (code on the left); first cell (*) = version shown in the main sheet.",
                                   "Caption 'pal N' = sprite palette N (0-3)."],
                           scale=args.scale)).save(out / "sheet_sprites_variants.png", optimize=True)
    cnt = Counter(v["fonte"] for v in codes.values())
    report = {"sessioni": info, "semi": len(seeds), "script_validi": n_ok,
              "verifica": {"verificabili": len(verifiable), "accordo": agree},
              "conteggi": dict(cnt), "codici": codes}
    (out / "sprites_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"semi {len(seeds)}, script validi {n_ok}; codici dallo statico {len(static)}")
    print(f"verifica statico vs osservato: {agree}/{len(verifiable)}")
    print(f"osservati {cnt['osservato']}, solo statico {cnt['statico']}, sconosciuti {cnt['sconosciuto']}  "
          f"-> copertura {cnt['osservato'] + cnt['statico']}/{sum(cnt.values())}"
          + (f"; hand-assigned colours {cnt['manual']}" if cnt['manual'] else ""))
    print(f"output in {out}")


# ------------------------------------------------------------------ tilemaps (tiles + chars)
def cmd_tilemaps(args) -> None:
    from . import tilemaps as tm
    out = out_dir(args)
    chars = tiles = None
    fg_entries, bg_entries = [], []
    pal_by_key = {}
    pal_first = {}
    pal_frames = Counter()
    info = []
    for p in args.sessions:
        s = Session.load(p)
        if not (s.has_share(board.FG_SHARE) and s.has_share(board.BG_SHARE)):
            print(f"{p}: sessione senza video RAM di sfondo/testi, saltata (ricatturare)")
            continue
        if chars is None:
            chars = gfx.decode(s.region(board.CHAR_REGION), board.CHAR_LAYOUT)
            tiles = gfx.decode(s.region(board.TILE_REGION), board.TILE_LAYOUT)
        fg = s.share_frames(board.FG_SHARE)
        bg = s.share_frames(board.BG_SHARE)
        sc = s.watch(*board.SCROLL_WATCH)
        lat = 1                                   # misurato: video RAM e scroll del frame N-1 (100% fg e bg)
        fg_vis = tm.visible_indices_fg()
        for i in range(lat, s.nframes):
            row = s.palettes[s.frames[i]["pal"]]
            kf = tm.pal_key(row, board.CHAR_PEN_BASE, board.CHAR_GRAN * board.CHAR_NCOLORS)
            kb = tm.pal_key(row, board.TILE_PEN_BASE, board.TILE_GRAN * board.TILE_NCOLORS)
            for k in (kf, kb):
                pal_frames[k] += 1
                if k not in pal_by_key:
                    pal_by_key[k] = row
                    pal_first[k] = f"{s.path.name} frame {s.frames[i]['frame']}"
            t = board.fg_tilemap(fg[i - lat])
            fg_entries.extend({(int(t["code"][j]), int(t["color"][j]), kf) for j in fg_vis})
            w = sc[i - lat].astype(int)
            b_vis = tm.visible_indices_bg(w[0] + 256 * w[1], w[2] + 256 * w[3])
            t = board.bg_tilemap(bg[i - lat])
            bg_entries.extend({(int(t["code"][j]), int(t["color"][j]), kb) for j in b_vis})
        info.append({"sessione": s.path.name, "frame": s.nframes})
    if chars is None:
        raise SystemExit("nessuna sessione utilizzabile")

    # versioni di palette attive per poco tempo in totale = dissolvenze/transizioni (es. sfumatura al nero): escluse
    stable = {k for k, n in pal_frames.items() if n >= args.min_palette_frames}
    fg_usage = {k: v for k, v in tm.collect(fg_entries, args.min_frames).items() if k[2] in stable}
    bg_usage = {k: v for k, v in tm.collect(bg_entries, args.min_frames).items() if k[2] in stable}
    print(f"versioni di palette: {len(pal_frames)} totali, {len(stable)} stabili (>= {args.min_palette_frames} frame)")
    from .layout import render_sheet
    csheet, cvar, cstats, cpn = tm.build_sheets(chars, fg_usage, pal_by_key, board.CHAR_PEN_BASE, board.CHAR_GRAN,
                                               32, board.CHAR_TRANSPARENT, "Chars (text 8x8)", args.scale)
    tsheet, tvar, tstats, tpn = tm.build_sheets(tiles, bg_usage, pal_by_key, board.TILE_PEN_BASE, board.TILE_GRAN,
                                               16, None, "Tiles (backgrounds 16x16)", args.scale)
    render_sheet(csheet).save(out / "sheet_chars.png", optimize=True)
    render_sheet(tsheet).save(out / "sheet_tiles.png", optimize=True)
    if cvar is not None:
        render_sheet(cvar).save(out / "sheet_chars_variants.png", optimize=True)
    if tvar is not None:
        render_sheet(tvar).save(out / "sheet_tiles_variants.png", optimize=True)
    report = {"sessioni": info, "chars": cstats, "tiles": tstats,
              "palette_sfondo_distinte": len({k for (_, _, k) in bg_usage}),
              "palette_testi_distinte": len({k for (_, _, k) in fg_usage}),
              "versioni_palette_tiles": {f"P{n}": pal_first[k] for k, n in tpn.items()},
              "versioni_palette_chars": {f"P{n}": pal_first[k] for k, n in cpn.items()}}
    (out / "tilemaps_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"chars: {cstats}")
    print(f"tiles: {tstats}")
    print(f"palette sfondo distinte: {report['palette_sfondo_distinte']}, testi: {report['palette_testi_distinte']}")
    print(f"output in {out}")


# ------------------------------------------------------------------ bublbobl (oggetti composti da caratteri 8x8)
def cmd_bublbobl(args) -> None:
    import hashlib
    from collections import defaultdict
    from .boards import bublbobl as bb
    from .layout import HIGHLIGHT, Cell, Panel, Sheet, gray_pens, render_sheet
    out = out_dir(args)
    chars = prom = None
    usage = Counter()              # (code, color, palkey) -> celle osservate (frame unici)
    pens_by_key = {}
    first_key = {}
    info = []
    for p in args.sessions:
        s = Session.load(p)
        if chars is None:
            chars = gfx.decode(s.region(bb.GFX_REGION), bb.CHAR_LAYOUT)
            prom = s.region(bb.PROM_REGION)
        om, vr = s.share_frames(bb.OBJECTRAM), s.share_frames(bb.VIDEORAM)
        seen_frames = set()
        object_cache = {}
        pen_keys = {}              # (palette index in this session, color) -> pens hash
        n_unique = 0
        for i in range(bb.LATENCY, s.nframes):
            j = i - bb.LATENCY
            pal = s.palettes[s.frames[i]["pal"]]
            h = hashlib.sha1(om[j].tobytes() + vr[j].tobytes() + pal.tobytes()).digest()
            if h in seen_frames:
                continue
            seen_frames.add(h)
            n_unique += 1
            pal_index = s.frames[i]["pal"]
            for code, color in bb.code_colors(om[j], vr[j], prom, object_cache):
                k = pen_keys.get((pal_index, color))
                if k is None:
                    pens = pal[color * bb.GRAN: color * bb.GRAN + bb.GRAN]
                    k = hashlib.sha1(pens.tobytes()).hexdigest()[:12]
                    pen_keys[(pal_index, color)] = k
                    if k not in pens_by_key:
                        pens_by_key[k] = pens.copy()
                        first_key[k] = f"{s.path.name} frame {s.frames[i]['frame']}"
                usage[(code, color, k)] += 1
        info.append({"session": s.path.name, "frames": s.nframes, "unique_frames": n_unique})
        print(f"{s.path.name}: {s.nframes} frame, {n_unique} unici")

    nonempty = (chars != bb.TRANSPARENT).any(axis=(1, 2))
    by_code = defaultdict(list)
    for (code, color, k), n in usage.items():
        by_code[code].append((n, color, k))
    for v in by_code.values():
        v.sort(reverse=True)
    gray = gray_pens(16)
    knum = {k: i + 1 for i, k in enumerate(pens_by_key)}

    nquads = len(chars) // bb.QUAD
    last = max(q for q in range(nquads) if nonempty[q * 4:q * 4 + 4].any()) + 1
    cols = args.cols
    cells, unknown_q = [], 0
    for q in range(last):
        parts, any_draw = [], False
        for code in range(q * 4, q * 4 + 4):
            if not nonempty[code]:
                parts.append(None)
            elif code in by_code:
                _, color, k = by_code[code][0]
                parts.append((code, pens_by_key[k])); any_draw = True
            else:
                parts.append((code, gray)); any_draw = True
        unknown = any_draw and any(c not in by_code for c in range(q * 4, q * 4 + 4) if nonempty[c])
        unknown_q += bool(unknown)
        cells.append(Cell(bb.quad_image(chars, parts) if any_draw else None, border=HIGHLIGHT if unknown else None))
    rows = (last + cols - 1) // cols
    render_sheet(Sheet([Panel(cells, cols, 16, 16, title=f"Bubble Bobble graphics: {last} groups of 4 chars (8x8), ROM order",
                              col_labels=[f"{4 * i:X}" for i in range(cols)],
                              row_labels=[f"{r * cols * 4:04X}" for r in range(rows)])],
                       legend=["Each cell = 4 consecutive 8x8 chars (code, code+1 / code+2, code+3) assembled as 16x16, "
                               "the way the game builds its 16x16 objects.",
                               LEGEND_BUBLBOBL_LINE2,
                               "Walls, platforms and text use the same chars (8x8 each), so they appear here in groups of 4."],
                       scale=args.scale)).save(out / "sheet_chars_grouped.png", optimize=True)

    # varianti per gruppo: ogni combinazione (colore, versione palette) osservata su un char del gruppo,
    # applicata a tutto il gruppo; solo immagini distinte e non completamente nere.
    vrows, vlabels = [], []
    for q in range(last):
        combos = []
        for code in range(q * 4, q * 4 + 4):
            for _, color, k in by_code.get(code, []):
                if (color, k) not in combos:
                    combos.append((color, k))
        imgs, seen = [], set()
        for color, k in combos:
            parts = [(c, pens_by_key[k]) if nonempty[c] else None for c in range(q * 4, q * 4 + 4)]
            im = bb.quad_image(chars, parts)
            opaque = (im >> 24) != 0
            if opaque.any() and not (im[opaque] & 0xFFFFFF).any():
                continue
            hb = im.tobytes()
            if hb in seen:
                continue
            seen.add(hb)
            imgs.append((im, color, k))
        if len(imgs) > 1:
            vrows.append(imgs)
            vlabels.append(f"{q * 4:04X}")
    if vrows:
        vcols = min(16, max(len(r) for r in vrows))
        vcells, labels = [], []
        for lab, r in zip(vlabels, vrows):
            for start in range(0, len(r), vcols):
                chunk = r[start:start + vcols]
                labels.append(lab if start == 0 else lab + "+")
                for j, (im, color, k) in enumerate(chunk):
                    vcells.append(Cell(im, caption=f"{'*' if start + j == 0 else ''}c{color:X} P{knum[k]}"))
                vcells.extend(Cell(None) for _ in range(vcols - len(chunk)))
        render_sheet(Sheet([Panel(vcells, vcols, 16, 16, title="Bubble Bobble: observed colour variants per group",
                                  col_labels=["main"] + [f"var{i}" for i in range(1, vcols)], row_labels=labels)],
                           legend=["One row per group of 4 chars (first code on the left); first cell (*) = version in the main sheet.",
                                   "Caption cN = colour N (char attribute), PN = palette version N (colours change between rounds)."],
                           scale=args.scale)).save(out / "sheet_chars_grouped_variants.png", optimize=True)

    n_nonempty = int(nonempty.sum())
    seen_chars = sum(1 for c in by_code if nonempty[c])
    report = {"sessions": info, "chars_total": len(chars), "chars_nonempty": n_nonempty, "chars_seen": seen_chars,
              "coverage_pct": round(100 * seen_chars / n_nonempty, 1), "groups_shown": last,
              "groups_with_unknown_chars": unknown_q, "groups_with_variants": len(vrows),
              "palette_versions": {f"P{n}": first_key[k] for k, n in knum.items()},
              "chars": {f"0x{int(c):04x}": [{"color": int(col), "palette": f"P{knum[k]}", "count": int(n)} for n, col, k in v]
                        for c, v in sorted(by_code.items())}}
    (out / "bublbobl_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"chars non vuoti {n_nonempty}, visti {seen_chars} ({report['coverage_pct']}%), gruppi {last}, "
          f"gruppi con varianti {len(vrows)}")
    print(f"output in {out}")


def cmd_audio(args) -> None:
    from .audio import process
    rep = process(Path(args.raw), Path(args.out))
    for name, info in rep["tracks"].items():
        print(f"{name:45s} {info}")
    print(tr("common gain {gain}; output in {folder}").format(gain=rep['gain'], folder=args.out))


def cmd_konami88(args) -> None:
    from .boards import konami88 as board
    from .layout import Cell, HIGHLIGHT, Panel, Sheet, gray_pens, render_sheet, tile_image

    session = Session.load(args.session)
    if session.manifest.get("setname") != "88games":
        raise SystemExit(f"{args.session}: sessione non valida per 88games")
    missing = [tag for tag in (board.TILE_RAM_READ, board.ZOOM_RAM_READ, board.SPRITE_RAM_READ)
               if not any(r["tag"] == tag for r in session.manifest.get("frame_reads", []))]
    if missing:
        raise SystemExit(f"{args.session}: mancano le letture runtime {', '.join(missing)}; ricattura con spritegrab aggiornato")

    regions = {
        "tiles": gfx.decode(session.region(board.TILE_REGION), board.TILE_LAYOUT),
        "sprites": gfx.decode(session.region(board.SPRITE_REGION), board.SPRITE_LAYOUT),
        "zoom": gfx.decode(session.region(board.ZOOM_REGION), board.ZOOM_LAYOUT),
    }
    tile_ram = session.read_frames(board.TILE_RAM_READ)
    zoom_ram = session.read_frames(board.ZOOM_RAM_READ)
    sprite_ram = session.read_frames(board.SPRITE_RAM_READ)
    step = args.sample_every
    palette_frames = Counter()
    uses = {
        "sprites": Counter(),
        "tile_fix": Counter(),
        "tile_a": Counter(),
        "tile_b": Counter(),
        "zoom": Counter(),
    }

    def add_arrays(counter: Counter, codes: np.ndarray, colors: np.ndarray, palette_id: int) -> None:
        pairs = np.stack((codes.reshape(-1), colors.reshape(-1)), axis=1)
        unique, counts = np.unique(pairs, axis=0, return_counts=True)
        for (code, color), count in zip(unique, counts):
            counter[(int(code), int(color), palette_id)] += int(count)

    print(f"Analisi di {session.nframes} frame, campionamento ogni {step} frame")
    for frame_index in range(0, min(session.nframes, len(tile_ram), len(sprite_ram), len(zoom_ram)), step):
        palette_id = int(session.frames[frame_index]["pal"])
        if palette_id < 0 or palette_id >= len(session.palettes):
            continue
        palette_frames[palette_id] += 1
        for layer, key in enumerate(("tile_fix", "tile_a", "tile_b")):
            codes, colors = board.decode_tile_ram(tile_ram[frame_index], layer)
            add_arrays(uses[key], codes, colors, palette_id)
        for code, color in board.sprite_codes_and_color(sprite_ram[frame_index]):
            uses["sprites"][(code % len(regions["sprites"]), color, palette_id)] += 1
        codes, colors = board.decode_zoom_ram(zoom_ram[frame_index])
        add_arrays(uses["zoom"], codes, colors, palette_id)

    if not palette_frames:
        raise SystemExit(f"{args.session}: nessuna palette valida trovata")
    default_palette = palette_frames.most_common(1)[0][0]
    output = out_dir(args)
    gray = gray_pens(16)

    definitions = (
        ("sprites", "K051960 sprites (16x16, ROM order)", 16, 64, board.SPRITE_COLOR_BASE),
        ("tile_fix", "K052109 FIX layer characters (8x8, ROM order)", 8, 64, board.TILE_COLOR_BASES[0]),
        ("tile_a", "K052109 layer A characters (8x8, ROM order)", 8, 64, board.TILE_COLOR_BASES[1]),
        ("tile_b", "K052109 layer B characters (8x8, ROM order)", 8, 64, board.TILE_COLOR_BASES[2]),
        ("zoom", "K051316 zoom tiles (16x16, ROM order)", 16, 32, board.ZOOM_COLOR_BASE),
    )
    report_assets = {}
    for key, title, size, cols, color_base in definitions:
        usage_by_code: dict[int, Counter] = {}
        for (code, color, palette_id), count in uses[key].items():
            usage_by_code.setdefault(code, Counter())[(color, palette_id)] += count

        decoded = regions["sprites" if key == "sprites" else "zoom" if key == "zoom" else "tiles"]
        cells = []
        seen_codes = 0
        multi_color_codes = 0
        for code, pixels in enumerate(decoded):
            if not (pixels != board.TRANSPARENT).any():
                cells.append(Cell(None))
                continue
            options = usage_by_code.get(code)
            if options:
                color, palette_id = options.most_common(1)[0][0]
                palette = session.palettes[palette_id]
                seen_codes += 1
                multi_color_codes += len(options) > 1
                pens = palette[color * board.COLOR_GRANULARITY:(color + 1) * board.COLOR_GRANULARITY]
                cells.append(Cell(tile_image(pixels, pens, board.TRANSPARENT)))
            else:
                pens = gray
                cells.append(Cell(tile_image(pixels, pens, board.TRANSPARENT), border=HIGHLIGHT))

        rows = (len(cells) + cols - 1) // cols
        row_labels = [f"{row * cols:04X}" for row in range(rows)]
        panel = Panel(cells, cols, size, size, title=title,
                      row_labels=row_labels)
        sheet = Sheet([panel], legend=[
            f"Colours are taken from captured video RAM and MAME palette (sampled every {step} frames).",
            "Red frame = non-empty ROM graphics not observed in the captured session; shown in grayscale.",
        ], scale=args.scale)
        filename = f"sheet_88games_{key}.png"
        render_sheet(sheet).save(output / filename, optimize=True)
        report_assets[key] = {
            "region": board.SPRITE_REGION if key == "sprites" else
                      board.ZOOM_REGION if key == "zoom" else board.TILE_REGION,
            "elements": len(decoded),
            "nonempty": int((decoded != board.TRANSPARENT).any(axis=(1, 2)).sum()),
            "observed": seen_codes,
            "observed_with_multiple_colour_versions": multi_color_codes,
            "palette_group_base": color_base,
            "palette_usage": {
                f"0x{code:04X}": [
                    {"group": color, "palette_id": palette_id, "samples": count}
                    for (color, palette_id), count in options.most_common()
                ]
                for code, options in sorted(usage_by_code.items())
            },
            "file": filename,
        }
        print(f"{filename}: {seen_codes}/{report_assets[key]['nonempty']} elementi con colore osservato")

    report = {
        "setname": "88games",
        "mame_version": session.manifest.get("mame_version"),
        "session": session.path.name,
        "frames": session.nframes,
        "sample_every": step,
        "palette_entries": int(session.manifest.get("palette_entries", 0)),
        "palette_versions_sampled": len(palette_frames),
        "palette_groups": {
            "k051960_sprites": [board.SPRITE_COLOR_BASE, board.SPRITE_COLOR_BASE + 15],
            "k052109_layers": list(board.TILE_COLOR_BASES),
            "k051316_zoom": [board.ZOOM_COLOR_BASE, board.ZOOM_COLOR_BASE + 15],
        },
        "assets": report_assets,
    }
    (output / "88games_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"output in {output}")


def cmd_cps2(args) -> None:
    from .boards import capcom_cps2 as board
    from .layout import Cell, HIGHLIGHT, Panel, Sheet, gray_pens, render_sheet, tile_image

    if args.sample_every < 1:
        raise SystemExit(tr("--sample-every must be greater than zero"))

    LEVEL_NAMES.clear()
    for item in args.level_name or []:
        number, _, name = item.partition("=")
        if not number.strip().isdigit() or not re.fullmatch(r"[A-Za-z0-9_-]+", name.strip()):
            raise SystemExit(tr("invalid --level-name: {value!r} (expected N=name, e.g. 8=tutorial)").format(value=item))
        LEVEL_NAMES[int(number)] = name.strip()
    sessions = load_cps2_sessions(args.sessions)
    session = sessions[0]
    graphics = session.region(board.GFX_REGION)
    decoded = gfx.decode(graphics, board.SPRITE_LAYOUT)
    nonempty = np.any(decoded != board.TRANSPARENT, axis=(1, 2))
    palettes, palette_maps, palette_origins = merge_session_palettes(sessions)
    palette_width = palettes.shape[1] if palettes.size else 0
    from . import cps2_tilemaps

    palette_frames = palette_frame_counts(sessions, palette_maps)
    if args.min_palette_frames < 0:
        raise SystemExit(tr("--min-palette-frames cannot be negative"))
    stable_palettes = (
        {palette_id for palette_id, frames in palette_frames.items() if frames >= args.min_palette_frames}
        if args.min_palette_frames
        else None
    )

    observed_groups: dict[int, set[int]] = {}
    palette_options: dict[int, Counter[tuple[int, int]]] = {}
    sprite_patterns = {}
    sprite_palette_options: dict[tuple, Counter[tuple[int, int]]] = {}
    sprite_usage: Counter[tuple] = Counter()
    pattern_levels: dict[tuple, int] = {}  # lowest level in which each pattern was seen
    level_maps = [with_tour_attract(current, session_levels(current, args.level_read)) for current in sessions]
    if any(levels is not None and tour_start_frame(current) is not None
           for current, levels in zip(sessions, level_maps)):
        LEVEL_NAMES.setdefault(ATTRACT_LEVEL_NUMBER, "attract")
    session_records = []
    for current, palette_map, levels in zip(sessions, palette_maps, level_maps):
        object_rams = [current.share_frames(tag) for tag in board.OBJECT_RAM_SHARES]
        output_frames = current.share_frames(":output") if current.has_share(":output") else None
        try:
            bank_watch = current.watch(*board.OBJECT_RAM_BANK_WATCH)
        except KeyError:
            bank_watch = None
        available_frames = [current.nframes, *(len(ram) for ram in object_rams)]
        if output_frames is not None:
            available_frames.append(len(output_frames))
        if bank_watch is not None:
            available_frames.append(len(bank_watch))
        frame_count = min(available_frames)
        if frame_count == 0:
            raise SystemExit(tr("{session}: the session contains no object RAM frames").format(session=current.path))

        active_bank_samples: Counter[int] = Counter()
        sparse = next((ram for ram in object_rams if isinstance(ram, SparseShareFrames)), None)
        if sparse is not None:
            # object RAM saved every N frames: sample the saved frames, about every --sample-every frames
            step = max(1, args.sample_every // sparse.every)
            sampled_frames = [index for index in sparse.frame_indexes() if index < frame_count][::step]
        else:
            sampled_frames = range(0, frame_count, args.sample_every)
        from .progress import ProgressReporter

        frames_progress = ProgressReporter(len(sampled_frames),
                                           tr("Analysis {session}: frames").format(session=current.path.name))
        for frame_index in sampled_frames:
            frames_progress.advance()
            frame_level = (
                int(levels[frame_index]) if levels is not None and frame_index < len(levels) else None
            )
            local_palette = int(current.frames[frame_index].get("pal", -1))
            palette_id = palette_map.get(local_palette, -1)
            output_registers = output_frames[frame_index] if output_frames is not None else None
            frame_seen = set()
            if bank_watch is None:
                banks_to_scan = range(len(object_rams))
            else:
                bank_value = board.decode_object_ram_bank(bank_watch[frame_index])
                banks_to_scan = (bank_value,)
                active_bank_samples[bank_value] += 1
            for bank_index in banks_to_scan:
                ram_frames = object_rams[bank_index]
                if not share_has_frame(ram_frames, frame_index):
                    continue
                sprites = board.iter_sprite_objects(
                    ram_frames[frame_index],
                    output_registers,
                )
                for sprite in sprites:
                    codes = tuple(code % len(decoded) for code in sprite.tile_codes)
                    palette_base = sprite.color_group * board.COLOR_GRANULARITY
                    has_palette = (
                        palette_id >= 0
                        and palette_base + board.COLOR_GRANULARITY <= palette_width
                    )
                    for code in codes:
                        if nonempty[code]:
                            observed_groups.setdefault(code, set()).add(sprite.color_group)
                            if has_palette:
                                options = palette_options.setdefault(code, Counter())
                                options[(sprite.color_group, palette_id)] += 1

                    if not any(nonempty[code] for code in codes):
                        continue
                    pattern = (
                        sprite.width,
                        sprite.height,
                        codes,
                        sprite.flip_x,
                        sprite.flip_y,
                    )
                    sprite_patterns.setdefault(pattern, (sprite, codes))
                    if frame_level is not None and frame_level < pattern_levels.get(pattern, frame_level + 1):
                        pattern_levels[pattern] = frame_level
                    palette_key = palette_id if has_palette else -1
                    observation = (
                        pattern,
                        sprite.color_group,
                        palette_key,
                        sprite.x,
                        sprite.y,
                        sprite.priority,
                    )
                    if observation in frame_seen:
                        continue
                    frame_seen.add(observation)
                    sprite_usage[pattern] += 1
                    if has_palette:
                        options = sprite_palette_options.setdefault(pattern, Counter())
                        options[(sprite.color_group, palette_id)] += 1

        session_records.append(
            {
                "session": current.path.name,
                "frames": current.nframes,
                "sampled_frames": len(sampled_frames),
                "object_ram_bank_status": (
                    "captured_from_bank_register_writes"
                    if bank_watch is not None
                    else "unavailable_both_banks_scanned"
                ),
                "active_object_ram_bank_samples": (
                    {
                        board.OBJECT_RAM_SHARES[bank]: samples
                        for bank, samples in sorted(active_bank_samples.items())
                    }
                    if bank_watch is not None
                    else None
                ),
                "output_registers_captured": output_frames is not None,
                "level_read": levels is not None,
            }
        )

    output = cps2_out_dir(args, sessions)
    remove_cps2_published_sheets(output)
    gray = gray_pens(16)
    page_size = 4096
    cols = 64
    sheet_files = []
    rom_sheets = []
    total_nonempty = int(nonempty.sum())
    total_observed = sum(1 for code in observed_groups if nonempty[code])
    total_frames = sum(record["frames"] for record in session_records)
    for page_start in range(0, len(decoded), page_size):
        page_end = min(page_start + page_size, len(decoded))
        page_nonempty = nonempty[page_start:page_end]
        if not page_nonempty.any():
            continue
        page_observed = sum(1 for code in range(page_start, page_end) if nonempty[code] and code in observed_groups)
        cells = []
        for code in range(page_start, page_end):
            pixels = decoded[code]
            if not nonempty[code]:
                cells.append(Cell(None))
                continue
            options = palette_options.get(code)
            if options:
                ranked = cps2_tilemaps.prefer_stable_palettes(
                    options.most_common(), stable_palettes, palette_of=lambda item: item[0][1]
                )
                color_group, palette_id = ranked[0][0]
                base = color_group * board.COLOR_GRANULARITY
                pens = palettes[palette_id][base:base + board.COLOR_GRANULARITY]
            else:
                pens = gray
            border = None if options else HIGHLIGHT
            cells.append(Cell(tile_image(pixels, pens, board.TRANSPARENT), border=border))

        rows = (len(cells) + cols - 1) // cols
        row_labels = [f"0x{page_start + row * cols:05X}" for row in range(rows)]
        panel = Panel(
            cells,
            cols,
            16,
            16,
            title=(
                f"{str(session.manifest.get('setname') or '').upper()} sprite ROM tiles 16x16 "
                f"0x{page_start:05X}-0x{page_end - 1:05X}: {page_observed}/{int(page_nonempty.sum())} observed"
            ),
            row_labels=row_labels,
        )
        filename = f"sheet_sprites_rom_{page_start // page_size:03d}.png"
        render_sheet(
            Sheet(
                [panel],
                legend=[
                    "Every non-empty 16x16 tile of the graphics ROM, ROM order (code = row + column, hex). "
                    "Colour = most frequent observed group and palette.",
                    f"RED frame + grey = never seen in a sprite in the captured sessions. Whole ROM: "
                    f"{total_observed}/{total_nonempty} observed ({100 * total_observed / max(total_nonempty, 1):.1f}%). "
                    "The ROM is shared with the scroll layers, so not every tile here is a sprite.",
                ],
                scale=args.scale,
            )
        ).save(output / filename, optimize=True)
        sheet_files.append(filename)
        rom_sheets.append(filename)

    def render_object(codes, width, height, flip_x, flip_y, color_group, palette_id):
        if palette_id < 0:
            pens = gray
        else:
            base = color_group * board.COLOR_GRANULARITY
            pens = palettes[palette_id][base:base + board.COLOR_GRANULARITY]
        image = np.zeros((height * 16, width * 16), dtype=np.uint32)
        for index, code in enumerate(codes):
            pixels = decoded[code]
            if flip_x:
                pixels = np.fliplr(pixels)
            if flip_y:
                pixels = np.flipud(pixels)
            tile = tile_image(pixels, pens, board.TRANSPARENT)
            tile_y, tile_x = divmod(index, width)
            image[tile_y * 16:(tile_y + 1) * 16, tile_x * 16:(tile_x + 1) * 16] = tile
        return image

    pattern_records = []
    for pattern in sorted(sprite_patterns):
        sprite, codes = sprite_patterns[pattern]
        options = sprite_palette_options.get(pattern)
        if options:
            candidates = sorted(
                cps2_tilemaps.prefer_stable_palettes(
                    options.items(), stable_palettes, palette_of=lambda item: item[0][1]
                ),
                key=lambda item: (-item[1], item[0][0], item[0][1]),
            )
        else:
            candidates = [((sprite.color_group, -1), 1)]

        visual_variants = {}
        for (color_group, palette_index), samples in candidates:
            image = render_object(
                codes,
                sprite.width,
                sprite.height,
                sprite.flip_x,
                sprite.flip_y,
                color_group,
                palette_index,
            )
            digest = hashlib.sha256(image.tobytes()).digest()
            variant = visual_variants.get(digest)
            if variant is None:
                variant = {
                    "image": image,
                    "samples": 0,
                    "color_groups": set(),
                    "palette_ids": set(),
                }
                visual_variants[digest] = variant
            variant["samples"] += samples
            variant["color_groups"].add(color_group)
            variant["palette_ids"].add(palette_index)

        variants = sorted(
            visual_variants.values(),
            key=lambda variant: (
                -variant["samples"],
                min(variant["color_groups"]),
                min(variant["palette_ids"]),
            ),
        )
        pattern_records.append(
            {
                "pattern": pattern,
                "sprite": sprite,
                "codes": codes,
                "variants": variants,
                "samples": sprite_usage[pattern],
            }
        )

    grouped_sheets = []
    variant_sheets = []
    level_report = None
    game_label = str(session.manifest.get("setname") or session.path.name).upper()
    by_level_enabled = bool(args.level_read) and any(levels is not None for levels in level_maps)
    if pattern_records:
        cols = 8
        coverage = (
            f"NOT the complete sprite set: only patterns seen in {total_frames} captured frames. "
            f"ROM tiles seen: {total_observed}/{total_nonempty} "
            f"({100 * total_observed / max(total_nonempty, 1):.1f}%); unseen ones: sheet_sprites_rom_NNN.png in work."
        )
        if by_level_enabled:
            groups: dict[int | None, list] = {}
            for record in pattern_records:
                groups.setdefault(pattern_levels.get(record["pattern"]), []).append(record)
            ordered = sorted(groups, key=lambda level: (level is None, level or 0))
            level_report = {}
        else:
            groups = {None: pattern_records}
            ordered = [None]
        for level in ordered:
            records = groups[level]
            if by_level_enabled:
                label = level_label(level)
                (output / label).mkdir(exist_ok=True)
                grouped_name = f"{label}/sheet_sprites.png"
                variant_name = f"{label}/sheet_sprites_variants.png"
                title = f"{game_label} {level_title(level)}"
            else:
                grouped_name, variant_name, title = "sheet_sprites_grouped.png", CPS2_VARIANT_SHEET, game_label
            written = save_sheet_pages(
                cps2_grouped_sheet(records, cols, title, args.scale, coverage, Path(variant_name).name),
                output,
                grouped_name,
            )
            grouped_sheets.extend(written)
            sheet_files.extend(written)
            files = list(written)
            variant_sheet = cps2_variant_sheet(records, cols, title, args.scale, Path(grouped_name).name)
            if variant_sheet is not None:
                written = save_sheet_pages(variant_sheet, output, variant_name)
                variant_sheets.extend(written)
                sheet_files.extend(written)
                files.extend(written)
            if level_report is not None:
                level_report[level_label(level)] = {
                    "level": level,
                    "patterns": len(records),
                    "patterns_with_palette_variants": sum(len(record["variants"]) > 1 for record in records),
                    "sheets": files,
                }

    tilemap_sheets = []
    tilemap_report = {"status": "no_gfxram_samples", "samples": 0, "layers": {}}
    if any(cps2_tilemaps.session_has_tilemap_samples(current) for current in sessions):
        tile_graphics = board.Cps2TileGraphics(
            scroll1=gfx.decode(graphics, board.SCROLL1_LAYOUT),
            scroll1_right=gfx.decode(graphics, board.SCROLL1_RIGHT_LAYOUT),
            scroll2=decoded,
            scroll3=gfx.decode(graphics, board.SCROLL3_LAYOUT),
        )
        usage = cps2_tilemaps.collect_tilemap_usage(sessions, palette_maps, tile_graphics, level_maps)
        tilemap_report = {
            "status": "sampled",
            "samples": usage.samples,
            "lag_frames": board.TILEMAP_LAG_FRAMES,
            "layers": {},
        }
        for layer in board.TILEMAP_LAYERS:
            name = cps2_tilemaps.LAYER_NAMES[layer]
            if by_level_enabled:
                element_levels = usage.levels[layer]
                observed_elements = {element for element, _, _ in usage.counts[layer]}
                groups = {}
                for element in observed_elements:
                    groups.setdefault(element_levels.get(element), set()).add(element)
                parts = [
                    (level_label(level), f"{game_label} {level_title(level)}",
                     groups[level])
                    for level in sorted(groups, key=lambda level: (level is None, level or 0))
                ] or [(None, game_label, None)]
            else:
                parts = [(None, game_label, None)]
            totals = None
            layer_report = {}
            files = []
            for label, title, selected in parts:
                main_sheet, layer_variants, stats = cps2_tilemaps.build_layer_sheets(
                    tile_graphics, layer, usage.counts[layer], palettes, title, args.scale, stable_palettes, selected
                )
                folder = f"{label}/" if label else ""
                if label:
                    (output / label).mkdir(exist_ok=True)
                part_files = []
                if main_sheet is not None:
                    part_files.extend(save_sheet_pages(main_sheet, output, f"{folder}sheet_{name}.png"))
                if layer_variants is not None:
                    part_files.extend(save_sheet_pages(layer_variants, output, f"{folder}sheet_{name}_variants.png"))
                files.extend(part_files)
                if label:
                    layer_report[label] = {**stats, "sheets": part_files}
                    totals = totals or {key: 0 for key in stats}
                    for key in ("elements_observed", "elements_with_variants", "elements_shown_nonempty",
                                "elements_unseen_in_blocks", "blocks_shown"):
                        totals[key] += stats[key]
                    totals["elements_addressable"] = stats["elements_addressable"]
                    totals["elements_seen_only_with_transient_palettes"] = stats[
                        "elements_seen_only_with_transient_palettes"
                    ]
                else:
                    totals = stats
            tilemap_sheets.extend(files)
            sheet_files.extend(files)
            tilemap_report["layers"][name] = {
                **(totals or {}),
                "sheets": files,
                **({"levels": layer_report} if by_level_enabled else {}),
            }

    scene_validation = None
    if args.validate:
        scene_validation = {}
        for current in sessions:
            if not cps2_tilemaps.session_has_tilemap_samples(current):
                scene_validation[current.path.name] = {"status": "unavailable", "reason": "no_gfxram_samples"}
                continue
            validation_dir = output / f"validation_{current.path.name}"
            try:
                result = run_cps2_layer_validation(
                    current,
                    validation_dir,
                    board.TILEMAP_LAG_FRAMES,
                    board.SPRITE_LAG_FRAMES,
                    decoded_graphics=tile_graphics,
                )
            except Cps2ValidationUnavailable as exc:
                scene_validation[current.path.name] = {"status": "unavailable", "reason": str(exc)}
                continue
            scene_validation[current.path.name] = {
                "status": "validated",
                "screenshots_validated": result["screenshots_validated"],
                "exact_rgb_matches": result["exact_rgb_matches"],
                "screen_pixels": result["screen_pixels"],
                "match_pct": result["match_pct"],
                "report": str(validation_dir / "cps2_layers_validation.json"),
            }
            print(
                f"{current.path.name}: scena CPS-2 {result['match_pct']}% su "
                f"{result['screenshots_validated']} screenshot"
            )

    report = {
        "setname": session.manifest.get("setname"),
        "mame_version": session.manifest.get("mame_version"),
        **({"session": session.path.name} if len(sessions) == 1 else {}),
        "sessions": session_records,
        "frames": sum(record["frames"] for record in session_records),
        "sample_every": args.sample_every,
        "sampled_frames": sum(record["sampled_frames"] for record in session_records),
        "palette_versions": len(palettes),
        "min_palette_frames": args.min_palette_frames,
        "stable_palette_versions": (
            sorted(f"P{palette_id}" for palette_id in stable_palettes) if stable_palettes is not None else None
        ),
        "palette_version_frames": {f"P{palette_id}": frames for palette_id, frames in sorted(palette_frames.items())},
        "palette_version_origins": {
            f"P{palette_id}": origin for palette_id, origin in enumerate(palette_origins)
        },
        "graphics_region": board.GFX_REGION,
        "graphics_bytes": int(graphics.size),
        "sprite_elements": int(len(decoded)),
        "nonempty_elements": int(nonempty.sum()),
        "observed_nonempty_elements": len(observed_groups),
        "observed_color_groups": {
            f"0x{code:05X}": sorted(groups)
            for code, groups in sorted(observed_groups.items())
        },
        "observed_palette_usage": {
            f"0x{code:05X}": [
                {"group": group, "palette_id": palette_id, "samples": samples}
                for (group, palette_id), samples in options.most_common()
            ]
            for code, options in sorted(palette_options.items())
        },
        "observed_object_patterns": len(pattern_records),
        "observed_object_samples": int(sum(sprite_usage.values())),
        "patterns_with_palette_variants": sum(
            len(record["variants"]) > 1 for record in pattern_records
        ),
        "observed_object_visual_variants": sum(
            len(record["variants"]) for record in pattern_records
        ),
        "object_ram_word_endianness": "big",
        "object_ram_banks": list(board.OBJECT_RAM_SHARES),
        "object_ram_bank_watch": [f"0x{address:06X}" for address in board.OBJECT_RAM_BANK_WATCH],
        "grouped_sheets": grouped_sheets,
        "variant_sheets": variant_sheets,
        "tilemap_sheets": tilemap_sheets,
        "level_read": args.level_read if by_level_enabled else None,
        "levels": level_report,
        "rom_sheets": rom_sheets,
        "rom_tile_coverage": {
            "observed": total_observed,
            "nonempty": total_nonempty,
            "pct": round(100 * total_observed / max(total_nonempty, 1), 1),
        },
        "tilemaps": tilemap_report,
        "scene_validation": scene_validation,
        "sheets": sheet_files,
        "palette_status": (
            "mapped_from_mame_gfxdecode"
            if palette_options
            else "no_valid_palette_samples"
        ),
    }
    (output / "cps2_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    published_sheets = publish_cps2_sheets(
        output,
        session,
        # ROM pages are diagnostic (raw ROM, shared with the scroll layers): they stay in the work folder only
        grouped_sheets + variant_sheets + tilemap_sheets + ["cps2_report.json"],
        cps2_publish_dir(args, session),
    )
    print(tr("CPS-2: {tiles} tiles and {patterns} object patterns rebuilt; {sheets} sheets generated").format(
        tiles=report['observed_nonempty_elements'], patterns=report['observed_object_patterns'], sheets=len(sheet_files)))
    print(tr("output in {folder}").format(folder=output))
    if grouped_sheets or variant_sheets:
        print(tr("grouped and variant sheets copied to {folder}").format(folder=published_sheets))


NEOGEO_REPORT = "neogeo_report.json"
NEOGEO_MODE_READ = "user_mode"


def remove_neogeo_published_sheets(directory: Path) -> None:
    """Delete the sheets an earlier `neogeo` run wrote (root and level folders; `work` is left alone)."""
    if not directory.is_dir():
        return
    for path in directory.glob("sheet_*.png"):
        path.unlink()
    for folder in directory.iterdir():
        if folder.is_dir() and folder.name != "work":
            for path in folder.glob("sheet_*.png"):
                path.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()


def cmd_neogeo(args) -> None:
    import time

    from .boards import snk_neogeo as ng
    from . import neogeo_sheets as sheets

    started = time.time()
    sessions = []
    for path in args.sessions:
        current = Session.load(path)
        missing = [tag for tag in ng.SESSION_ITEMS if not current.has_item(tag)]
        if missing:
            raise SystemExit(tr("{session}: Neo Geo data missing {items}; capture with the updated plugin").format(
                session=path, items=', '.join(missing)))
        sessions.append(current)
    setnames = {current.manifest.get("setname") for current in sessions}
    if len(setnames) != 1:
        raise SystemExit(tr("Sessions of different games: {names}").format(names=', '.join(sorted(map(str, setnames)))))
    setname = setnames.pop()
    for item in args.level_name or []:
        number, _, name = item.partition("=")
        if not number.isdigit() or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise SystemExit(tr("invalid --level-name: {value!r} (expected N=name, e.g. 8=tutorial)").format(value=item))
        LEVEL_NAMES[int(number)] = name
    graphics = ng.NeoGeoGraphics.from_regions(sessions[0].region)
    levels = [session_levels(current, args.level_read) for current in sessions]
    if args.level_read and all(level is None for level in levels):
        raise SystemExit(tr("No session contains the read {read!r}").format(read=args.level_read))
    # Neo Geo BIOS mode (plugin read "user_mode", captures from 2026-12-02): title / demo frames -> "attract"
    modes = [current.read_frames(NEOGEO_MODE_READ)[:, 0]
             if any(read.get("tag") == NEOGEO_MODE_READ for read in current.manifest.get("frame_reads", []))
             else None for current in sessions]
    if args.level_read and any(mode is not None for mode in modes):
        LEVEL_NAMES.setdefault(sheets.ATTRACT_LEVEL, "attract")
    collections, observed = sheets.collect(sessions, graphics, args.sample_every,
                                           levels if args.level_read else None,
                                           modes_by_session=modes if args.level_read else None)
    if args.level_read:
        sheets.keep_lowest_level(collections)
    contained = sum(sheets.drop_contained(collection.objects) for collection in collections.values())
    print(tr("Neo Geo: {count} partial objects absorbed by bigger objects").format(count=contained))
    output = Path(args.output_root or ROOT / "output") / str(setname) / "sprites"
    output.mkdir(parents=True, exist_ok=True)
    remove_neogeo_published_sheets(output)
    nonempty = int((~sheets.empty_tile_mask(graphics)).sum())
    coverage = f"Sprite ROM tiles observed: {len(observed)}/{nonempty} ({100 * len(observed) / max(nonempty, 1):.1f}%)."
    title = str(sessions[0].manifest.get("setname"))
    files, level_report = [], {}
    from .progress import ProgressReporter

    sheets_progress = ProgressReporter(len(collections), tr("Sheets: levels"), interval=0)
    for level in sorted(collections, key=sheets.level_order):
        sheets_progress.advance()
        collection = collections[level]
        folder = level_label(level) if args.level_read else ""
        if folder:
            (output / folder).mkdir(exist_ok=True)
        prefix = f"{folder}/" if folder else ""
        heading = f"{title} {level_title(level)}" if args.level_read else title
        for name, sheet in (sheets.objects_sheets(collection, graphics, heading, args.scale, [coverage])
                            + sheets.scenery_sheets(collection, graphics, heading, args.scale)):
            files += save_sheet_pages(sheet, output, f"{prefix}{name}")
        level_report[folder or "all"] = {
            "level": level, "frames": collection.frames, "objects": len(collection.objects),
            "objects_with_colour_variants": sum(len(r.colours) > 1 for r in collection.objects.values()),
            "scenery_columns": len(collection.scenery),
        }
    validation = {}
    if args.validate:
        for current in sessions:
            validation[current.path.name] = ng.validate_session(current, graphics)
            entry = validation[current.path.name]
            share = entry["exact_rgb_matches"] / max(entry["screen_pixels"], 1)
            print(tr("{session}: Neo Geo scene {percent}% over {shots} screenshots").format(
                session=current.path.name, percent=f"{100 * share:.2f}", shots=entry['screenshots_validated']))
    report = {
        "setname": setname,
        "sessions": [{"session": current.path.name, "frames": current.nframes} for current in sessions],
        "sample_every": args.sample_every,
        "observed_objects": sum(len(c.objects) for c in collections.values()),
        "objects_with_colour_variants": sum(
            sum(len(r.colours) > 1 for r in c.objects.values()) for c in collections.values()),
        "scenery_columns": sum(len(c.scenery) for c in collections.values()),
        "rom_tile_coverage": {"observed": len(observed), "nonempty": nonempty},
        "levels": level_report if args.level_read else {},
        "files": files,
        "scene_validation": validation,
        "elapsed_seconds": round(time.time() - started, 1),
    }
    (output / NEOGEO_REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(tr("Neo Geo: {objects} objects, {scenery} background columns, ROM tiles seen {observed}/{nonempty}; "
             "{files} sheets in {folder}").format(objects=report['observed_objects'], scenery=report['scenery_columns'],
                                                 observed=len(observed), nonempty=nonempty, files=len(files), folder=output))


def cmd_neogeo_validate(args) -> None:
    from .boards.snk_neogeo import NeoGeoGraphics, validate_session

    for path in args.sessions:
        session = Session.load(path)
        report = validate_session(session, None, args.limit, args.mismatches)
        share = report["exact_rgb_matches"] / report["screen_pixels"] if report["screen_pixels"] else 0.0
        print(
            f"{session.path.name}: {share:.4%} pixel identici su {report['screenshots_validated']} schermate "
            f"({report['exact_screenshots']} perfette, {report['screenshots_skipped_without_vram']} senza VRAM)"
        )
        for item in report["worst"]:
            print(f"  frame {item['frame']}: {item['match']:.4%}")
        (session.path / "neogeo_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def cmd_find_player(args) -> None:
    """Find the player's screen position in the work RAM (see pysg/player_probe.py)."""
    import subprocess as sp
    from datetime import datetime

    from . import game_flag, player_probe
    from .hardware_profiles import load_hardware_profiles, match_hardware_profiles, parse_mame_machine_xml

    mame = Path(args.mame)
    if not (mame / "mame.exe").is_file():
        raise SystemExit(tr("mame.exe not found in {folder}").format(folder=mame))
    family = machine_family(args.setname, mame, args.family)
    probe_cfg = (family or {}).get("probe") or {}
    player_cfg = probe_cfg.get("player")
    if not player_cfg or not probe_cfg.get("work_ram"):
        raise SystemExit(tr("Hardware family without data for the player probe"))
    try:
        config = player_probe.player_config(player_cfg, probe_cfg, args.player)
    except ValueError as exc:
        raise SystemExit(f"{args.setname}: {exc}")
    if args.moves:
        config["moves"] = args.moves
    if args.play_at:
        config["play_at"] = args.play_at
    ram_range = game_flag.parse_range(probe_cfg["work_ram"])
    suffix = "_p2" if args.player == 2 else ""
    out = ROOT / "sessions" / f"{args.setname}_player{suffix}_{datetime.now():%Y%m%d_%H%M%S}"
    print(tr("{setname}: MAME probe with known moves ({moves})").format(setname=args.setname, moves=config["moves"]))
    run = player_probe.probe(mame, args.rompath, args.setname, ram_range, config, out,
                             paths.APP_DIR / "mame_probe" / "find_player.lua", args.choice, args.shots,
                             players=str(args.player))
    xs = player_probe.x_candidates(run, int(probe_cfg.get("screen_width", player_probe.SCREEN_WIDTH)))
    ys = player_probe.y_candidates(run)
    pair = player_probe.best_pair(xs, ys)
    player_probe.write_report(out / "player.json", args.setname, run, xs, ys, pair)
    if pair is None:
        print(tr("{setname}: no x/y pair found ({xs} x candidates, {ys} y candidates; report {path})").format(
            setname=args.setname, xs=len(xs), ys=len(ys), path=out / "player.json"))
    else:
        print(tr("{setname}: player x {x}, y {y} (report {path})").format(
            setname=args.setname, x=pair[0]["address"], y=pair[1]["address"], path=out / "player.json"))
    if args.save:
        if pair is None:
            raise SystemExit(tr("{setname}: the player was not found; nothing saved").format(setname=args.setname))
        saved = game_data.save_player(args.setname, {"x": pair[0]["address"], "y": pair[1]["address"]},
                                      player=args.player)
        print(tr("Player addresses saved in {path}").format(path=saved))


def machine_family(setname: str, mame: Path, family_id: str | None = None) -> dict | None:
    """The hardware family of a set: the given id, else the one matching its MAME driver (-listxml)."""
    import subprocess as sp

    from .hardware_profiles import load_hardware_profiles, match_hardware_profiles, parse_mame_machine_xml

    hardware = load_hardware_profiles(game_data.HARDWARE_PROFILES_FILE)
    if family_id:
        return next((h for h in hardware if h["id"] == family_id), None)
    xml = sp.run([str(mame / "mame.exe"), "-listxml", setname], cwd=str(mame), capture_output=True,
                 text=True, errors="replace", timeout=120,
                 creationflags=getattr(sp, "CREATE_NO_WINDOW", 0)).stdout
    matches = match_hardware_profiles(parse_mame_machine_xml(xml, setname), hardware)
    return next((h for h in hardware if matches and h["id"] == matches[0]["id"]), None)


ANIMATION_KINDS = ("moves", "cycles", "part_cycles", "one_shots")


def session_ram(current):
    """(frames, base address) of the work RAM a stretch capture saved (plugin SG_RAM), or (None, None)."""
    for item in current.manifest.get("frame_items", []):
        if item["tag"] == "workram":
            match = re.match(r"bus 0x([0-9A-Fa-f]+)", str(item.get("name", "")))
            if match:
                return current.item_frames("workram"), int(match.group(1), 16)
    return None, None


def cmd_pick_player(args) -> None:
    """The player's x and y in RAM from a character clicked on one frame of a stretch capture (VRAM and work RAM
    at every frame): the entity under the click is followed and the RAM words that move with it are the
    candidates. Report in <session>/player_pick.json; --save writes local/<set>/player.json."""
    from .neogeo_animations import NeoGeoObjects
    from . import player_pick

    current = Session.load(Path(args.session))
    ram, base = session_ram(current)
    if ram is None:
        raise SystemExit(tr("{session}: no work RAM in the capture (capture a stretch of a game)").format(
            session=current.path))
    index = args.frame - 1                      # plugin frame number -> frame index
    frames = NeoGeoObjects(current).collect(label=tr("Following the character: frames"))
    report = player_pick.find_player(frames, ram, base, index, args.x, args.y)
    report["player"] = args.player
    (current.path / "player_pick.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    pair = report["pair"]
    if pair is None:
        reasons = {"nothing_there": tr("no character at that point"),
                   "short_track": tr("the character is on screen for too few frames"),
                   "no_pair": tr("no pair of RAM words follows the character")}
        raise SystemExit(tr("Player not found: {reason}").format(reason=reasons.get(report.get("error"), "?")))
    print(tr("Player {number}: x {x}, y {y} (followed for {frames} frames)").format(
        number=args.player, x=pair["x"]["address"], y=pair["y"]["address"], frames=report["track_frames"]))
    if args.save:
        setname = str(current.manifest.get("setname"))
        path = game_data.save_player(setname, {"x": pair["x"]["address"], "y": pair["y"]["address"]},
                                     player=args.player)
        print(tr("Saved in {path}").format(path=path))


def cmd_animations(args) -> None:
    """Animations from dense captures (VRAM at every frame): cycles, one-shot animations and, for a move probe
    session (frames.txt + ram.bin), the player's poses per move. See pysg/animations.py. Each session gets its own
    folder <root>/<set>/animations/<session>: running one session replaces only its own results."""
    import time

    from .boards import snk_neogeo as ng

    started = time.time()
    sessions = [Session.load(path) for path in args.sessions]
    for current in sessions:
        missing = [tag for tag in ng.SESSION_ITEMS if not current.has_item(tag)]
        if missing:
            raise SystemExit(tr("{session}: Neo Geo data missing {items}; capture with the updated plugin").format(
                session=current.path, items=', '.join(missing)))
        video = next((item for item in current.manifest.get("frame_items", []) if item["tag"] == "videoram"), {})
        if video.get("every", 1) != 1:
            raise SystemExit(tr("{session}: animations need the VRAM of every frame (capture with -ShareEvery 1)")
                             .format(session=current.path))
    totals = Counter()
    for current in sessions:
        output = Path(args.output_root or ROOT / "output") / str(current.manifest.get("setname")) / "animations"
        totals.update(session_animations(current, output / current.path.name, args))
        totals["sessions"] += 1
    print(tr("Animations: {moves} moves, {cycles} cycles, {parts} part cycles, {shots} one-shot animations in {folder} "
             "({seconds:.0f} s)").format(moves=totals["moves"], cycles=totals["cycles"], parts=totals["part_cycles"],
                                        shots=totals["one_shots"], folder=output if len(sessions) > 1
                                        else output / sessions[0].path.name, seconds=time.time() - started))


def session_animations(current, output: Path, args) -> Counter:
    """Animations of one dense session written to `output` (replaced): an animated PNG per animation, a strip
    sheet per kind, animations_report.json. Returns how many animations of each kind."""
    from . import animations as anim
    from .layout import Cell, Panel, Sheet
    from .neogeo_animations import NeoGeoObjects

    setname = str(current.manifest.get("setname"))
    objects = NeoGeoObjects(current)
    label = tr("Animations · {session}: frames").format(session=current.path.name)
    results = {kind: [] for kind in ANIMATION_KINDS}
    probe = current.path / "frames.txt"
    if probe.is_file() and (current.path / "ram.bin").is_file():
        # only the probe's frames: the "how to play" screens before them show the player still for seconds, and
        # a still column is taken for scenery
        first = int(probe.read_text().split(maxsplit=1)[0]) - 1
        results["moves"] = session_moves(current, objects.collect(first, label=label), args.player_x)
    else:
        results.update(anim.collect(objects.collect(label=label)))
    found: dict[str, dict] = {kind: {} for kind in ANIMATION_KINDS}
    for kind, items in results.items():
        limit = None if kind == "moves" else args.max
        for animation in items[:limit]:
            if kind != "moves" and (animation.count < args.min_count or len(animation.example) < 2):
                continue
            # same pictures = same animation (layouts may differ: other sprites, other palette numbers)
            images = [objects.render(item.pattern, index) for index, item in animation.example]
            key = hashlib.sha1(animation.name.encode() + b"".join(image.tobytes() + bytes(str(image.shape), "ascii")
                                                          for image in images)).hexdigest()
            if key in found[kind]:
                found[kind][key]["count"] += animation.count
                continue
            found[kind][key] = {"animation": animation, "images": images, "count": animation.count}
    print(tr("{session}: {moves} moves, {cycles} cycles, {parts} part cycles, {shots} one-shot animations")
          .format(session=current.path.name, moves=len(found["moves"]), cycles=len(found["cycles"]),
                  parts=len(found["part_cycles"]), shots=len(found["one_shots"])))
    if output.is_dir():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    report = {"setname": setname, "session": current.path.name, "fps": args.fps}
    counts = Counter()
    for kind in ANIMATION_KINDS:
        entries = list(found[kind].values())
        if kind != "moves":
            entries.sort(key=lambda entry: (-len(set(entry["animation"].patterns)), -entry["count"]))
        report[kind] = []
        counts[kind] = len(entries)
        cells, labels = [], []
        columns = min(16, max([len(entry["images"]) for entry in entries] + [1]))
        for number, entry in enumerate(entries, 1):
            animation = entry["animation"]
            name = f"{number:03d}_{animation.name}" if animation.name else f"{number:03d}"
            name = re.sub(r"[^A-Za-z0-9_+-]", "", name.replace("*", "_rapid").replace("!", "_once"))
            images = entry["images"]
            durations = animation.durations[:len(images)]
            offsets = [(-image.shape[1] // 2, -image.shape[0]) for image in images]   # feet on a common point
            anim.save_apng(output / kind / f"{name}.png", images, durations, offsets, args.fps, args.scale)
            report[kind].append({"file": f"{kind}/{name}.png", "move": animation.name or None,
                                 "poses": len(images), "durations": list(durations), "count": entry["count"]})
            for first in range(0, len(images), columns):
                row = [Cell(image, caption=f"{duration}f")
                       for image, duration in zip(images[first:first + columns], durations[first:first + columns])]
                cells += row + [Cell(None)] * (columns - len(row))
                labels.append(name if first == 0 else "+")
        if cells:
            sheet = Sheet([Panel(cells, columns, 0, 0, title=f"{setname.upper()} {kind.replace('_', ' ').upper()}",
                                 col_labels=[str(c + 1) for c in range(columns)], row_labels=labels,
                                 variable_cells=True)],
                          legend=[f"{len(entries)} animations; captions = duration in frames ({args.fps:g} per second).",
                                  "Animated PNGs of each row in the folder of the same name."], scale=args.scale)
            save_sheet_pages(sheet, output, f"sheet_{kind}.png")
    (output / "animations_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return counts


def session_moves(current, frames, player_x: str | None) -> list:
    """The player's moves of a move probe session: labels from frames.txt, the player's x from ram.bin (address from
    --player-x, else moveset.json of the session)."""
    from . import animations as anim

    info_file = current.path / "moveset.json"
    info = json.loads(info_file.read_text(encoding="utf-8")) if info_file.is_file() else {}
    address = player_x or (info.get("player") or {}).get("x")
    if not address or not info.get("ram"):
        raise SystemExit(tr("{session}: move probe without the player's x (give --player-x and moveset.json)")
                         .format(session=current.path))
    base = int(info["ram"].split("-")[0], 16)
    rows = [line.split() for line in (current.path / "frames.txt").read_text().splitlines() if line.strip()]
    ram = np.fromfile(current.path / "ram.bin", ">u2").reshape(len(rows), -1)
    word = (int(address, 16) - base) // 2
    # the plugin's frame index i is the probe's frame i + 1 (the probe counts the frames from 1)
    xs = {int(row[0]) - 1: int(ram[i, word]) for i, row in enumerate(rows)}
    ys = None
    address_y = None if player_x else (info.get("player") or {}).get("y")
    if address_y:
        word_y = (int(address_y, 16) - base) // 2
        if 0 <= word_y < ram.shape[1]:
            ys = {int(row[0]) - 1: int(ram[i, word_y]) for i, row in enumerate(rows)}
    moves = {int(row[0]) - 1: row[1] for row in rows}
    return anim.player_moves([(index, items) for index, items in frames if index in xs], xs, moves, player_y=ys)


def cmd_moveset(args) -> None:
    """Dense capture of the player's moves (VRAM at every frame, labelled moves, the player's RAM) for the
    animations: the family's move probe data (probe.player: keys, moveset) and the game's player addresses
    (profile.json "player": x, y, vulnerable), then pysg animations on the new session."""
    import argparse as ap
    import os
    import subprocess as sp
    from datetime import datetime

    from .app import with_family
    from . import disk_space
    from .hardware_profiles import load_hardware_profiles

    hardware = load_hardware_profiles(game_data.HARDWARE_PROFILES_FILE)
    profile = game_data.load_game_profiles().get(args.setname)
    if profile is not None:
        profile = with_family(profile, hardware)
        family = next((h for h in hardware if h["id"] == profile.get("hardware_profile")), None) or {}
    else:
        # a draft (no profile.json): the family's defaults, found from the MAME driver or --family
        family = machine_family(args.setname, Path(args.mame), args.family) or {}
        if not isinstance(family.get("app_profile"), dict):
            raise SystemExit(tr("{setname}: no game profile").format(setname=args.setname))
        profile = {**family["app_profile"], "setname": args.setname, "hardware_profile": family["id"]}
    profile = game_data.with_player(profile, args.setname)
    from . import player_probe

    probe_cfg = family.get("probe") or {}
    player_cfg = probe_cfg.get("player") or {}
    player = player_probe.player_addresses(profile.get("player"), args.player)
    try:
        config = player_probe.player_config(player_cfg, probe_cfg, args.player)
    except ValueError as exc:
        raise SystemExit(f"{args.setname}: {exc}")
    if not player.get("x") or not player_cfg.get("moveset"):
        raise SystemExit(tr("{setname}: the player's address is needed (pysg find-player --save) and the family "
                            "a moveset")
                         .format(setname=args.setname))
    base = int(player["x"], 16) & ~0xFF
    ram = f"0x{base:X}-0x{base + 0xFF:X}"          # the player's object: x, y and their neighbours
    choice = args.choice if args.choice is not None else (profile.get("auto_cheats") or {}).get("default_choice")
    suffix = "_p2" if args.player == 2 else ""
    name = args.name or f"{args.setname}_moveset{suffix}_{datetime.now():%Y%m%d_%H%M%S}"
    env = {
        "SG_RAM": ram, "SG_COIN": config["coin"], "SG_START": config["start"],
        "SG_PLAYERS": str(config.get("players") or args.player),
        "SG_PARTNER": config.get("partner", ""), "SG_PARTNER_FRAMES": str(config.get("partner_frames", 0)),
        "SG_PARTNER_FOLLOW": ";".join(f"{key}={spec}" for key, spec in (config.get("partner_follow") or {}).items()),
        "SG_KEYS": ";".join(f"{key}={spec}" for key, spec in config["keys"].items()),
        "SG_MOVES": args.moves or player_cfg["moveset"],
        "SG_COIN_AT": str(player_cfg.get("coin_at", 1200)), "SG_START_AT": str(player_cfg.get("start_at", 1300)),
        "SG_PLAY_AT": str(player_cfg.get("play_at", 2400)), "SG_SKIP": config.get("skip", ""),
        "SG_VULNERABLE": player.get("vulnerable", ""), "SG_LEVEL": "0",
        "SG_PLANE": "" if choice is None else str(choice),
    }
    command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(paths.APP_DIR / "capture.ps1"), "-Game", args.setname, "-Frames", "0", "-ShotEvery", "0",
               "-Name", name, "-Script", str(paths.APP_DIR / "mame_probe" / "find_player.lua"),
               "-ShareEvery", "1", "-SharePhase", "1", "-Mame", args.mame]
    if args.rompath:
        command += ["-RomPath", args.rompath]
    session = ROOT / "sessions" / name
    frames = int(env["SG_PLAY_AT"]) + disk_space.moves_frames(env["SG_MOVES"])
    message = disk_space.shortage(ROOT / "sessions", disk_space.capture_bytes(profile, frames, share_every=1,
                                                                             shot_every=0))
    if message:
        raise SystemExit(message)
    print(tr("{setname}: move probe with dense capture ({moves})").format(setname=args.setname, moves=env["SG_MOVES"]),
          flush=True)
    with disk_space.DiskWatch(ROOT / "sessions", lambda: disk_space.request_stop(session)) as watch:
        completed = sp.run(command, env={**os.environ, **env}, creationflags=getattr(sp, "CREATE_NO_WINDOW", 0))
    (session / disk_space.STOP_REQUEST).unlink(missing_ok=True)
    if watch.triggered:
        raise SystemExit(watch.message())
    if completed.returncode or not (session / "frames.txt").is_file() or not (session / "manifest.json").is_file():
        raise SystemExit(tr("{setname}: the move probe failed (session {path})").format(setname=args.setname,
                                                                                      path=session))
    (session / "moveset.json").write_text(json.dumps({"ram": ram, "player": player, "player_number": args.player,
                                                      "choice": choice,
                                                      "moves": env["SG_MOVES"]}, indent=2), encoding="utf-8")
    if not args.no_animations:
        cmd_animations(ap.Namespace(sessions=[str(session)], output_root=args.output_root, player_x=None,
                                    scale=args.scale, fps=args.fps, max=200, min_count=1))


def cmd_find_game_flag(args) -> None:
    """Find a RAM byte telling attract mode from game in progress (see pysg/game_flag.py)."""
    import subprocess as sp
    from datetime import datetime

    from . import game_flag
    from .hardware_profiles import load_hardware_profiles, match_hardware_profiles, parse_mame_machine_xml

    mame = Path(args.mame)
    if not (mame / "mame.exe").is_file():
        raise SystemExit(tr("mame.exe not found in {folder}").format(folder=mame))
    hardware = load_hardware_profiles(game_data.HARDWARE_PROFILES_FILE)
    family = None
    if args.family:
        family = next((h for h in hardware if h["id"] == args.family), None)
        if family is None:
            raise SystemExit(tr("Unknown family: {family}").format(family=args.family))
    elif not (args.ram and args.coin and args.start and args.fire):
        xml = sp.run([str(mame / "mame.exe"), "-listxml", args.setname], cwd=str(mame), capture_output=True,
                     text=True, errors="replace", timeout=120).stdout
        matches = match_hardware_profiles(parse_mame_machine_xml(xml, args.setname), hardware)
        family = next((h for h in hardware if matches and h["id"] == matches[0]["id"]), None)
    probe_cfg = (family or {}).get("probe") or {}
    ram_text = args.ram or probe_cfg.get("work_ram")
    inputs = {key: getattr(args, key) or probe_cfg.get(key) for key in ("coin", "start", "fire")}
    if not ram_text or not all(inputs.values()):
        raise SystemExit(tr("Hardware family without probe data: give --ram, --coin, --start and --fire"))
    ram_range = game_flag.parse_range(ram_text)
    out = ROOT / "sessions" / f"{args.setname}_gameflag_{datetime.now():%Y%m%d_%H%M%S}"
    script = paths.APP_DIR / "mame_probe" / "find_game_flag.lua"
    from .progress import ProgressReporter

    from .app import load_profiles, tour_environment

    profile = load_profiles().get(args.setname)
    tour = (profile or {}).get("auto_tour")
    use_tour = isinstance(tour, dict) and not args.idle
    play_frames = args.play_frames or (30000 if args.idle else 12000)
    if use_tour:
        print(tr("{setname}: plays with the inputs of the profile's automatic tour").format(setname=args.setname))
    progress = ProgressReporter(len(args.coin_at), tr("MAME probes"), interval=0)
    runs = []
    for number, coin_at in enumerate(args.coin_at, start=1):
        extra = None
        if use_tour:
            extra = {**tour_environment(profile, tour.get("default_choice"), base={}), "SG_USE_TOUR": "1",
                     "SG_TOUR_COIN_AT": str(coin_at), "SG_TOUR_START_AT": str(coin_at + 120),
                     "SG_TOUR_PLAY_AT": str(coin_at + 270), "SG_TOUR_MAXF": str(coin_at + 120 + play_frames + 600)}
        runs.append(game_flag.probe(mame, args.rompath, args.setname, ram_range, inputs, out / f"run{number}",
                                    coin_at, play_frames, script, idle=args.idle, extra_env=extra))
        progress.advance()
    candidates = game_flag.combine(runs, ram_range[0])
    game_flag.write_report(out / "game_flag.json", args.setname, ram_range, runs, candidates)
    print(tr("{setname}: {count} candidate bytes for 'game in progress' (report {path})").format(
        setname=args.setname, count=len(candidates), path=out / 'game_flag.json'))
    for item in candidates[:args.show]:
        print("  " + tr("{address}: in game {game}, in attract {attract}").format(
            address=item['address'], game=item['game_values'], attract=item['attract_values'][:8])
              + (' ...' if len(item['attract_values']) > 8 else ''))


def cmd_cps2_audio_setup(args) -> None:
    from .cps2_audio import AudioSetupError, setup_cps2_audio

    try:
        game_dir = Path(args.dir) if args.dir else game_data.local_game_dir(args.setname)
        result = setup_cps2_audio(args.setname, Path(args.m1), game_dir, args.parent)
    except AudioSetupError as exc:
        raise SystemExit(tr("{setname}: {family} audio configuration not possible: {error}").format(
            setname=args.setname, family="CPS-2", error=exc)) from exc
    if result["status"] == "manual":
        print(tr("{setname}: hand-written audio configuration already present ({path})").format(
            setname=args.setname, path=result['config']))
    else:
        config = result["config"]
        print(tr("{setname}: QSound audio configured (commands at {address}, stop {stop}); {tracks} tracks from {source}").format(
            setname=args.setname, address=config['qs_cmd'], stop=config['stop'], tracks=result['tracks'],
            source=config['source']['tracks']))


def cmd_neogeo_audio_setup(args) -> None:
    from .cps2_audio import AudioSetupError
    from .neogeo_audio import setup_neogeo_audio

    try:
        game_dir = Path(args.dir) if args.dir else game_data.local_game_dir(args.setname)
        result = setup_neogeo_audio(args.setname, Path(args.m1), game_dir, args.parent, scan=not args.no_scan)
    except AudioSetupError as exc:
        raise SystemExit(tr("{setname}: {family} audio configuration not possible: {error}").format(
            setname=args.setname, family="Neo Geo", error=exc)) from exc
    if result["status"] == "manual":
        print(tr("{setname}: hand-written audio configuration already present ({path})").format(
            setname=args.setname, path=result['config']))
    else:
        print(tr("{setname}: Neo Geo audio configured (command {address}, stop {stop}); {tracks} tracks from the M1 "
                 "list + {scanned} codes to scan as effects").format(
            setname=args.setname, address=result['config']['cmd'], stop=result['config']['stop'],
            tracks=result['tracks'], scanned=result['scanned']))


def cmd_check_game(args) -> None:
    from .game_check import check_game_folder

    folder = Path(args.game)
    if not folder.is_dir():
        found = [layer / args.game for layer in reversed(game_data.game_layers()) if (layer / args.game).is_dir()]
        if not found:
            raise SystemExit(tr("{game}: no folder in local/ or games/").format(game=args.game))
        folder = found[0]
    findings = check_game_folder(folder, community=True if args.community else None)
    errors = [finding for finding in findings if finding.level == "error"]
    for finding in findings:
        print(f"{finding.label}: {finding.message}")
    shared = args.community or folder.parent.name == game_data.COMMUNITY_DIR.name
    if errors:
        raise SystemExit(tr("{folder}: {errors} errors, {warnings} warnings").format(
            folder=folder, errors=len(errors), warnings=len(findings) - len(errors)))
    print((tr("{folder}: valid and shareable profile ({warnings} warnings)") if shared
           else tr("{folder}: valid profile ({warnings} warnings)")).format(folder=folder, warnings=len(findings)))


def cmd_export_game(args) -> None:
    from .game_export import export_game

    try:
        result = export_game(args.setname, Path(args.dest) if args.dest else None)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(tr("{setname}: shareable copy in {folder}").format(setname=args.setname, folder=result['folder']))
    print("  " + tr("included: {files}").format(files=', '.join(result['files'])))
    if result["left_out"]:
        print("  " + tr("left out: {files}").format(files=', '.join(result['left_out'])))
    errors = [finding for finding in result["findings"] if finding.level == "error"]
    for finding in result["findings"]:
        print(f"  {finding.label}: {finding.message}")
    if errors:
        raise SystemExit(tr("{setname}: the copy does not pass the check ({errors} errors)").format(
            setname=args.setname, errors=len(errors)))
    print("  " + tr("check: valid and shareable profile"))


def cmd_sfx_groups(args) -> None:
    from .sfx_groups import group_effects

    result = group_effects(Path(args.audio_dir), Path(args.tracks))
    if result["status"] != "grouped":
        print(tr("no scanned effect to group"))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="pysg")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="ricostruisce gli sprite sugli screenshot e misura la corrispondenza")
    v.add_argument("session")
    v.add_argument("--no-png", action="store_true")
    v.set_defaults(func=cmd_validate)
    cv = sub.add_parser(
        "validate-cps2",
        help="confronta gli sprite CPS-2 ricostruiti con gli screenshot acquisiti",
    )
    cv.add_argument("session")
    cv.add_argument("--lag-frames", type=int, default=2)
    cv.add_argument("--out")
    cv.add_argument("--no-png", action="store_true")
    cv.set_defaults(func=cmd_validate_cps2)
    cvl = sub.add_parser(
        "validate-cps2-layers",
        help="confronta la scena CPS-2 composta (tilemap e sprite) con gli screenshot",
    )
    cvl.add_argument("session")
    from .boards import capcom_cps2 as _cps2

    cvl.add_argument(
        "--lag-frames", type=int, default=_cps2.TILEMAP_LAG_FRAMES,
        help="frames between the CPS-A/GFX RAM sample and the screenshot (validated: 1)",
    )
    cvl.add_argument(
        "--sprite-lag-frames", type=int, default=_cps2.SPRITE_LAG_FRAMES,
        help="frames between object RAM / sprite registers and the screenshot (validated: 2)",
    )
    cvl.add_argument("--out")
    cvl.add_argument("--no-png", action="store_true")
    cvl.set_defaults(func=cmd_validate_cps2_layers)
    sh = sub.add_parser("sheet", help="genera lo sheet unico dall'unione delle sessioni")
    sh.add_argument("sessions", nargs="+")
    sh.add_argument("--cols", type=int, default=8)
    sh.add_argument("--out")
    sh.add_argument("--observed", nargs="+", help="osservazioni salvate (formato report.json) da aggiungere")
    sh.set_defaults(func=cmd_sheet)
    tmp = sub.add_parser("tilemaps", help="sheet di tiles (sfondi) e chars (testi) con i colori osservati")
    tmp.add_argument("sessions", nargs="+")
    tmp.add_argument("--min-frames", type=int, default=10)
    tmp.add_argument("--min-palette-frames", type=int, default=120,
                     help="frame totali minimi perche' una versione di palette non sia considerata una dissolvenza")
    tmp.add_argument("--scale", type=int, default=2, help="ingrandimento intero degli elementi (default 2)")
    tmp.add_argument("--out")
    tmp.set_defaults(func=cmd_tilemaps)
    bbp = sub.add_parser("bublbobl", help="Bubble Bobble: sheet dei caratteri in gruppi 16x16 con i colori osservati")
    bbp.add_argument("sessions", nargs="+")
    bbp.add_argument("--cols", type=int, default=16)
    bbp.add_argument("--scale", type=int, default=2)
    bbp.add_argument("--out")
    bbp.set_defaults(func=cmd_bublbobl)
    au = sub.add_parser("audio", help="taglia, individua i loop e normalizza le tracce del sound test")
    au.add_argument("raw", help="cartella con i WAV grezzi di soundtest.lua")
    au.add_argument("out", help="cartella di destinazione")
    au.set_defaults(func=cmd_audio)
    k88 = sub.add_parser("88games", help="genera sheet ROM di sprite, tile e grafica zoom per '88 Games")
    k88.add_argument("session")
    k88.add_argument("--out")
    k88.add_argument("--sample-every", type=int, default=5)
    k88.add_argument("--scale", type=int, default=2)
    k88.set_defaults(func=cmd_konami88)
    cps2 = sub.add_parser("cps2", help="CPS-2: tavole grafiche ROM con riferimenti agli object RAM")
    cps2.add_argument(
        "sessions",
        nargs="+",
        help="one or more capture sessions of the same CPS-2 game; observations and palettes are merged",
    )
    cps2.add_argument("--out", help="working folder (default: <output root>\\<set>\\sprites\\work\\<batch>)")
    cps2.add_argument(
        "--output-root",
        help="output root; sheets and cps2_report.json are published to <root>\\<set>\\sprites (default: project output)",
    )
    cps2.add_argument("--sample-every", type=int, default=5)
    cps2.add_argument("--scale", type=int, default=1)
    cps2.add_argument(
        "--level-read",
        help="per-frame CPU read (spritegrab 'reads' tag) holding level - 1: sheets are split per level, each "
        "element in the lowest level where it was seen",
    )
    cps2.add_argument(
        "--level-name",
        action="append",
        help="name of a level folder instead of levelN, as N=name (repeatable; gigawing: 8=tutorial)",
    )
    cps2.add_argument(
        "--min-palette-frames",
        type=int,
        default=CPS2_MIN_PALETTE_FRAMES,
        help="palettes active for fewer frames (fades, colour-cycling steps) are ignored for elements also seen "
        "under a stable palette; 0 disables the filter",
    )
    cps2.add_argument(
        "--validate",
        action="store_true",
        help="also validate the composed scene against the screenshots of every session with GFX RAM samples",
    )
    cps2.set_defaults(func=cmd_cps2)
    cps2_audio = sub.add_parser(
        "cps2-audio-setup",
        help="CPS-2: generate the QSound sound-test config (local/<set>/sound.json + tracks.txt) "
        "from the BridgeM1 list and stop code",
    )
    cps2_audio.add_argument("setname")
    cps2_audio.add_argument("--m1", required=True, help="BridgeM1 folder (m1.xml, lists\\en)")
    cps2_audio.add_argument("--parent", help="parent set, used when the clone has no cheat or list of its own")
    cps2_audio.add_argument("--dir", help="destination game folder (default: local/<set>)")
    cps2_audio.set_defaults(func=cmd_cps2_audio_setup)
    neogeo_audio = sub.add_parser(
        "neogeo-audio-setup",
        help="Neo Geo: generate the sound-test config (local/<set>/sound.json + tracks.txt): BridgeM1 music "
        "+ scan of every other code as a sound effect",
    )
    neogeo_audio.add_argument("setname")
    neogeo_audio.add_argument("--m1", required=True, help="BridgeM1 folder (lists\\en)")
    neogeo_audio.add_argument("--parent", help="parent set, used when the clone has no list of its own")
    neogeo_audio.add_argument("--dir", help="destination game folder (default: local/<set>)")
    neogeo_audio.add_argument("--no-scan", action="store_true", help="only the listed tracks, no effect scan")
    neogeo_audio.set_defaults(func=cmd_neogeo_audio_setup)
    check = sub.add_parser("check-game", help="check a game folder (games/<set> or local/<set>) before using or "
                           "sharing it")
    check.add_argument("game", help="set name (looked up in local/, then games/) or path of a game folder")
    check.add_argument("--community", action="store_true",
                       help="check as a shared profile (no code files): default for folders under games/")
    check.set_defaults(func=cmd_check_game)
    export = sub.add_parser("export-game", help="shareable copy of local/<set> (share/<set>): data only, family "
                            "defaults removed, checked as a community profile")
    export.add_argument("setname")
    export.add_argument("--dest", help="destination folder (default: share/<set>)")
    export.set_defaults(func=cmd_export_game)
    sfx = sub.add_parser("sfx-groups", help="group the scanned effects (sfx_NNN.wav) of an extracted audio folder: "
                         "drop silent codes, move duplicates, rename by listening group, update the track list")
    sfx.add_argument("audio_dir")
    sfx.add_argument("--tracks", required=True, help="the game's tracks.txt")
    sfx.set_defaults(func=cmd_sfx_groups)
    gf = sub.add_parser("find-game-flag", help="find a RAM byte telling attract mode (title, demo) from game in "
                        "progress: two MAME probes, attract then coin + Start")
    gf.add_argument("setname")
    gf.add_argument("--mame", default=str(paths.INSTALL_DIR.parent / "MAME"), help="MAME folder (mame.exe)")
    gf.add_argument("--rompath", help="ROM folder")
    gf.add_argument("--family", help="hardware profile id (default: from the MAME driver)")
    gf.add_argument("--ram", help="work RAM range, e.g. 0xFF0000-0xFFFFFF (default: the family's probe data)")
    gf.add_argument("--coin", help="coin input 'port|field'")
    gf.add_argument("--start", help="Start input 'port|field'")
    gf.add_argument("--fire", help="fire input 'port|field'")
    gf.add_argument("--coin-at", type=lambda text: [int(v) for v in text.split(",")], default=[6000, 9000],
                    help="coin frame of each probe (comma separated; the attract mode must include the demo)")
    gf.add_argument("--play-frames", type=int,
                    help="frames after Start (default 12000 playing, 30000 with --idle)")
    gf.add_argument("--idle", action="store_true",
                    help="do not play: wait for the game over and the attract mode again (games where an idle "
                         "player loses quickly)")
    gf.add_argument("--show", type=int, default=12, help="candidates to print")
    gf.set_defaults(func=cmd_find_game_flag)
    fp = sub.add_parser("find-player", help="find the player's screen x and y in the work RAM: a MAME probe "
                        "performs known moves (right, left, jump...) and dumps the RAM at every frame")
    fp.add_argument("setname")
    fp.add_argument("--mame", default=str(paths.INSTALL_DIR.parent / "MAME"), help="MAME folder (mame.exe)")
    fp.add_argument("--rompath", help="ROM folder")
    fp.add_argument("--family", help="hardware profile id (default: from the MAME driver)")
    fp.add_argument("--choice", type=int, help="cheat choice (weapon, plane, character) during the probe")
    fp.add_argument("--moves", help="moves 'move:frames,...' (default: the family's probe data)")
    fp.add_argument("--play-at", type=int, help="frame of the first move (default: the family's probe data)")
    fp.add_argument("--shots", type=int, default=0, help="save the screen every N frames (shots/, to check the moves)")
    fp.add_argument("--player", type=int, choices=(1, 2), default=1, help="player 1 or 2 (playing alone)")
    fp.add_argument("--save", action="store_true", help="save the addresses found in local/<set>/player.json "
                    "(used by pysg moveset and the app's Moves button)")
    fp.set_defaults(func=cmd_find_player)
    ms = sub.add_parser("moveset", help="dense capture of the player's moves (family moveset, game player "
                        "addresses), then the animations of each move")
    ms.add_argument("setname")
    ms.add_argument("--mame", default=str(paths.INSTALL_DIR.parent / "MAME"), help="MAME folder (mame.exe)")
    ms.add_argument("--rompath", help="ROM folder")
    ms.add_argument("--choice", type=int, help="cheat choice (weapon, plane, character); default: the profile's")
    ms.add_argument("--player", type=int, choices=(1, 2), default=1, help="player 1 or 2 (playing alone)")
    ms.add_argument("--family", help="hardware profile id for a game without profile (default: from the MAME driver)")
    ms.add_argument("--moves", help="moves 'move:frames,...' (default: the family's moveset)")
    ms.add_argument("--name", help="session name (default <set>_moveset_<date>)")
    ms.add_argument("--output-root", help="output folder (default: output)")
    ms.add_argument("--scale", type=int, default=2)
    ms.add_argument("--fps", type=float, default=60.0)
    ms.add_argument("--no-animations", action="store_true", help="only the capture")
    ms.set_defaults(func=cmd_moveset)
    pp = sub.add_parser("pick-player", help="the player's x and y in RAM from a character clicked on a frame of a "
                        "stretch capture (VRAM and work RAM at every frame)")
    pp.add_argument("session")
    pp.add_argument("--frame", type=int, required=True, help="frame number of the click (as in frames.jsonl)")
    pp.add_argument("--x", type=int, required=True, help="screen x of the click")
    pp.add_argument("--y", type=int, required=True, help="screen y of the click")
    pp.add_argument("--player", type=int, choices=(1, 2), default=1)
    pp.add_argument("--save", action="store_true", help="save the addresses in local/<set>/player.json")
    pp.set_defaults(func=cmd_pick_player)
    an = sub.add_parser("animations", help="animations from dense captures (VRAM at every frame): cycles, one-shot "
                        "animations, the player's moves of a move probe; output in <root>\\<set>\\animations")
    an.add_argument("sessions", nargs="+")
    an.add_argument("--output-root", help="output folder (default: output)")
    an.add_argument("--player-x", help="RAM address of the player's x (move probe sessions; default: moveset.json)")
    an.add_argument("--scale", type=int, default=2)
    an.add_argument("--fps", type=float, default=60.0, help="frames per second of the game (durations)")
    an.add_argument("--max", type=int, default=200, help="at most N cycles / one-shot animations per kind and session")
    an.add_argument("--min-count", type=int, default=1, help="cycles and one-shots seen fewer times are left out")
    an.set_defaults(func=cmd_animations)
    ngs = sub.add_parser("neogeo", help="Neo Geo: sheets of observed objects and scenery columns")
    ngs.add_argument("sessions", nargs="+")
    ngs.add_argument("--output-root", help="output folder (sheets in <root>\\<set>\\sprites)")
    ngs.add_argument("--scale", type=int, default=2)
    ngs.add_argument("--sample-every", type=int, default=1, help="use one saved VRAM frame every N")
    ngs.add_argument("--level-read", help="per-frame CPU read with the level number - 1 (plugin 'reads')")
    ngs.add_argument("--level-name", action="append", help="folder name of a level, e.g. 8=tutorial")
    ngs.add_argument("--validate", action="store_true", help="also validate the scene against the screenshots")
    ngs.set_defaults(func=cmd_neogeo)
    ngv = sub.add_parser("neogeo-validate", help="Neo Geo: render the captured frames and compare with the screenshots")
    ngv.add_argument("sessions", nargs="+")
    ngv.add_argument("--limit", type=int, help="at most N screenshots per session")
    ngv.add_argument("--mismatches", help="folder for side-by-side images of the screenshots that differ")
    ngv.set_defaults(func=cmd_neogeo_validate)
    m4 = sub.add_parser("m4", help="gng: sheet da osservazioni + script di animazione estratti dalla ROM")
    m4.add_argument("sessions", nargs="+")
    m4.add_argument("--seeds", default=str(game_data.game_file("gng", "m4_seeds.json")))
    m4.add_argument("--hints", default=str(game_data.game_file("gng", "palette_hints.json")),
                    help="hand-assigned palettes for codes with no verified colour (JSON; missing file = none)")
    m4.add_argument("--cols", type=int, default=8)
    m4.add_argument("--scale", type=int, default=2, help="ingrandimento intero degli elementi (default 2)")
    m4.add_argument("--out")
    m4.add_argument("--observed", nargs="+", help="osservazioni salvate (formato report.json) da aggiungere")
    m4.set_defaults(func=cmd_m4)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
