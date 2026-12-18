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
import contextlib
import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from . import game_data, gfx, orientation, paths, render
from .i18n import tr
from .boards.capcom_cps2 import Cps2LayerImage, Cps2Sprite
from .boards import gng as board
from .session import Session, SparseShareFrames, share_has_frame
from .sprite_fixes import INDEX_FILE, IndexBuilder, SheetIndex, SpriteFixer, game_fixes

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
        if current.manifest.get("family") == "cps1":
            missing = [] if current.has_item("buffered_obj") else ["buffered_obj"]
        else:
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


PNG_LEVEL = 6       # three times faster than the highest level, files about 1% larger


def save_sheet_pages(sheet, output: Path, name: str, index: dict | None = None) -> list[str]:
    """Render and save a sheet; if it is taller than layout.MAX_SHEET_HEIGHT, save pages <stem>_001.png, ...

    `name` may contain a sub-folder (level3/sheet_sprites.png). Returns the relative names written. `index` receives
    the size of each page and the places of its cells (sprite_fixes.IndexBuilder.files)."""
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
        places: list = []
        image = render_sheet(page, places)
        image.save(output / page_name, compress_level=PNG_LEVEL)
        if index is not None:
            index[page_name] = {"size": list(image.size), "cells": places}
    return names


CPS2_PALETTE_ORIGINS = "cps2_palette_origins.npz"   # work folder only, never published


def save_cps2_palette_origins(path: Path, origins: list[dict]) -> None:
    """Origins of the batch palettes (PN = index) as compact arrays: session names + session index + local id."""
    names = list(dict.fromkeys(str(origin["session"]) for origin in origins))
    index = {name: number for number, name in enumerate(names)}
    np.savez_compressed(
        path,
        sessions=np.array(names, dtype=str),
        session=np.array([index[str(origin["session"])] for origin in origins], dtype=np.uint16),
        palette_id=np.array([int(origin["palette_id"]) for origin in origins], dtype=np.uint32),
    )


def load_cps2_palette_origins(path: Path) -> list[dict]:
    """[{"session": name, "palette_id": local id}] indexed by PN, as saved by save_cps2_palette_origins."""
    with np.load(path) as data:
        names = [str(name) for name in data["sessions"]]
        return [
            {"session": names[int(session)], "palette_id": int(palette_id)}
            for session, palette_id in zip(data["session"], data["palette_id"])
        ]
CPS2_VARIANT_SHEET ="sheet_sprites_grouped_variants.png"
CPS2_VARIANT_COLUMNS = 16


def remove_cps2_published_sheets(directory: Path, sprites_only: bool = False) -> None:
    """Delete variant and scroll-layer sheets written by earlier runs (including the old paginated
    sheet_sprites_grouped_variants_NNN.png files), so stale sheets are never published next to new ones.
    `sprites_only`: the background sheets and the ROM pages stay."""
    for pattern in ("sheet_sprites_grouped*.png", INDEX_FILE) if sprites_only else (
        "sheet_sprites_grouped*.png",
        "sheet_sprites_level*.png",
        "sheet_scroll*.png",
        "sheet_sprites_rom_*.png",
        INDEX_FILE,
        "sheet_cps2_sprites_*.png",  # name used for the ROM pages before 2026-11-29
    ):
        for path in directory.glob(pattern):
            path.unlink()
    # per-level folders (level1, ..., level_unknown, named ones such as tutorial): remove only the sheets this
    # command writes there; the work folder is left alone
    for folder in directory.iterdir():
        if not folder.is_dir() or folder.name == "work":
            continue
        for pattern in ("sheet_sprites*.png",) if sprites_only else ("sheet_sprites*.png", "sheet_scroll*.png"):
            for path in folder.glob(pattern):
                path.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()


def _cps2_unknown_colour(variant: dict) -> bool:
    return variant["palette_ids"] == {-1}


def rom_order(pattern: tuple, codes, nonempty) -> tuple:
    """Sort key of the object sheets: the middle one of the ROM tiles, so the poses of a character (drawn next to each
    other in the ROM) stay together; a shadow or a hand shared with others does not move the sprite away."""
    drawn = sorted(code for code in codes if nonempty[code])
    return drawn[len(drawn) // 2] if drawn else -1, pattern


def cps2_grouped_sheet(
    pattern_records: list[dict],
    cols: int,
    game_label: str,
    scale: int,
    coverage: str | None = None,
    variant_name: str = CPS2_VARIANT_SHEET,
    family_label: str = "CPS-2",
):
    from .layout import HIGHLIGHT, Cell, Panel, Sheet

    cells = []
    unknown = 0
    for record in pattern_records:
        main = record["variants"][0]
        is_unknown = _cps2_unknown_colour(main)
        unknown += is_unknown
        cells.append(Cell(main["image"], border=HIGHLIGHT if is_unknown else None, ref=record.get("ref")))
    rows = (len(cells) + cols - 1) // cols
    return Sheet(
        [
            Panel(
                cells,
                cols,
                16,
                16,
                title=f"{game_label}: {len(pattern_records)} observed {family_label} object patterns",
                row_labels=[f"{row * cols:04X}" for row in range(rows)],
                variable_cells=True,
            )
        ],
        legend=[
            f"One cell = one distinct multi-tile object pattern observed in {family_label} object RAM "
            "(pattern index = row + column, hex). Order: graphics ROM, so the poses of a character stay together.",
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
    family_label: str = "CPS-2",
):
    """Standard variants layout: one row per pattern (label = its index in the grouped sheet),
    first cell (*) = version shown in the grouped sheet, captions cN PM."""
    from .layout import Cell, Panel, Sheet

    rows_with_variants = [
        (index, record)
        for index, record in enumerate(pattern_records)
        if len(record["variants"]) > 1
    ]
    if not rows_with_variants:
        return None
    vcols = min(CPS2_VARIANT_COLUMNS, max(len(record["variants"]) for _, record in rows_with_variants))
    cells, labels = [], []
    for index, record in rows_with_variants:
        variants = record["variants"]
        for start in range(0, len(variants), vcols):
            chunk = variants[start:start + vcols]
            labels.append(f"{index:04X}" if start == 0 else f"{index:04X}+")
            for offset, variant in enumerate(chunk):
                tag = "*" if start + offset == 0 else ""
                group = min(variant["color_groups"])
                palette_id = min(variant["palette_ids"])
                caption = f"{tag}c{group:X} P{palette_id}" if palette_id >= 0 else f"{tag}c{group:X} P?"
                cells.append(Cell(variant["image"], caption=caption, ref=record.get("ref")))
            cells.extend(Cell(None) for _ in range(vcols - len(chunk)))
    return Sheet(
        [
            Panel(
                cells,
                vcols,
                16,
                16,
                title=f"{game_label}: observed {family_label} palette variants per object pattern",
                row_labels=labels,
                variable_cells=True,
                hide_empty=True,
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


def previous_cps2_report(args, sessions: list[Session], report_name: str) -> dict | None:
    """For --sprites-only: the report of the published sheets if they were made from the same sessions with the same
    settings, and the background sheets are still there; None = everything has to be made again."""
    published = cps2_publish_dir(args, sessions[0])
    try:
        report = json.loads((published / report_name).read_text(encoding="utf-8"))
        same = ([record["session"] for record in report["sessions"]] == [current.path.name for current in sessions]
                and report["sheet_settings"] == cps2_sheet_settings(args)
                and all((published / name).is_file() for name in report["tilemap_sheets"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return report if same else None


def cps2_sheet_settings(args) -> dict:
    return {"scale": args.scale, "sample_every": args.sample_every, "min_palette_frames": args.min_palette_frames,
            "level_read": args.level_read, "level_names": list(args.level_name or [])}


def publish_cps2_sheets(output: Path, session: Session, filenames: list[str], published: Path | None = None,
                        sprites_only: bool = False) -> Path:
    if published is None:
        setname = str(session.manifest.get("setname") or session.path.name.split("_")[0])
        published = ROOT / "output" / setname / "sprites"
    published.mkdir(parents=True, exist_ok=True)
    if published.resolve() != output.resolve():
        remove_cps2_published_sheets(published, sprites_only)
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
                                  row_labels=[f"{c:03X}" for c in var_codes], hide_empty=True)],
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
                                  col_labels=["main"] + [f"var{i}" for i in range(1, vcols)], row_labels=labels,
                                  hide_empty=True)],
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


def cps2_object_frames(sessions, sample_every: int, limit: int | None = None):
    """(object RAM of the active bank, output registers) of the frames `cmd_cps2` reads; with `limit`, about that
    many frames spread over the sessions."""
    from .boards import capcom_cps2 as board

    for session in sessions:
        rams = [session.share_frames(tag) for tag in board.OBJECT_RAM_SHARES]
        output = session.share_frames(":output") if session.has_share(":output") else None
        try:
            bank = session.watch(*board.OBJECT_RAM_BANK_WATCH)
        except KeyError:
            bank = None
        count = min(session.nframes, *(len(part) for part in (*rams, output, bank) if part is not None))
        sparse = next((ram for ram in rams if isinstance(ram, SparseShareFrames)), None)
        frames = [index for index in sparse.frame_indexes() if index < count] if sparse is not None else range(count)
        frames = frames[::max(1, sample_every // (sparse.every if sparse is not None else 1))]
        for index in frames[::max(1, len(frames) * len(sessions) // limit)] if limit else frames:
            for ram in rams if bank is None else (rams[board.decode_object_ram_bank(bank[index])],):
                if share_has_frame(ram, index):
                    yield ram[index], output[index] if output is not None else None


MENU_FRAMES = 500               # without coins (consoles) Start goes through title and menus: presses closer than this


def play_start_index(session: Session) -> int | None:
    """Index of the first frame of the game: the first Start press after a coin; if no coin is ever seen, the first one
    that no other press follows soon. The number of frames if nobody plays (a demo), None if it is not known."""
    start = tour_start_frame(session)
    if start is not None:
        return max(0, start - 1)
    if not any(read.get("tag") == "buttons" for read in session.manifest.get("frame_reads", [])):
        return None
    buttons = session.read_frames("buttons")[:, 0]
    coins = np.flatnonzero(buttons & 2)
    starts = np.flatnonzero(buttons & 1)
    if not starts.size:
        return len(buttons)
    if coins.size and starts[-1] >= coins[0]:
        return int(starts[starts >= coins[0]][0])
    pauses = np.diff(starts, append=len(buttons) + MENU_FRAMES)
    last = int(np.flatnonzero(pauses > MENU_FRAMES)[0])
    while last and starts[last - 1] == starts[last] - 1:        # the press, not its last frame
        last -= 1
    return int(starts[last])


GAME_LEVEL_FRAMES = 600         # a level lasts at least this long: the number may jump about between two of them
INTERLUDE_LEVELS = 3            # a place seen in so many levels belongs to none: briefings, results, weapon choice
INTERLUDES = "interludes"


def play_spans(session: Session, levels: np.ndarray | None) -> list[tuple[int, int]] | None:
    """[(first, after the last)] frame indexes of the games played in a session, None if the Start is not known. A game
    is over when the level number goes back: the title and the demo follow, until the next Start."""
    if any(read.get("tag") == "user_mode" for read in session.manifest.get("frame_reads", [])):
        from .neogeo_sheets import BIOS_MODE_GAME               # Neo Geo: the BIOS knows when somebody plays

        playing = np.concatenate([[False], session.read_frames("user_mode")[:, 0] == BIOS_MODE_GAME, [False]])
        edges = np.flatnonzero(np.diff(playing.astype(np.int8)))
        return list(zip(edges[::2].tolist(), edges[1::2].tolist()))
    start = play_start_index(session)
    if start is None:
        return None
    count = session.nframes
    if levels is None:
        return [(start, count)] if start < count else []
    presses = np.zeros(0, int)
    if any(read.get("tag") == "buttons" for read in session.manifest.get("frame_reads", [])):
        presses = np.flatnonzero(session.read_frames("buttons")[:, 0] & 1)
    spans = []
    while start < count:
        edges = [start, *(np.flatnonzero(np.diff(levels[start:count])) + start + 1).tolist(), count]
        end, highest = count, None
        for first, last in zip(edges, edges[1:]):
            level = int(levels[first]) if first < len(levels) else 0
            if highest is not None and level < highest:
                # back for good, or a number that jumps about for a moment?
                if not (levels[first:first + GAME_LEVEL_FRAMES] >= highest).any():
                    end = first
                    break
            elif last - first >= GAME_LEVEL_FRAMES and level not in LEVEL_NAMES:       # a tutorial has any number
                highest = level
        spans.append((start, end))
        later = presses[presses > end]
        if not later.size:
            break
        start = int(later[0])
    return spans


def place_of_zone(places, spans: list, level_maps: list) -> int | str | None:
    """Where a zone seen at `places` (session number, frame index) goes: a level number, ATTRACT_LEVEL_NUMBER,
    INTERLUDES or None (not known). `spans`, `level_maps`: one per session."""
    # a session whose Start is not known cannot tell the demo from the game: the others decide
    known = [place for place in places if spans[place[0]] is not None]
    played = [(number, index) for number, index in known or places
              if spans[number] is None or any(first <= index < last for first, last in spans[number])]
    if not played:
        return ATTRACT_LEVEL_NUMBER
    seen = Counter(int(level_maps[number][index]) for number, index in played
                   if level_maps[number] is not None and index < len(level_maps[number]))
    if len(seen) >= INTERLUDE_LEVELS:
        return INTERLUDES
    return seen.most_common(1)[0][0] if seen else None


def read_level_names(items) -> None:
    """Sets LEVEL_NAMES from the --level-name options."""
    LEVEL_NAMES.clear()
    for item in items or []:
        number, _, name = item.partition("=")
        if not number.strip().isdigit() or not re.fullmatch(r"[A-Za-z0-9_-]+", name.strip()):
            raise SystemExit(tr("invalid --level-name: {value!r} (expected N=name, e.g. 8=tutorial)").format(value=item))
        LEVEL_NAMES[int(number)] = name.strip()


def map_source(paths_given):
    """The scroll layers of the sessions, for `maps`."""
    sessions = [Session.load(path) for path in paths_given]
    setnames = {str(session.manifest.get("setname")) for session in sessions}
    if len(setnames) > 1:
        raise SystemExit(tr("Sessions of different games: {names}").format(names=", ".join(sorted(setnames))))
    if all(session.manifest.get("family") == "megadrive" for session in sessions):
        from .md_maps import MegaDriveLayers

        return MegaDriveLayers(sessions)
    if all(session.manifest.get("family") == "neogeo" for session in sessions):
        from .neogeo_maps import NeoGeoLayers

        return NeoGeoLayers(sessions)
    return cps_map_source(sessions)


def cps_map_source(sessions: list):
    from . import cps_maps, cps2_tilemaps
    from .boards import capcom_cps1, capcom_cps2 as board

    if any(session.manifest.get("family") not in ("cps1", "cps2") and not session.has_share(":objram1")
           for session in sessions):
        raise SystemExit(tr("maps are available for CPS-1, CPS-2, Neo Geo and Mega Drive games only"))
    sessions = load_cps2_sessions([current.path for current in sessions])
    session = sessions[0]
    if session.manifest.get("family") == "cps1":
        board = capcom_cps1.board_for_session(session)
        if not board.config.supported:
            raise SystemExit(tr("{set}: CPS-1 bootleg or hack that MAME draws with special corrections; not supported "
                                "yet").format(set=session.manifest.get("setname")))
    if not any(cps2_tilemaps.session_has_tilemap_samples(current) for current in sessions):
        raise SystemExit(tr("these sessions have no samples of the backgrounds: capture them again"))
    rom = session.region(board.GFX_REGION)
    graphics = board.Cps2TileGraphics(
        scroll1=gfx.decode(rom, board.SCROLL1_LAYOUT), scroll1_right=gfx.decode(rom, board.SCROLL1_RIGHT_LAYOUT),
        scroll2=gfx.decode(rom, board.SPRITE_LAYOUT), scroll3=gfx.decode(rom, board.SCROLL3_LAYOUT))
    return cps_maps.CpsLayers(sessions, graphics, board)


def font_family(session: Session) -> str | None:
    """neogeo, cps1 or cps2 (CPS-2 captures from before the families: their object RAM tells), None for other
    boards."""
    family = session.manifest.get("family")
    if family in ("neogeo", "cps1"):
        return family
    if family == "cps2" or (family is None and session.has_share(":objram1")):
        return "cps2"
    return None


def cmd_fonts(args) -> None:
    """Fonts of the text layer in <root>\\<set>\\fonts: the characters seen on screen, and every alphabet found as a
    bitmap font (PNG + AngelCode .fnt) with a preview."""
    import os

    from . import fonts
    from .progress import ProgressReporter

    sessions = [Session.load(path) for path in args.sessions]
    setnames = {str(current.manifest.get("setname")) for current in sessions}
    if len(setnames) != 1:
        raise SystemExit(tr("Sessions of different games: {names}").format(names=", ".join(sorted(setnames))))
    families = {font_family(current) for current in sessions}
    if families == {"neogeo"}:
        from .boards import snk_neogeo as ng

        total = 0
        for current in sessions:
            frames = ng.NeoGeoSessionFrames(current)
            indexes = frames.vram.frame_indexes() if hasattr(frames.vram, "frame_indexes") else range(len(frames.vram))
            total += len(range(0, len(indexes), max(1, args.sample_every)))
        progress = ProgressReporter(total, tr("Text layer: frames"))
        usage = fonts.neogeo_usage(sessions, args.sample_every, progress.advance)
    elif families in ({"cps1"}, {"cps2"}):
        os.environ.setdefault("SG_MAME", args.mame)
        sessions = load_cps2_sessions(args.sessions)
        board = None
        if families == {"cps1"}:
            from .boards import capcom_cps1

            board = capcom_cps1.board_for_session(sessions[0])
            if not board.config.supported:
                raise SystemExit(tr("{set}: CPS-1 bootleg or hack that MAME draws with special corrections; not "
                                    "supported yet").format(set=sessions[0].manifest.get("setname")))
        palettes, palette_maps, _ = merge_session_palettes(sessions)
        print(tr("Text layer: reading the samples of scroll1"))
        usage = fonts.cps2_usage(sessions, palettes, palette_maps, board=board)
    else:
        raise SystemExit(tr("Fonts: only Neo Geo, CPS-1 and CPS-2 sessions for now"))
    print(tr("Text layer: {samples} screens, looking for the alphabets").format(samples=usage.samples))
    found = fonts.find_fonts(usage)
    setname = setnames.pop()
    output = cps2_publish_dir(args, sessions[0]).parent / "fonts"
    report = fonts.write_fonts(usage, found, output, setname, args.scale)
    report["sessions"] = [current.path.name for current in sessions]
    (output / fonts.REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    for number, font in enumerate(report["fonts"], start=1):
        print(tr("Font {number}: {size}, {characters} characters{ascii}").format(
            number=number, size=font["size"], characters=font["characters"],
            ascii=tr(", ASCII order") if font["ascii"] else ""))
    if not report["fonts"]:
        print(tr("No alphabet found: the characters seen are in sheet_text_layer.png"))
    print(tr("Fonts written in {folder}").format(folder=output))


def cmd_maps(args) -> None:
    """Maps of the levels in <root>\\<set>\\maps: one picture per zone and layer, and one of all the layers."""
    from . import map_overview, maps
    from .progress import ProgressReporter

    read_level_names(args.level_name)
    source = map_source(args.sessions)
    sessions, session = source.sessions, source.sessions[0]
    rotation = orientation.session_rotation(session.manifest, Path(args.mame))
    if rotation is None:
        print(tr("The orientation of the monitor is not known (mame.exe not found): the maps are not turned"))
    level_maps = [session_levels(current, args.level_read) for current in sessions]
    spans = [play_spans(current, levels) for current, levels in zip(sessions, level_maps)]
    LEVEL_NAMES.setdefault(ATTRACT_LEVEL_NUMBER, "attract")
    frames = source.frames()
    samples = maps.collect(source, frames, ProgressReporter(len(frames), tr("Backgrounds: screens")).advance)
    zones, fixed = maps.find_zones(samples, source.tile_sizes, source.periods)

    folder = cps2_publish_dir(args, session).parent / "maps"
    setname = folder.parent.name
    for old in folder.rglob(f"{setname}_*zone*.png") if folder.is_dir() else ():
        old.unlink()
    for old in list(folder.iterdir()) if folder.is_dir() else ():       # of a level that has no maps any more
        if old.is_dir() and not any(old.iterdir()):
            with contextlib.suppress(OSError):
                old.rmdir()
    folder.mkdir(parents=True, exist_ok=True)
    progress = ProgressReporter(len(zones), tr("Maps: zones"))
    records, numbers = [], Counter()
    files, recipes = {}, {}             # of each piece; of each overview, for the Maps tab (layers on and off)
    for zone in zones:
        # a place seen while playing belongs to its level, even if the demo shows it too
        level = place_of_zone(zone.main.places, spans, level_maps)
        if level == INTERLUDES:
            where = folder / INTERLUDES
        elif args.level_read or level == ATTRACT_LEVEL_NUMBER:
            where = folder / level_label(level)
        else:
            where = folder
        where.mkdir(parents=True, exist_ok=True)
        numbers[level] += 1
        # the name tells the game and the place also outside its folder: gigawing_level1_zone1_main.png
        name = "_".join([setname, *([where.name] if where != folder else []), f"zone{numbers[level]}"])
        record = {"zone": numbers[level], "layers": [], "first_frame": min(zone.main.places)[1] + 1,
                  "session": sessions[min(zone.main.places)[0]].path.name}
        if where != folder:
            record["folder"] = where.name
        parts = Counter()
        pictures = {}
        for piece in zone.pieces:
            picture = pictures[id(piece)] = source.draw(piece)
            role = ("main" if piece is zone.main else
                    "foreground" if piece.depth > zone.main.depth else "background")
            parts[role] += 1
            suffix = str(parts[role]) if parts[role] > 1 else ""
            file = where / f"{name}_{role}{suffix}.png"
            upright = orientation.turn(picture, rotation or 0)
            render.save_png(upright, file)
            files[id(piece)] = file.relative_to(folder).as_posix()
            exact = maps.match(piece, picture, source.screen, source.hidden)
            record["layers"].append({
                "file": file.relative_to(folder).as_posix(), "layer": piece.layer, "role": role, "main": piece is zone.main,
                "width": upright.shape[1], "height": upright.shape[0], "screens": len(piece.places),
                "tiles_match_percent": round(100 * piece.steadiness, 2),
                "pixels_match_percent": None if exact is None else round(100 * exact, 2)})
        if zone.seen:
            parallax, backdrop = zone.parallax(), source.backdrop(zone.main.places)
            file = where / f"{name}_all.png"
            composed = map_overview.overview(
                zone, source.width, source.height,
                lambda piece: pictures[id(piece)] if id(piece) in pictures else source.draw(piece), backdrop)
            shortened = 0
            if composed is None:
                picture = maps.mosaic(zone, source.width, source.height, source.screen, source.hidden, backdrop)
            else:
                picture, recipe, shown = composed
                recipes[file.relative_to(folder).as_posix()] = recipe, shown
                top, bottom = recipe["box"][:2]
                shortened = bottom - top - sum(last - first for first, last in recipe["keep"])
            picture = orientation.turn(picture, rotation or 0)
            render.save_png(picture, file)
            record["overview"] = {"file": file.relative_to(folder).as_posix(), "parallax": parallax,
                                  "width": picture.shape[1], "height": picture.shape[0],
                                  "repeated_pixels_left_out": shortened}
        records.append(record)
        progress.advance()
    report = {"setname": session.manifest.get("setname"), "sessions": [current.path.name for current in sessions],
              "sessions_without_start": [current.path.name for current, games in zip(sessions, spans) if games is None],
              "screens": len(frames), "fixed_screens_left_out": fixed, "rotation": rotation,
              "zones": records}
    for recipe, shown in recipes.values():
        for piece, one in zip(shown, recipe["pieces"]):
            one["file"] = files[id(piece)]
    (folder / "maps_layers.json").write_text(
        json.dumps({file: recipe for file, (recipe, _) in recipes.items()}, separators=(",", ":")), encoding="utf-8")
    (folder / "maps_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(tr("Maps: {zones} zones, {files} files in {folder}").format(
        zones=len(records), files=sum(len(one["layers"]) + ("overview" in one) for one in records), folder=folder))


def cmd_cps2(args) -> None:
    from .boards import capcom_cps2 as board
    from .layout import Cell, HIGHLIGHT, Panel, Sheet, gray_pens, render_sheet, tile_image

    if args.sample_every < 1:
        raise SystemExit(tr("--sample-every must be greater than zero"))

    read_level_names(args.level_name)
    sessions = load_cps2_sessions(args.sessions)
    session = sessions[0]
    cps1 = session.manifest.get("family") == "cps1"
    from .boards import capcom_cps1

    if cps1:
        # CPS-1: same graphics and sheets, the sprite list item and the game's CPS-B / bank mapper (capcom_cps1)
        board = capcom_cps1.board_for_session(session)
        if not board.config.supported:
            raise SystemExit(tr("{set}: CPS-1 bootleg or hack that MAME draws with special corrections; not supported "
                                "yet").format(set=session.manifest.get("setname")))
    family_label = "CPS-1" if cps1 else "CPS-2"
    report_name = "cps1_report.json" if cps1 else "cps2_report.json"
    previous = previous_cps2_report(args, sessions, report_name) if args.sprites_only else None
    graphics = session.region(board.GFX_REGION)
    decoded = gfx.decode(graphics, board.SPRITE_LAYOUT)
    nonempty = np.any(decoded != board.TRANSPARENT, axis=(1, 2))
    if cps1:
        # join the entries of one object (a character drawn tile by tile): holes of its grid = an empty ROM tile
        empty = np.flatnonzero(~nonempty)
        board.empty_code = int(empty[0]) if empty.size else None
    else:
        from . import cps2_grouping

        setname, parent = str(session.manifest.get("setname")), session.manifest.get("parent")
        board = cps2_grouping.Cps2Board(decoded, nonempty, args.grouping or cps2_grouping.profile_grouping(setname, parent),
                                        capcom_cps1.profile_linked_colors(setname, parent))
    fixes = game_fixes(str(session.manifest.get("setname")), session.manifest.get("parent"))
    if fixes:
        board.fixer = SpriteFixer(fixes, lambda tile: bool(nonempty[tile % len(nonempty)]))
    sprite_index = IndexBuilder(sessions, lambda tile: bool(nonempty[tile % len(nonempty)]))
    sprite_index.rotation = orientation.rotation_of(session.manifest)   # the sprites are shown as on the cabinet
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
    if not cps1 and board.grouping == cps2_grouping.GROUPING_AUTO:
        board.choose_grouping(cps2_object_frames(sessions, args.sample_every, cps2_grouping.AUTO_FRAMES))
    contact = board.grouping == capcom_cps1.GROUPING_CONTACT
    placed_patterns: dict[tuple, list] = {}     # contact grouping: the tiles of each pattern...
    whole_patterns: set[tuple] = set()          # ...and the patterns seen whole inside the screen
    level_maps = [with_tour_attract(current, session_levels(current, args.level_read)) for current in sessions]
    if any(levels is not None and tour_start_frame(current) is not None
           for current, levels in zip(sessions, level_maps)):
        LEVEL_NAMES.setdefault(ATTRACT_LEVEL_NUMBER, "attract")
    if contact and not cps1:
        screen = session.manifest["screen"]
        board.learn_poses(cps2_object_frames(sessions, args.sample_every), int(screen["width"]), int(screen["height"]))
    elif contact:
        def sprite_lists():
            for current in sessions:
                lists = current.item_frames(capcom_cps1.SPRITE_LIST_ITEM)
                saved = isinstance(lists, SparseShareFrames)
                indexes = lists.frame_indexes() if saved else range(len(lists))
                for index in indexes[::max(1, args.sample_every // (lists.every if saved else 1))]:
                    yield lists[index]

        screen = sessions[0].manifest["screen"]
        board.learn_poses(sprite_lists(), nonempty, int(screen["width"]), int(screen["height"]))
    session_records = []
    for number, (current, palette_map, levels) in enumerate(zip(sessions, palette_maps, level_maps)):
        if cps1:
            object_rams = [current.item_frames(capcom_cps1.SPRITE_LIST_ITEM)]
            output_frames = bank_watch = None
        else:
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
            frame_objects = []      # for the index of the sheets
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
                sprites = (
                    board.sprite_objects(ram_frames[frame_index])
                    if cps1
                    else board.sprite_objects(ram_frames[frame_index], output_registers)
                )
                for sprite, sprite_group in sprites:
                    codes = tuple(code % len(decoded) for code in sprite.tile_codes)
                    palette_base = sprite.color_group * board.COLOR_GRANULARITY
                    has_palette = (
                        palette_id >= 0
                        and palette_base + board.COLOR_GRANULARITY <= palette_width
                    )
                    offsets = [part[2] for part in sprite.parts] or [0] * len(codes)
                    for code, offset in zip(codes, offsets):
                        if nonempty[code]:
                            group = (sprite.color_group + offset) & 0x1F
                            observed_groups.setdefault(code, set()).add(group)
                            if has_palette:
                                options = palette_options.setdefault(code, Counter())
                                options[(group, palette_id)] += 1

                    if not any(nonempty[code] for code in codes):
                        continue
                    pattern = (
                        sprite.width,
                        sprite.height,
                        codes,
                        sprite.flip_x,
                        sprite.flip_y,
                        sprite.parts,
                    )
                    sprite_patterns.setdefault(pattern, (sprite, codes))
                    frame_objects.append((pattern, sprite_group, sprite.color_group))
                    if contact and pattern not in whole_patterns:
                        if pattern not in placed_patterns:
                            placed_patterns[pattern] = capcom_cps1.placed_tiles(sprite, codes, nonempty)
                        screen = current.manifest["screen"]
                        if capcom_cps1.whole_on_screen(sprite, placed_patterns[pattern], int(screen["width"]),
                                                       int(screen["height"])):
                            whole_patterns.add(pattern)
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
            if frame_objects:
                sprite_index.add_frame(number, int(frame_index), local_palette, frame_objects)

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

    cut = capcom_cps1.cut_patterns(placed_patterns, whole_patterns) if contact else set()
    for pattern in cut:         # cut by the edge of the screen, seen complete elsewhere
        del sprite_patterns[pattern]

    output = cps2_out_dir(args, sessions)
    remove_cps2_published_sheets(output, previous is not None)
    gray = gray_pens(16)
    page_size = 4096
    cols = 64
    sheet_files = []
    rom_sheets = list(previous["rom_sheets"]) if previous else []
    sheet_files.extend(rom_sheets)
    total_nonempty = int(nonempty.sum())
    total_observed = sum(1 for code in observed_groups if nonempty[code])
    total_frames = sum(record["frames"] for record in session_records)
    for page_start in range(0, 0 if previous else len(decoded), page_size):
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
        ).save(output / filename, compress_level=PNG_LEVEL)
        sheet_files.append(filename)
        rom_sheets.append(filename)

    def render_object(codes, width, height, flip_x, flip_y, color_group, palette_id, parts=()):
        """A grid of width x height tiles of one colour group, or with `parts` tiles at pixel offsets, each with its
        colour group offset and, if they are not all flipped alike, its flip bits relative to flip_x / flip_y (CPS-1
        contact grouping and corrections); the first tile is on top, as in the sprite list of the hardware."""
        def pens_of(group):
            if palette_id < 0:
                return gray
            base = group * board.COLOR_GRANULARITY
            return palettes[palette_id][base:base + board.COLOR_GRANULARITY]

        image = np.zeros((height * 16, width * 16), dtype=np.uint32)
        for index in reversed(range(len(codes))):
            pixels = decoded[codes[index]]
            flips = parts[index][3] if parts and len(parts[index]) > 3 else 0
            if flip_x != bool(flips & 1):
                pixels = np.fliplr(pixels)
            if flip_y != bool(flips & 2):
                pixels = np.flipud(pixels)
            if parts:
                x, y, offset = parts[index][:3]
                tile = tile_image(pixels, pens_of((color_group + offset) & 0x1F), board.TRANSPARENT)
                area = image[y:y + 16, x:x + 16]
                opaque = pixels != board.TRANSPARENT
                area[opaque] = tile[opaque]
                continue
            tile = tile_image(pixels, pens_of(color_group), board.TRANSPARENT)
            tile_y, tile_x = divmod(index, width)
            image[tile_y * 16:(tile_y + 1) * 16, tile_x * 16:(tile_x + 1) * 16] = tile
        return image

    pattern_records = []
    for pattern in sorted(sprite_patterns, key=lambda item: rom_order(item, sprite_patterns[item][1], nonempty)):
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
                sprite.parts,
            )
            image = np.ascontiguousarray(orientation.turn(image, sprite_index.rotation))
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
                "ref": sprite_index.numbers[pattern],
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
                cps2_grouped_sheet(records, cols, title, args.scale, coverage, Path(variant_name).name,
                                   family_label),
                output,
                grouped_name,
                sprite_index.files,
            )
            grouped_sheets.extend(written)
            sheet_files.extend(written)
            files = list(written)
            variant_sheet = cps2_variant_sheet(records, cols, title, args.scale, Path(grouped_name).name,
                                               family_label)
            if variant_sheet is not None:
                written = save_sheet_pages(variant_sheet, output, variant_name, sprite_index.files)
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
    if previous:        # corrections change the objects only: the published backgrounds stay as they are
        tilemap_sheets, tilemap_report = list(previous["tilemap_sheets"]), previous["tilemaps"]
        sheet_files.extend(tilemap_sheets)
    elif any(cps2_tilemaps.session_has_tilemap_samples(current) for current in sessions):
        tile_graphics = board.Cps2TileGraphics(
            scroll1=gfx.decode(graphics, board.SCROLL1_LAYOUT),
            scroll1_right=gfx.decode(graphics, board.SCROLL1_RIGHT_LAYOUT),
            scroll2=decoded,
            scroll3=gfx.decode(graphics, board.SCROLL3_LAYOUT),
        )
        usage = cps2_tilemaps.collect_tilemap_usage(sessions, palette_maps, tile_graphics, level_maps, board)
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
                    tile_graphics, layer, usage.counts[layer], palettes, title, args.scale, stable_palettes, selected,
                    board,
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

    scene_validation = previous["scene_validation"] if previous else None
    if args.validate and not previous:
        scene_validation = {}
        for current in sessions:
            if not cps2_tilemaps.session_has_tilemap_samples(current):
                scene_validation[current.path.name] = {"status": "unavailable", "reason": "no_gfxram_samples"}
                continue
            validation_dir = output / f"validation_{current.path.name}"
            if cps1:
                result = capcom_cps1.validate_session(current)
                validation_dir.mkdir(parents=True, exist_ok=True)
                (validation_dir / "cps1_validation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                pixels = result["screen_pixels"]
                scene_validation[current.path.name] = {
                    "status": result["status"],
                    "screenshots_validated": result["screenshots_validated"],
                    "exact_rgb_matches": result["exact_rgb_matches"],
                    "screen_pixels": pixels,
                    "match_pct": round(100 * result["exact_rgb_matches"] / pixels, 4) if pixels else 0.0,
                    "report": str(validation_dir / "cps1_validation.json"),
                }
                continue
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
        "sheet_settings": cps2_sheet_settings(args),
        "rotation": sprite_index.rotation,      # of the sprites; the background tiles stay in ROM order
        "sampled_frames": sum(record["sampled_frames"] for record in session_records),
        "palette_versions": len(palettes),
        "min_palette_frames": args.min_palette_frames,
        "stable_palette_versions": (
            sorted(f"P{palette_id}" for palette_id in stable_palettes) if stable_palettes is not None else None
        ),
        # session and local id of every PN (captions of the variant sheets): one entry per palette, tens of
        # thousands in a long batch, so compact arrays in the work folder (read with load_cps2_palette_origins)
        "palette_version_origins_file": CPS2_PALETTE_ORIGINS,
        "graphics_region": board.GFX_REGION,
        "graphics_bytes": int(graphics.size),
        "sprite_elements": int(len(decoded)),
        "nonempty_elements": int(nonempty.sum()),
        "observed_nonempty_elements": len(observed_groups),
        "observed_object_patterns": len(pattern_records),
        "observed_object_samples": int(sum(sprite_usage.values())),
        "patterns_with_palette_variants": sum(
            len(record["variants"]) > 1 for record in pattern_records
        ),
        "observed_object_visual_variants": sum(
            len(record["variants"]) for record in pattern_records
        ),
        **({"family": "cps1", "sprite_list_item": capcom_cps1.SPRITE_LIST_ITEM,
            "cps1_config": board.config.setname} if cps1 else {
            "object_grouping": board.grouping,
            "object_ram_word_endianness": "big",
            "object_ram_banks": list(board.OBJECT_RAM_SHARES),
            "object_ram_bank_watch": [f"0x{address:06X}" for address in board.OBJECT_RAM_BANK_WATCH],
        }),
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
    sprite_index.save(output / INDEX_FILE, fixes)
    save_cps2_palette_origins(output / CPS2_PALETTE_ORIGINS, palette_origins)
    (output / report_name).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    # --out alone = a run in a folder of one's choice: it must not replace the sheets published in the project
    # output (it did, and a test batch deleted a game's published sheets); --output-root still publishes
    published_sheets = None if args.out and not args.output_root else publish_cps2_sheets(
        output,
        session,
        # ROM pages are diagnostic (raw ROM, shared with the scroll layers): they stay in the work folder only
        grouped_sheets + variant_sheets + ([] if previous else tilemap_sheets) + [report_name, INDEX_FILE],
        cps2_publish_dir(args, session),
        sprites_only=previous is not None,
    )
    print(tr("{family}: {tiles} tiles and {patterns} object patterns rebuilt; {sheets} sheets generated").format(
        family=family_label, tiles=report['observed_nonempty_elements'], patterns=report['observed_object_patterns'], sheets=len(sheet_files)))
    if board.fixer is not None:
        print(tr("sprite corrections: {used} of {total} found in these sessions").format(
            used=len(board.fixer.hits), total=len(fixes)))
    print(tr("output in {folder}").format(folder=output))
    if published_sheets is not None and (grouped_sheets or variant_sheets):
        print(tr("grouped and variant sheets copied to {folder}").format(folder=published_sheets))


NEOGEO_REPORT = "neogeo_report.json"
NEOGEO_MODE_READ = "user_mode"


def remove_neogeo_published_sheets(directory: Path, sprites_only: bool = False, keep: set = frozenset()) -> None:
    """Delete the sheets an earlier `neogeo` run wrote (root and level folders; `work` is left alone);
    `sprites_only`: the background sheets stay, and the ones in `keep` (names relative to `directory`)."""
    if not directory.is_dir():
        return
    pattern = "sheet_sprites*.png" if sprites_only else "sheet_*.png"
    for path in [*directory.glob(pattern), *directory.glob(INDEX_FILE)]:
        if path.name not in keep:
            path.unlink()
    for folder in directory.iterdir():
        if folder.is_dir() and folder.name != "work":
            for path in folder.glob(pattern):
                if f"{folder.name}/{path.name}" not in keep:
                    path.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()


def previous_neogeo_report(args, output: Path, sessions: list[Session], name: str, settings: dict) -> dict | None:
    """For --sprites-only, as `previous_cps2_report`; also for the Mega Drive."""
    try:
        report = json.loads((output / name).read_text(encoding="utf-8"))
        same = ([record["session"] for record in report["sessions"]] == [current.path.name for current in sessions]
                and report["sheet_settings"] == settings
                and all((output / name).is_file() for name in neogeo_scenery_files(report)))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return report if same else None


def neogeo_kept_sheets(previous: dict, output: Path, digests: dict[str, str]) -> dict[str, dict]:
    """{level folder ("all" without levels): {sheet: its entry of the sheet index}} of the levels whose sprites are
    the same as in the published sheets."""
    index = SheetIndex.load(output)
    if index is None:
        return {}
    levels = previous.get("levels") or {"all": previous}
    kept = {}
    for folder, digest in digests.items():
        if levels.get(folder, {}).get("sprites_digest") != digest:
            continue
        found = {name: sheet for name, sheet in index.sheets.items()
                 if folder == "all" or name.startswith(f"{folder}/")}
        if found and all((output / name).is_file() for name in found):
            kept[folder] = found
    return kept


def neogeo_sheet_settings(args) -> dict:
    return {"scale": args.scale, "sample_every": args.sample_every, "level_read": args.level_read,
            "level_names": list(args.level_name or [])}


def neogeo_scenery_files(report: dict) -> list[str]:
    """The sheets that do not show sprites."""
    return [name for name in report["files"] if not Path(name).name.startswith("sheet_sprites")]


def cmd_neogeo(args) -> None:
    import time

    from .boards import snk_neogeo as ng
    from . import neogeo_fixes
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
    output = Path(args.output_root or ROOT / "output") / str(setname) / "sprites"
    previous = (previous_neogeo_report(args, output, sessions, NEOGEO_REPORT, neogeo_sheet_settings(args))
                if args.sprites_only else None)
    scan_file = output / "work" / neogeo_fixes.SCAN_FILE
    scan_key = neogeo_fixes.scan_key(sessions, args.sample_every)
    scan = neogeo_fixes.load_scan(scan_file, scan_key) if previous else None
    if scan is None:
        scan = sheets.scan_sessions(sessions, graphics, args.sample_every)
        neogeo_fixes.save_scan(scan_file, scan_key, scan)
    fixes = game_fixes(str(setname), sessions[0].manifest.get("parent"))
    fixer = neogeo_fixes.NeoGeoFixer(fixes) if fixes else None
    sprite_index = neogeo_fixes.NeoGeoIndexBuilder(sessions, scan)
    collections = sheets.collect_scan(scan, sessions, levels if args.level_read else None,
                                      modes if args.level_read else None, fixer, sprite_index)
    if args.level_read:
        sheets.keep_lowest_level(collections)
    contained = sum(sheets.drop_contained(collection.objects) for collection in collections.values())
    print(tr("Neo Geo: {count} partial objects absorbed by bigger objects").format(count=contained))
    if fixer is not None:
        for collection in collections.values():
            collection.discarded = fixer.discarded(collection.objects)
    output.mkdir(parents=True, exist_ok=True)
    # after a correction the levels where nothing changes keep their sheets
    digests = {level: sprite_index.level_digest(collection) for level, collection in collections.items()}
    kept = neogeo_kept_sheets(previous, output, {level_label(level) if args.level_read else "all": digest
                                                 for level, digest in digests.items()}) if previous else {}
    remove_neogeo_published_sheets(output, previous is not None, {name for sheets_ in kept.values() for name in sheets_})
    nonempty = int((~sheets.empty_tile_mask(graphics)).sum())
    observed = previous["rom_tile_coverage"]["observed"] if previous else len(scan.observed)
    coverage = f"Sprite ROM tiles observed: {observed}/{nonempty} ({100 * observed / max(nonempty, 1):.1f}%)."
    title = str(sessions[0].manifest.get("setname"))
    files, level_report = [], {}
    previous_levels = (previous.get("levels") or {"all": previous}) if previous else {}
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
        unchanged = kept.get(folder or "all")
        if unchanged:
            sprite_index.files.update(unchanged)
            files += unchanged
        else:
            for name, sheet in sheets.objects_sheets(collection, graphics, heading, args.scale, [coverage],
                                                     sprite_index.numbers):
                files += save_sheet_pages(sheet, output, f"{prefix}{name}", sprite_index.files)
        if previous is None:
            for name, sheet in sheets.scenery_sheets(collection, graphics, heading, args.scale):
                files += save_sheet_pages(sheet, output, f"{prefix}{name}")
        for layout in collection.discarded:
            del collection.objects[layout]
        level_report[folder or "all"] = {
            "level": level, "frames": collection.frames, "objects": len(collection.objects),
            "objects_with_colour_variants": sum(len(r.colours) > 1 for r in collection.objects.values()),
            "sprites_digest": digests[level],
            "scenery_columns": previous_levels.get(folder or "all", {}).get("scenery_columns", 0) if previous
            else len(collection.scenery),
        }
    if previous:
        files += neogeo_scenery_files(previous)
    sprite_index.save(output / INDEX_FILE, fixes)
    validation = previous["scene_validation"] if previous else {}
    if args.validate and not previous:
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
        "scenery_columns": sum(entry["scenery_columns"] for entry in level_report.values()),
        "rom_tile_coverage": {"observed": observed, "nonempty": nonempty},
        "sheet_settings": neogeo_sheet_settings(args),
        "levels": level_report if args.level_read else {},
        **({} if args.level_read else {"sprites_digest": level_report.get("all", {}).get("sprites_digest")}),
        "files": files,
        "scene_validation": validation,
        "elapsed_seconds": round(time.time() - started, 1),
    }
    (output / NEOGEO_REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(tr("Neo Geo: {objects} objects, {scenery} background columns, ROM tiles seen {observed}/{nonempty}; "
             "{files} sheets in {folder}").format(objects=report['observed_objects'], scenery=report['scenery_columns'],
                                                 observed=observed, nonempty=nonempty, files=len(files), folder=output))
    if fixer is not None:
        print(tr("sprite corrections: {used} of {total} found in these sessions").format(
            used=len(fixer.hits), total=len(fixes)))


def cmd_pack_session(args) -> None:
    """Compress sessions to format v2 (each packed file is read back and compared before the raw one goes)."""
    from .progress import ProgressReporter
    from .session_pack import pack_session

    total_before = total_after = 0
    for path in args.sessions:
        reporter = None

        def progress(done: int, total: int, path=path) -> None:
            nonlocal reporter
            if reporter is None:
                reporter = ProgressReporter(total, tr("Compressing {name}: files").format(name=Path(path).name))
            reporter.advance(done - reporter.done)

        before, after = pack_session(Path(path), progress=progress)
        total_before += before
        total_after += after
        if before:
            print(tr("{name}: {before} -> {after}").format(
                name=Path(path).name, before=_megabytes(before), after=_megabytes(after)))
        else:
            print(tr("{name}: already compressed").format(name=Path(path).name))
    if len(args.sessions) > 1 and total_before:
        print(tr("Total: {before} -> {after}").format(before=_megabytes(total_before), after=_megabytes(total_after)))


def _megabytes(size: int) -> str:
    return f"{size / 1e6:,.1f} MB"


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


MEGADRIVE_REPORT = "megadrive_report.json"


def cmd_megadrive(args) -> None:
    """Mega Drive sheets: objects (grouped sprites, identified by their pixels) and the tiles of the planes."""
    import time

    from .boards import sega_megadrive as md
    from . import megadrive_fixes
    from . import megadrive_sheets as sheets

    started = time.time()
    sessions = []
    for path in args.sessions:
        current = Session.load(path)
        missing = [tag for tag in md.SESSION_ITEMS if not current.has_item(tag)]
        if missing:
            raise SystemExit(tr("{session}: Mega Drive data missing {items}; capture with the updated plugin").format(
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
    levels = [session_levels(current, args.level_read) for current in sessions]
    if args.level_read and all(level is None for level in levels):
        raise SystemExit(tr("No session contains the read {read!r}").format(read=args.level_read))
    grouping = args.grouping or sheets.profile_grouping(str(setname))
    output = Path(args.output_root or ROOT / "output") / str(setname) / "sprites"
    settings = {**neogeo_sheet_settings(args), "object_grouping": grouping}
    previous = (previous_neogeo_report(args, output, sessions, MEGADRIVE_REPORT, settings)
                if args.sprites_only else None)
    fixes = game_fixes(str(setname), sessions[0].manifest.get("parent"))
    fixer = megadrive_fixes.MegaDriveFixer(fixes) if fixes else None
    codes = megadrive_fixes.TileCodes()
    sprite_index = megadrive_fixes.MegaDriveIndexBuilder(sessions, codes)
    counters = sheets.Counters()
    collections = sheets.collect(sessions, args.sample_every, levels if args.level_read else None, grouping,
                                 codes, fixer, sprite_index, planes=previous is None, counters=counters)
    if args.level_read:
        sheets.keep_lowest_level(collections)
    values = counters.drop(collections)
    if values:
        print(tr("Mega Drive: {count} values of running numbers left out (one is kept)").format(count=values))
    contained = sum(sheets.drop_contained(collection.objects) for collection in collections.values())
    print(tr("Mega Drive: {count} partial objects absorbed by bigger objects").format(count=contained))
    if fixer is not None:
        for collection in collections.values():
            collection.discarded = fixer.discarded(collection.objects)
    output.mkdir(parents=True, exist_ok=True)
    remove_neogeo_published_sheets(output, previous is not None)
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
        heading = f"{setname} {level_title(level)}" if args.level_read else str(setname)
        for name, sheet in sheets.objects_sheets(collection, heading, args.scale, [], grouping, sprite_index.numbers):
            files += save_sheet_pages(sheet, output, f"{prefix}{name}", sprite_index.files)
        for name, sheet in sheets.plane_sheets(collection, heading, args.scale):
            files += save_sheet_pages(sheet, output, f"{prefix}{name}")
        level_report[folder or "all"] = {
            "level": level, "frames": collection.frames, "objects": len(collection.objects) - len(collection.discarded),
            "plane_tiles": (previous["levels"].get(folder, {}).get("plane_tiles", {}) if previous
                            else {plane: len(records) for plane, records in collection.planes.items()}),
        }
    if previous:
        files += neogeo_scenery_files(previous)
    sprite_index.save(output / INDEX_FILE, fixes)
    validation = previous["scene_validation"] if previous else {}
    if args.validate and not previous:
        for current in sessions:
            validation[current.path.name] = entry = md.validate_session(current)
            share = entry["exact_rgb_matches"] / max(entry["screen_pixels"], 1)
            print(tr("{session}: Mega Drive scene {percent}% over {shots} screenshots").format(
                session=current.path.name, percent=f"{100 * share:.2f}", shots=entry['screenshots_validated']))
    plane_tiles: dict = {}
    for collection in collections.values():
        for plane, records in collection.planes.items():
            plane_tiles[plane] = plane_tiles.get(plane, 0) + len(records)
    if previous:
        plane_tiles = previous["plane_tiles"]
    report = {
        "setname": setname,
        "sessions": [{"session": current.path.name, "frames": current.nframes} for current in sessions],
        "sample_every": args.sample_every,
        "object_grouping": grouping,
        "sheet_settings": settings,
        "counter_values_left_out": values,
        "observed_objects": sum(entry["objects"] for entry in level_report.values()),
        "objects_with_colour_variants": sum(
            sum(len(r.colours) > 1 for r in c.objects.values()) for c in collections.values()),
        "plane_tiles": plane_tiles,
        "levels": level_report if args.level_read else {},
        "files": files,
        "scene_validation": validation,
        "elapsed_seconds": round(time.time() - started, 1),
    }
    (output / MEGADRIVE_REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(tr("Mega Drive: {objects} objects, background tiles {tiles}; {files} sheets in {folder}").format(
        objects=report["observed_objects"], tiles=sum(plane_tiles.values()), files=len(files), folder=output))
    if fixer is not None:
        print(tr("sprite corrections: {used} of {total} found in these sessions").format(
            used=len(fixer.hits), total=len(fixes)))


def cmd_megadrive_validate(args) -> None:
    from .boards.sega_megadrive import validate_session

    for path in args.sessions:
        session = Session.load(path)
        report = validate_session(session, args.limit, args.mismatches)
        share = report["exact_rgb_matches"] / report["screen_pixels"] if report["screen_pixels"] else 0.0
        print(tr("{session}: {share} identical pixels on {shots} screenshots ({exact} exact, {missing} without VRAM)")
              .format(session=session.path.name, share=f"{share:.4%}", shots=report["screenshots_validated"],
                      exact=report["exact_screenshots"], missing=report["screenshots_skipped_without_vram"]))
        for item in report["worst"]:
            print(f"  frame {item['frame']}: {item['match']:.4%}")
        (session.path / "megadrive_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def cmd_cps1_validate(args) -> None:
    from .boards.capcom_cps1 import validate_session

    for path in args.sessions:
        session = Session.load(path)
        report = validate_session(session, args.limit, args.mismatches)
        share = report["exact_rgb_matches"] / report["screen_pixels"] if report["screen_pixels"] else 0.0
        print(tr("{session}: {share} identical pixels on {shots} screenshots ({exact} exact, {missing} without the "
                 "captured state)").format(session=session.path.name, share=f"{share:.4%}",
                                           shots=report["screenshots_validated"], exact=report["exact_screenshots"],
                                           missing=report["screenshots_skipped_without_state"]))
        for item in report["worst"]:
            print(f"  frame {item['frame']}: {item['match']:.4%}")
        (session.path / "cps1_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def cmd_animations(args) -> None:
    """Animations found automatically in dense captures, with their reasons for doubt (pysg/animation_studio.py)."""
    import time

    from . import animation_studio as studio

    started = time.time()
    root = Path(args.output_root or ROOT / "output")
    for path in args.sessions:
        current = Session.load(path)
        counts = studio.find_proposals(current, root, args.scale, args.fps, args.max, args.min_count)
        print(tr("{session}: {cycles} cycles, {actions} actions, {parts} part cycles, {shots} one-shot animations in "
                 "{folder}").format(session=current.path.name, cycles=counts["cycles"], actions=counts["actions"],
                                    parts=counts["part_cycles"], shots=counts["one_shots"],
                                    folder=studio.session_folder(current, root) / studio.PROPOSALS), flush=True)
    print(tr("Duration: {seconds:.0f} s").format(seconds=time.time() - started))


def cmd_animation_track(args) -> None:
    """The poses of the object clicked on a frame of a dense capture, in time order (track.json)."""
    from . import animation_studio as studio

    path = studio.track_poses(Session.load(args.session), args.frame, args.x, args.y,
                              Path(args.output_root or ROOT / "output"))
    data = studio.load_track(path)
    print(tr("{poses} poses in {runs} steps: {path}").format(poses=len(data["poses"]), runs=len(data["runs"]),
                                                             path=path))


def cmd_animation_export(args) -> None:
    """An animation made of chosen steps of a track: animated PNG, strip and JSON."""
    from . import animation_studio as studio

    runs = []
    for part in args.steps.split(","):
        first, _, last = part.partition("-")
        runs += list(range(int(first), int(last or first) + 1))
    for path in studio.export_animation(Path(args.track), runs, args.name, args.scale, args.fps):
        print(path)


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


def cmd_cps1_audio_setup(args) -> None:
    from .cps1_audio import setup_cps1_audio
    from .cps2_audio import AudioSetupError

    try:
        game_dir = Path(args.dir) if args.dir else game_data.local_game_dir(args.setname)
        result = setup_cps1_audio(args.setname, Path(args.m1), game_dir, args.parent, scan=not args.no_scan)
    except AudioSetupError as exc:
        raise SystemExit(tr("{setname}: {family} audio configuration not possible: {error}").format(
            setname=args.setname, family="CPS-1", error=exc)) from exc
    if result["status"] == "manual":
        print(tr("{setname}: hand-written audio configuration already present ({path})").format(
            setname=args.setname, path=result['config']))
    elif result["qsound"]:
        print(tr("{setname}: CPS-1 QSound audio configured (stop {stop}); {tracks} tracks from the M1 list").format(
            setname=args.setname, stop=result['config']['stop'], tracks=result['tracks']))
    else:
        print(tr("{setname}: CPS-1 audio configured (command {address}, stop {stop}); {tracks} tracks from the M1 "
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
    cps2.add_argument("--grouping", choices=("auto", "blocks", "contact"), default=None,
                      help="CPS-2: one sprite per object RAM block or whole characters (default: the game profile's "
                           "graphics_options.object_grouping, or auto = the one with fewer different pictures)")
    cps2.add_argument(
        "--sprites-only",
        action="store_true",
        help="make only the object sheets again (after a sprite correction) and keep the published background sheets "
        "and validation, if they come from the same sessions and settings",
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
    cps1_audio = sub.add_parser(
        "cps1-audio-setup",
        help="CPS-1: generate the sound-test config (local/<set>/sound.json + tracks.txt): BridgeM1 tracks and stop "
        "+ scan of every other code as a sound effect",
    )
    cps1_audio.add_argument("setname")
    cps1_audio.add_argument("--m1", required=True, help="BridgeM1 folder (m1.xml, lists\\en)")
    cps1_audio.add_argument("--parent", help="parent set, used when the clone has no list of its own")
    cps1_audio.add_argument("--dir", help="destination game folder (default: local/<set>)")
    cps1_audio.add_argument("--no-scan", action="store_true", help="only the listed tracks, no effect scan")
    cps1_audio.set_defaults(func=cmd_cps1_audio_setup)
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
    an = sub.add_parser("animations", help="animations found in dense captures (VRAM at every frame), with their "
                        "reasons for doubt; output in <root>/<set>/animations/<session>/proposals")
    an.add_argument("sessions", nargs="+")
    an.add_argument("--output-root", help="output folder (default: output)")
    an.add_argument("--scale", type=int, default=2)
    an.add_argument("--fps", type=float, default=None,
                    help="frames per second of the game (durations); default: the screen refresh of the session")
    an.add_argument("--max", type=int, default=200, help="at most N animations per kind and session")
    an.add_argument("--min-count", type=int, default=1, help="animations seen fewer times are left out")
    an.set_defaults(func=cmd_animations)
    at = sub.add_parser("animation-track", help="poses of the object at x,y on a frame of a dense capture")
    at.add_argument("session")
    at.add_argument("--frame", type=int, required=True, help="frame number of the screenshot (from 1)")
    at.add_argument("--x", type=int, required=True, help="screen pixel")
    at.add_argument("--y", type=int, required=True, help="screen pixel")
    at.add_argument("--output-root", help="output folder (default: output)")
    at.set_defaults(func=cmd_animation_track)
    ae = sub.add_parser("animation-export", help="animated PNG, strip and JSON from chosen steps of a track")
    ae.add_argument("track", help="track.json written by animation-track")
    ae.add_argument("--steps", required=True, help="steps (runs) in order, e.g. 0-5,8")
    ae.add_argument("--name", required=True)
    ae.add_argument("--scale", type=int, default=2)
    ae.add_argument("--fps", type=float, default=None, help="default: the frame rate saved in the track")
    ae.set_defaults(func=cmd_animation_export)
    fnt = sub.add_parser("fonts", help="Neo Geo, CPS-1, CPS-2: fonts of the text layer (bitmap fonts with a preview)")
    fnt.add_argument("sessions", nargs="+")
    fnt.add_argument("--output-root", help="output folder (fonts in <root>\\<set>\\fonts)")
    fnt.add_argument("--scale", type=int, default=3, help="zoom of the sheet of the characters")
    fnt.add_argument("--sample-every", type=int, default=1, help="Neo Geo: use one saved VRAM frame every N")
    fnt.add_argument("--mame", default=str(orientation.mame_folder()),
                     help="MAME folder: tells if the monitor of the game is turned, for captures that do not")
    fnt.set_defaults(func=cmd_fonts)
    mps = sub.add_parser("maps", help="CPS-1, CPS-2: maps of the levels from the scroll layers")
    mps.add_argument("sessions", nargs="+")
    mps.add_argument("--output-root", help="output folder (maps in <root>\\<set>\\maps)")
    mps.add_argument("--level-read", help="per-frame CPU read with the level number - 1 (plugin 'reads')")
    mps.add_argument("--level-name", action="append", help="folder name of a level, e.g. 8=tutorial")
    mps.add_argument("--mame", default=str(orientation.mame_folder()),
                     help="MAME folder: tells if the monitor of the game is turned, for captures that do not")
    mps.set_defaults(func=cmd_maps)
    ngs = sub.add_parser("neogeo", help="Neo Geo: sheets of observed objects and scenery columns")
    ngs.add_argument("sessions", nargs="+")
    ngs.add_argument("--output-root", help="output folder (sheets in <root>\\<set>\\sprites)")
    ngs.add_argument("--scale", type=int, default=2)
    ngs.add_argument("--sample-every", type=int, default=1, help="use one saved VRAM frame every N")
    ngs.add_argument("--level-read", help="per-frame CPU read with the level number - 1 (plugin 'reads')")
    ngs.add_argument("--level-name", action="append", help="folder name of a level, e.g. 8=tutorial")
    ngs.add_argument("--validate", action="store_true", help="also validate the scene against the screenshots")
    ngs.add_argument("--sprites-only", action="store_true",
                     help="after a correction: keep the published backgrounds and the validation when they come from "
                          "the same sessions and settings")
    ngs.set_defaults(func=cmd_neogeo)
    ngv = sub.add_parser("neogeo-validate", help="Neo Geo: render the captured frames and compare with the screenshots")
    ngv.add_argument("sessions", nargs="+")
    ngv.add_argument("--limit", type=int, help="at most N screenshots per session")
    ngv.add_argument("--mismatches", help="folder for side-by-side images of the screenshots that differ")
    ngv.set_defaults(func=cmd_neogeo_validate)
    mds = sub.add_parser("megadrive", help="Mega Drive: sheets of observed objects and plane tiles")
    mds.add_argument("sessions", nargs="+")
    mds.add_argument("--output-root", help="output folder (sheets in <root>\\<set>\\sprites)")
    mds.add_argument("--scale", type=int, default=2)
    mds.add_argument("--sample-every", type=int, default=1, help="use one saved VRAM frame every N")
    mds.add_argument("--level-read", help="per-frame CPU read with the level number - 1 (plugin 'reads')")
    mds.add_argument("--level-name", action="append", help="folder name of a level, e.g. 8=tutorial")
    mds.add_argument("--validate", action="store_true", help="also validate the scene against the screenshots")
    mds.add_argument("--grouping", choices=("vram_block", "contact", "owner"),
                     help="how sprites form one object (default: the game profile's graphics_options.object_grouping)")
    mds.add_argument("--sprites-only", action="store_true",
                     help="after a correction: keep the published backgrounds and the validation when they come from "
                          "the same sessions and settings")
    mds.set_defaults(func=cmd_megadrive)
    mdv = sub.add_parser("megadrive-validate",
                         help="Mega Drive: render the captured frames and compare with the screenshots")
    mdv.add_argument("sessions", nargs="+")
    mdv.add_argument("--limit", type=int, help="at most N screenshots per session")
    mdv.add_argument("--mismatches", help="folder for side-by-side images of the screenshots that differ")
    mdv.set_defaults(func=cmd_megadrive_validate)
    c1v = sub.add_parser("cps1-validate", help="CPS-1: render the captured frames and compare with the screenshots")
    c1v.add_argument("sessions", nargs="+")
    c1v.add_argument("--limit", type=int, help="at most N screenshots per session")
    c1v.add_argument("--mismatches", help="folder for side-by-side images of the screenshots that differ")
    c1v.set_defaults(func=cmd_cps1_validate)
    pack = sub.add_parser("pack-session", help="compress captured sessions (format v2, verified, raw files removed)")
    pack.add_argument("sessions", nargs="+")
    pack.set_defaults(func=cmd_pack_session)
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
