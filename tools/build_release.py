"""Build the release package: dist/Arcadeology-<version>/ and dist/Arcadeology-<version>.zip.

    .venv\\Scripts\\python.exe tools\\build_release.py [--version 0.1.0] [--with-games mslug,19xx]

Only a whitelist of the project is copied: the engine (pysg, plugin, the MAME scripts the engine runs), the machine
families, the community folder (guide + template), translations and documentation. Never copied: local/ (the
user's profiles), sessions/, output/, share/, the virtual environment, CLAUDE.md, tests and the study probes of
single games. --with-games copies share/<set>/ (pysg export-game) into games/<set>/.
Then the package is checked: forbidden folders and files, code in games/, personal paths, translations, and every
game folder with `pysg check-game --community`.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
DEFAULT_VERSION = re.search(r'^__version__ = "([^"]+)"', (ROOT / "pysg" / "__init__.py").read_text(encoding="utf-8"),
                            re.MULTILINE).group(1)

FILES = ["app.py", "Arcadeology.cmd", "capture.ps1", "soundtest.ps1", "requirements.txt", "README.md", "LEGGIMI.md",
         "CHANGELOG.md",
         "THIRD_PARTY_NOTICES.md", "LICENSE", "CLA.md", "CONTRIBUTING.md", "COMMERCIAL.md", ".gitignore"]
# placeholders the author fills in before a release (license notice, CLA, commercial contact)
PLACEHOLDERS = ("[AUTHOR NAME]", "[CONTACT]")
TREES = ["pysg", "mame_plugin", "families", "locale"]
MAME_SCRIPTS = ["inventory.lua", "soundtest.lua", "shmup_tour.lua", "find_game_flag.lua", "sg_paths.lua",
                "sg_cheats.lua"]
COMMUNITY = ["games/README.md", "games/README.en.md", "games/_template"]
SKIP_PARTS = {"__pycache__"}
FORBIDDEN = ["local", "sessions", "output", "share", ".venv", "tests", "CLAUDE.md", "cheats"]
CODE_SUFFIXES = {".lua", ".ps1", ".py", ".cmd", ".bat", ".exe", ".dll"}
# a real user folder (C:\Users\<name>\...); %LOCALAPPDATA% in Arcadeology.cmd is a generic variable, not a path
PERSONAL = re.compile(r"[A-Za-z]:[\\/]{1,2}Users[\\/]{1,2}\w", re.IGNORECASE)


def copy_tree(source: Path, target: Path) -> None:
    for path in source.rglob("*"):
        relative = path.relative_to(source)
        if any(part in SKIP_PARTS for part in relative.parts) or path.suffix == ".pyc":
            continue
        if path.is_file():
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / relative)


def build(version: str, games: list[str]) -> Path:
    package = DIST / f"Arcadeology-{version}"
    if package.exists():
        shutil.rmtree(package)
    package.mkdir(parents=True)
    missing = []
    for name in FILES:
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, package / name)
        else:
            missing.append(name)
    for name in TREES:
        copy_tree(ROOT / name, package / name)
    (package / "mame_probe").mkdir()
    for name in MAME_SCRIPTS:
        shutil.copy2(ROOT / "mame_probe" / name, package / "mame_probe" / name)
    for name in COMMUNITY:
        source = ROOT / name
        if source.is_dir():
            copy_tree(source, package / name)
        else:
            (package / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, package / name)
    for setname in games:
        source = ROOT / "share" / setname
        if not source.is_dir():
            raise SystemExit(f"share/{setname} not found: run `python -m pysg export-game {setname}` first")
        copy_tree(source, package / "games" / setname)
    (package / "VERSION").write_text(version + "\n", encoding="ascii")
    if missing:
        print("MISSING (not copied): " + ", ".join(missing))
    return package


def check(package: Path) -> list[str]:
    problems = []
    for name in FILES:
        path = package / name
        if not path.is_file():
            problems.append(f"missing file: {name}")
        elif any(marker in path.read_text(encoding="utf-8", errors="replace") for marker in PLACEHOLDERS):
            problems.append(f"placeholder still to fill in {name}: {', '.join(PLACEHOLDERS)}")
    for name in FORBIDDEN:
        if (package / name).exists():
            problems.append(f"forbidden content in the package: {name}")
    for path in (package / "games").rglob("*"):
        if path.is_file() and path.suffix.lower() in CODE_SUFFIXES:
            problems.append(f"code in games/: {path.relative_to(package)}")
    for path in package.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".py", ".lua", ".ps1", ".cmd", ".json", ".md", ".txt", ".po"}:
            text = path.read_text(encoding="utf-8", errors="replace")
            if PERSONAL.search(text):
                problems.append(f"personal path in {path.relative_to(package)}")
    python = sys.executable
    env_check = subprocess.run([python, "-m", "pysg.i18n_tools", "check"], cwd=package, capture_output=True,
                               text=True, encoding="utf-8")
    if env_check.returncode:
        problems.append("translations: " + env_check.stdout.strip())
    for folder in sorted((package / "games").iterdir()):
        if folder.is_dir():
            result = subprocess.run([python, "-m", "pysg", "check-game", str(folder), "--community"], cwd=package,
                                    capture_output=True, text=True, encoding="utf-8")
            if result.returncode:
                problems.append(f"check-game {folder.name}: {(result.stdout + result.stderr).strip()}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--with-games", default="", help="comma separated sets exported to share/ (pysg export-game)")
    args = parser.parse_args()
    games = [name for name in args.with_games.split(",") if name]
    package = build(args.version, games)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"          # the checks below run inside the package
    subprocess.run([sys.executable, "-m", "pysg.i18n_tools", "compile"], cwd=package, check=True,
                   capture_output=True)
    problems = check(package)
    for cache in list(package.rglob("__pycache__")):
        shutil.rmtree(cache)
    files = [path for path in package.rglob("*") if path.is_file()]
    archive = DIST / f"{package.name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(files):
            zipped.write(path, Path(package.name) / path.relative_to(package))
    size = sum(path.stat().st_size for path in files)
    print(f"{package}: {len(files)} files, {size / 1024:.0f} KB; archive {archive} ({archive.stat().st_size / 1024:.0f} KB)")
    for problem in problems:
        print("PROBLEM: " + problem)
    print("package check: " + ("OK" if not problems else f"{len(problems)} problems"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
