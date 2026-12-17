r"""Copies the results Arcadeology extracted from its own demo ROM into docs/img/demo, for the "Real output"
section of the website.

The demo ROM (arcadeology_demo) is a Neo Geo homebrew built with ngdevkit from its examples: CC0 art by the Open
Pixel Project and ansimuz, LGPL code. It is never material from commercial games, so its sheets and animations can be
shown on the site. The ROM itself is not distributed. It also writes hero.png, the animated picture at the top of the
site (and hero-still.png, its first frame, used by tools/make_social_preview.py and tools/make_social_images.py).

    .venv\Scripts\python.exe tools\make_site_demo.py --sprites output\arcadeology_demo\sprites
        --animations output\arcadeology_demo\animations\<stretch session>\proposals

The maps come from "Rebuild the maps" on the Demo capture, also on their own:

    .venv\Scripts\python.exe tools\make_site_demo.py --maps output\arcadeology_demo\maps\attract

The animations come from "Extract animations" on a stretch of the demo; the sprite sheets from "Generate sprite
sheets" on the Demo capture.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "img" / "demo"

# sprite sheets and scenery layers: source name -> name on the site
SHEETS = {
    "sheet_sprites_small.png": "sprites.png",
    "sheet_scenery_layer1.png": "scenery-sky.png",
    "sheet_scenery_layer2.png": "scenery-ground.png",
}
# reliable cycles of the report, in its order: walk and rest of the traveller and of his twin
CYCLE_NAMES = ["walk.png", "walk-twin.png", "idle.png", "idle-twin.png"]


def optimised_copy(source: Path, target: Path) -> None:
    """Static PNG: saved again with the best zlib level (the generator favours speed)."""
    with Image.open(source) as image:
        image.load()
        image.save(target, optimize=True)
    if target.stat().st_size > source.stat().st_size:
        shutil.copyfile(source, target)


GRID = (80, 80, 110)   # pysg.layout grid colour
HERO_COLUMNS = 5       # cells of the real sheet kept in the hero picture
HERO_TOP = 46          # first line of the panel title (the long legend above it is left out)


def cell_bounds(sheet: np.ndarray, row: int = 0) -> tuple[list[int], list[int]]:
    """Grid lines of a sprite sheet: x of the vertical lines of one panel row (cells of different rows need not
    line up), y of the horizontal lines (top and bottom of every row)."""
    grid = np.all(sheet[..., :3] == GRID, axis=2) & (sheet[..., 3] == 255)
    rows = [int(y) for y in np.nonzero(grid.sum(axis=1) > sheet.shape[1] // 4)[0]]
    top, bottom = rows[2 * row], rows[2 * row + 1]
    columns = [int(x) for x in np.nonzero(grid[top + 1:bottom].all(axis=0))[0]]
    return columns, rows


def animation_frames(path: Path) -> tuple[list[np.ndarray], list[int]]:
    """Frames (RGBA) and durations (ms) of an animated PNG, cropped to the box shared by all its frames."""
    frames, durations = [], []
    with Image.open(path) as image:
        for index in range(getattr(image, "n_frames", 1)):
            image.seek(index)
            frames.append(np.asarray(image.convert("RGBA")).copy())
            durations.append(int(image.info.get("duration", 83)))
    alpha = np.any([frame[..., 3] > 0 for frame in frames], axis=0)
    ys, xs = np.nonzero(alpha)
    return [frame[ys.min():ys.max() + 1, xs.min():xs.max() + 1] for frame in frames], durations


def make_hero(sheet_path: Path, walkers: list[Path], out: Path, scale: int = 2) -> None:
    """The hero picture of the site: the first cells of the real sprite sheet plus one wider column of the same grid
    where the walk cycles play (one walker per row). Animated PNG + a still copy (first frame) for the social
    previews."""
    sheet = np.asarray(Image.open(sheet_path).convert("RGBA"))
    columns, rows = cell_bounds(sheet)
    right = columns[2 * HERO_COLUMNS]  # left line of the first cell left out
    animations = [animation_frames(path) for path in walkers]
    width = max(frame.shape[1] for frames, _ in animations for frame in frames) + 4
    bottom = rows[len(walkers) * 2 - 1]
    base = sheet[HERO_TOP:bottom + 1, :right]
    # new column: left grid line, transparent cell with the horizontal grid lines, right grid line
    strip = np.zeros((base.shape[0], width + 2, 4), np.uint8)
    strip[:rows[0] - HERO_TOP] = sheet[HERO_TOP:rows[0], right:right + 1]  # panel title background
    line = np.array([*GRID, 255], np.uint8)
    for y in rows[:len(walkers) * 2]:
        strip[y - HERO_TOP] = line
    for row in range(len(walkers)):
        strip[rows[2 * row] - HERO_TOP:rows[2 * row + 1] - HERO_TOP + 1, [0, -1]] = line
    durations = animations[0][1]
    pictures = []
    for index in range(len(durations)):
        picture = np.concatenate([base, strip], axis=1)
        for row, (frames, _) in enumerate(animations):
            frame = frames[index % len(frames)]
            cell_bottom = rows[2 * row + 1] - HERO_TOP - 2
            y0 = cell_bottom - frame.shape[0] + 1
            x0 = right + 1 + (width - frame.shape[1]) // 2
            target = picture[y0:y0 + frame.shape[0], x0:x0 + frame.shape[1]]
            opaque = frame[..., 3:] > 0
            picture[y0:y0 + frame.shape[0], x0:x0 + frame.shape[1]] = np.where(opaque, frame, target)
        image = Image.fromarray(picture, "RGBA")
        pictures.append(image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST))
    pictures[0].save(out / "hero.png", save_all=True, append_images=pictures[1:], duration=durations, loop=0,
                     disposal=1, blend=0)
    pictures[0].save(out / "hero-still.png", optimize=True)
    print(f"hero.png: {pictures[0].width}x{pictures[0].height}, {len(pictures)} frames")


TAB_CELLS = (13, 19)   # cells of the real sheet shown in the Sprites tab vignette (other poses than the hero)


def make_tab_sheet(sheet_path: Path, out: Path) -> None:
    """A second crop of the real sprite sheet, for the Sprites tab vignette of tools/make_site_vignettes.py: the panel
    title, the row headers and the cells TAB_CELLS of the first two rows, each row cut along its own cells (a still
    picture, not upscaled: the vignette scales it)."""
    sheet = np.asarray(Image.open(sheet_path).convert("RGBA"))
    first, last = TAB_CELLS
    bands = []
    for row in range(2):
        columns, rows = cell_bounds(sheet, row)
        left, right = columns[2 * first], columns[2 * last - 1] + 1
        top, bottom = rows[2 * row], rows[2 * row + 1] + (2 if row == 0 else 1)  # first row: with the gap below
        bands.append(np.concatenate([sheet[top:bottom, :columns[0]], sheet[top:bottom, left:right]], axis=1))
    width = max(band.shape[1] for band in bands)
    bands = [np.pad(band, ((0, 0), (0, width - band.shape[1]), (0, 0))) for band in bands]
    title = sheet[HERO_TOP:rows[0], :width]
    picture = Image.fromarray(np.concatenate([title, *bands], axis=0), "RGBA")
    picture.save(out / "tab-sheet.png", optimize=True)
    print(f"tab-sheet.png: {picture.width}x{picture.height}")


# layers of the map: end of the source name -> name on the site
MAPS = {"main": "map-ground.png", "background": "map-mountains.png", "background2": "map-sky.png"}
TAB_MAP = (625, 998)   # stretch of the overview shown in the Maps tab vignette


def copy_maps(maps: Path, out: Path) -> None:
    """The map of every layer, and a stretch of the overview for the Maps tab of tools/make_site_vignettes.py."""
    for layer, target in MAPS.items():
        optimised_copy(maps / f"arcadeology_demo_attract_zone1_{layer}.png", out / target)
    with Image.open(maps / "arcadeology_demo_attract_zone1_all.png") as image:
        image.crop((TAB_MAP[0], 0, TAB_MAP[1], image.height)).save(out / "tab-map.png", optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sprites", type=Path, help="output\\arcadeology_demo\\sprites")
    parser.add_argument("--animations", type=Path,
                        help="the proposals folder of the demo stretch (with report.json)")
    parser.add_argument("--maps", type=Path, help="output\\arcadeology_demo\\maps\\attract")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if bool(args.sprites) != bool(args.animations) or not (args.sprites or args.maps):
        parser.error("give --sprites and --animations together, --maps, or all three")
    args.out.mkdir(parents=True, exist_ok=True)
    if args.maps:
        copy_maps(args.maps, args.out)
    if not args.sprites:
        return

    report = json.loads((args.animations / "report.json").read_text(encoding="utf-8"))
    cycles = [entry for entry in report.get("cycles", []) if entry.get("reliable")]
    if len(cycles) < len(CYCLE_NAMES):
        sys.exit(f"expected {len(CYCLE_NAMES)} reliable cycles, found {len(cycles)}")
    for source, target in SHEETS.items():
        optimised_copy(args.sprites / source, args.out / target)
    optimised_copy(args.animations / "sheet_cycles.png", args.out / "cycles-sheet.png")
    summary = {}
    for name, entry in zip(CYCLE_NAMES, cycles):
        # animated PNG: copied as it is (frame timing and transparency stay those of the game)
        shutil.copyfile(args.animations / entry["file"], args.out / name)
        summary[name] = {"poses": entry["poses"], "durations": entry["durations"], "count": entry.get("count")}
    make_hero(args.sprites / "sheet_sprites_small.png", [args.out / "walk.png", args.out / "walk-twin.png"], args.out)
    make_tab_sheet(args.sprites / "sheet_sprites_small.png", args.out)
    for path in sorted(args.out.iterdir()):
        print(f"{path.name}: {path.stat().st_size:,} bytes")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
