r"""Copies the results Arcadeology extracted from its own demo ROM into docs/img/demo, for the "Real output"
section of the website.

The demo ROM (arcadeology_demo) is a Neo Geo homebrew built with ngdevkit from its examples: CC0 art by the Open
Pixel Project and ansimuz, LGPL code. It is never material from commercial games, so its sheets and animations can be
shown on the site. The ROM itself is not distributed.

    .venv\Scripts\python.exe tools\make_site_demo.py --sprites output\arcadeology_demo\sprites
        --animations output\arcadeology_demo\animations\<stretch session>\proposals

The animations come from "Extract animations" on a stretch of the demo; the sprite sheets from "Generate sprite
sheets" on the Demo capture.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sprites", type=Path, required=True, help="output\\arcadeology_demo\\sprites")
    parser.add_argument("--animations", type=Path, required=True,
                        help="the proposals folder of the demo stretch (with report.json)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    report = json.loads((args.animations / "report.json").read_text(encoding="utf-8"))
    cycles = [entry for entry in report.get("cycles", []) if entry.get("reliable")]
    if len(cycles) < len(CYCLE_NAMES):
        sys.exit(f"expected {len(CYCLE_NAMES)} reliable cycles, found {len(cycles)}")
    args.out.mkdir(parents=True, exist_ok=True)
    for source, target in SHEETS.items():
        optimised_copy(args.sprites / source, args.out / target)
    optimised_copy(args.animations / "sheet_cycles.png", args.out / "cycles-sheet.png")
    summary = {}
    for name, entry in zip(CYCLE_NAMES, cycles):
        # animated PNG: copied as it is (frame timing and transparency stay those of the game)
        shutil.copyfile(args.animations / entry["file"], args.out / name)
        summary[name] = {"poses": entry["poses"], "durations": entry["durations"], "count": entry.get("count")}
    for path in sorted(args.out.iterdir()):
        print(f"{path.name}: {path.stat().st_size:,} bytes")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
