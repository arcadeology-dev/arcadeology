"""Build the release package: dist/Arcadeology-<version>/ and dist/Arcadeology-<version>.zip.

    .venv\\Scripts\\python.exe tools\\build_release.py [--version 0.1.0] [--with-games mslug,19xx] [--exe]

Only a whitelist of the project is copied: the engine (pysg, plugin, the MAME scripts the engine runs), the machine
families, the community folder (guides, template, game profiles), translations and documentation. Never copied: local/ (the
user's profiles), sessions/, output/, share/, the virtual environment, CLAUDE.md, tests and the study probes of
single games. --with-games copies share/<set>/ (pysg export-game) into games/<set>/.
Then the package is checked: forbidden folders and files, code in games/, personal paths, translations, and every
game folder with `pysg check-game --community`.

--exe also builds the portable Windows edition from that checked package (PyInstaller, tools/pyinstaller):
dist/Arcadeology-<version>-win64-portable/ and its .zip, with Arcadeology.exe, arcadeology-cli.exe, app/ (the program) and
the documents; data/ (the user's profiles, sessions, output, settings) is created at the first start and is never
part of the package, so a new version can be unpacked over an old one.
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
MAME_SCRIPTS = ["inventory.lua", "soundtest.lua", "shmup_tour.lua", "find_game_flag.lua", "find_player.lua",
                "sg_paths.lua", "sg_cheats.lua"]
# the community folder: guides, the template and every game profile of the repository (games/<set>/)
COMMUNITY = ["games/README.md", "games/README.en.md"] + sorted(
    f"games/{path.name}" for path in (ROOT / "games").iterdir() if path.is_dir())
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


# License texts of what the portable edition bundles (THIRD_PARTY_NOTICES.md): name in licenses/ -> source.
SITE = Path(sys.prefix) / "Lib" / "site-packages"
BUNDLED_LICENSES = {
    "Python.txt": Path(sys.base_prefix) / "LICENSE.txt",
    "NumPy.txt": SITE / "numpy-{numpy}.dist-info" / "licenses" / "LICENSE.txt",
    "Pillow.txt": SITE / "pillow-{pillow}.dist-info" / "licenses" / "LICENSE",
    "PyInstaller.txt": SITE / "pyinstaller-{pyinstaller}.dist-info" / "licenses" / "COPYING.txt",
    # PySide6 / Qt are LGPL-3.0, which builds on the GPL-3.0: the official texts (gnu.org) kept in the repository
    "Qt-PySide6-LGPL-3.0.txt": ROOT / "tools" / "pyinstaller" / "licenses" / "LGPL-3.0.txt",
    "GPL-3.0.txt": ROOT / "tools" / "pyinstaller" / "licenses" / "GPL-3.0.txt",
}


def copy_licenses(target: Path) -> None:
    from importlib.metadata import version
    target.mkdir()
    versions = {name: version(name) for name in ("numpy", "pillow", "pyinstaller")}
    for name, source in BUNDLED_LICENSES.items():
        source = Path(str(source).format(**versions))
        if not source.is_file():
            raise SystemExit(f"license text not found: {source}")
        shutil.copy2(source, target / name)


EXE_DOCUMENTS = ["README.md", "LEGGIMI.md", "CHANGELOG.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "COMMERCIAL.md"]


def make_icon(target: Path) -> Path:
    """Windows icon of the executables from the site logo (pixel art: scaled without smoothing)."""
    from PIL import Image
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    app = QGuiApplication.instance() or QGuiApplication(["build"])
    image = QImage(256, 256, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(str(ROOT / "docs" / "assets" / "logo.svg")).render(painter)
    painter.end()
    big = Image.frombytes("RGBA", (256, 256), bytes(image.constBits()))
    big.save(target, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    del app
    return target


def build_exe(package: Path, version: str) -> Path:
    """Portable edition from the checked package: PyInstaller, then the documents, then the archive."""
    work = DIST / "pyinstaller"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    env = dict(os.environ, SG_STAGE=str(package), SG_ICON=str(make_icon(work / "arcadeology.ico")))
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
                    "--distpath", str(work / "dist"), "--workpath", str(work / "build"),
                    str(ROOT / "tools" / "pyinstaller" / "arcadeology.spec")], check=True, env=env)
    portable = DIST / f"Arcadeology-{version}-win64-portable"
    if portable.exists():
        shutil.rmtree(portable)
    shutil.copytree(work / "dist" / "Arcadeology", portable)
    for name in EXE_DOCUMENTS:
        shutil.copy2(package / name, portable / name)
    copy_licenses(portable / "licenses")
    (portable / "VERSION").write_text(version + "\n", encoding="ascii")
    if (portable / "data").exists():
        raise SystemExit("data/ must never be part of the package")
    return portable


def write_zip(folder: Path, top_folder: bool = True) -> Path:
    """top_folder=False: the files at the root of the archive. Windows "Extract all" already creates a folder named
    after the zip; with a top folder too the user got Arcadeology-<v>-win64-portable/Arcadeology-<v>-win64-portable."""
    files = [path for path in folder.rglob("*") if path.is_file()]
    archive = DIST / f"{folder.name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(files):
            relative = path.relative_to(folder)
            zipped.write(path, Path(folder.name) / relative if top_folder else relative)
    size = sum(path.stat().st_size for path in files)
    print(f"{folder}: {len(files)} files, {size / 1024 / 1024:.1f} MB; archive {archive} "
          f"({archive.stat().st_size / 1024 / 1024:.1f} MB)")
    return archive


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--with-games", default="", help="comma separated sets exported to share/ (pysg export-game)")
    parser.add_argument("--exe", action="store_true", help="also build the portable Windows edition (PyInstaller)")
    args = parser.parse_args()
    games = [name for name in args.with_games.split(",") if name]
    package = build(args.version, games)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"          # the checks below run inside the package
    subprocess.run([sys.executable, "-m", "pysg.i18n_tools", "compile"], cwd=package, check=True,
                   capture_output=True)
    problems = check(package)
    for cache in list(package.rglob("__pycache__")):
        shutil.rmtree(cache)
    write_zip(package)
    for problem in problems:
        print("PROBLEM: " + problem)
    print("package check: " + ("OK" if not problems else f"{len(problems)} problems"))
    if problems:
        return 1
    if args.exe:
        write_zip(build_exe(package, args.version), top_folder=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
