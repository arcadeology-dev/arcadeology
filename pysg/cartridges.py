"""Cartridges from MAME software lists in the ROM folder (homebrew built with ngdevkit, for example).

A homebrew Neo Geo game is not a machine set: MAME runs it as a cartridge of the `neogeo` system
(`mame neogeo -cart1 <name> -hashpath <folder>`), described by a software list `neogeo.xml` next to its zip. The ROM
folder is scanned for such lists, at its top level and one folder down (one folder per homebrew, as ngdevkit builds
them: list, cartridge zip and its open source BIOS together). Which lists are known, and the system and slot that
run them, come from the `cartridges` entry of the machine families (families/hardware_profiles.json).

Console cartridges (Mega Drive) are recognised by checksum instead (`"match": "checksum"`): their files carry any
name ("Gods (Europe).zip"), so the CRC32 of the file inside the zip (or of a loose file) is looked up in MAME's own
software list (<MAME>/hash/<list>.xml). They are looked for in the ROM folder and in its <list> subfolder (the MAME
layout, roms/megadriv/gods.zip); MAME runs the file itself (`-cart <file>`).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ElementTree
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

LOOSE_FILE_LIMIT = 16 * 1024 * 1024     # loose cartridge files larger than this are not read for their checksum


@dataclass(frozen=True)
class Cartridge:
    name: str               # the software name: the game's name in the app (sessions, profiles, output)
    title: str
    software_list: str      # e.g. "neogeo"
    system: str             # the MAME machine that runs it, e.g. "neogeo"
    media: str              # its slot option without the dash, e.g. "cart1"
    folder: Path            # where the list and the cartridge are: -hashpath and the first -rompath folder
    hardware_profile: str   # the family that reads it (families/hardware_profiles.json id)
    file: Path | None = None    # recognised by checksum: the file MAME loads (-cart <file>)

    def rom_path(self, rom_dir: str | Path | None) -> str:
        """MAME -rompath: the cartridge folder first (its BIOS, if any, wins), then the user's ROM folder."""
        folders = [str(self.folder)]
        if rom_dir and Path(rom_dir) != self.folder:
            folders.append(str(rom_dir))
        return ";".join(folders)

    def capture_args(self, rom_dir: str | Path | None) -> list[str]:
        """capture.ps1 arguments that run this cartridge."""
        if self.file is not None:
            return ["-Machine", self.system, "-Media", self.media, "-MediaFile", str(self.file),
                    "-RomPath", str(rom_dir or self.folder)]
        return ["-Machine", self.system, "-Media", self.media, "-HashPath", str(self.folder),
                "-RomPath", self.rom_path(rom_dir)]


def cartridge_systems(hardware_profiles: list[dict]) -> dict[str, dict]:
    """Software list name -> {system, media, hardware_profile} from the families that declare `cartridges`."""
    systems: dict[str, dict] = {}
    for hardware in hardware_profiles:
        entry = hardware.get("cartridges")
        if not isinstance(entry, dict) or not entry.get("software_list") or not entry.get("system"):
            continue
        system = {
            "system": str(entry["system"]),
            "media": str(entry.get("media") or "cart"),
            "hardware_profile": str(hardware.get("id", "")),
        }
        if entry.get("match") == "checksum":
            system["match"] = "checksum"
            system["region_systems"] = dict(entry.get("region_systems") or {})
            system["file_extensions"] = [str(ext).lower() for ext in entry.get("file_extensions") or []]
        systems[str(entry["software_list"])] = system
    return systems


_CHECKSUM_LISTS: dict = {}


def checksum_list(path: Path) -> dict:
    """{frozenset of ROM CRC32s: (software name, description)} of a MAME software list; cached until it changes.
    Every ROM of the entry's data areas counts (one file for most cartridges)."""
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return {}
    cached = _CHECKSUM_LISTS.get(path)
    if cached and cached[0] == stamp:
        return cached[1]
    entries: dict = {}
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        root = None
    if root is not None and root.tag == "softwarelist":
        for software in root.findall("software"):
            name = software.get("name")
            crcs = frozenset(int(rom.get("crc"), 16) for rom in software.iter("rom") if rom.get("crc"))
            if name and crcs:
                entries.setdefault(crcs, (name, (software.findtext("description") or name).strip()))
    _CHECKSUM_LISTS[path] = (stamp, entries)
    return entries


def file_checksums(path: Path, extensions: list[str]) -> frozenset | None:
    """CRC32s of the files inside a zip (read from its directory: nothing is unpacked), or of a loose file with one
    of `extensions`; None if the file is neither."""
    suffix = path.suffix.lower()
    if suffix == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                return frozenset(info.CRC for info in archive.infolist() if not info.is_dir())
        except (OSError, zipfile.BadZipFile):
            return None
    if suffix in extensions:
        try:
            if path.stat().st_size > LOOSE_FILE_LIMIT:
                return None
            return frozenset({zlib.crc32(path.read_bytes())})
        except OSError:
            return None
    return None


def region_system(title: str, system: dict) -> str:
    """The machine for a cartridge's region, from the "(Europe)", "(USA, Europe)" part of its description."""
    regions = system.get("region_systems") or {}
    for group in re.findall(r"\(([^)]*)\)", title):
        for region in (part.strip() for part in group.split(",")):
            if region in regions:
                return str(regions[region])
    return system["system"]


def find_checksum_cartridges(rom_dir: Path, list_name: str, system: dict, hash_dirs: list[Path],
                             found: dict) -> None:
    lists = [directory / f"{list_name}.xml" for directory in hash_dirs]
    entries = next((checksum_list(path) for path in lists if path.is_file()), {})
    if not entries:
        return
    folders = [rom_dir, rom_dir / list_name]
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_file():
                continue
            crcs = file_checksums(path, system.get("file_extensions") or [])
            match = entries.get(crcs) if crcs else None
            if match is None or match[0] in found:
                continue
            name, title = match
            found[name] = Cartridge(name=name, title=title, software_list=list_name,
                                    system=region_system(title, system), media=system["media"], folder=folder,
                                    hardware_profile=system["hardware_profile"], file=path)


def _cartridge_present(folder: Path, list_name: str, name: str) -> bool:
    candidates = (folder / f"{name}.zip", folder / name, folder / list_name / f"{name}.zip", folder / list_name / name)
    return any(path.exists() for path in candidates)


def read_software_list(path: Path) -> tuple[str, list[tuple[str, str]]]:
    """(list name, [(software name, description)]) of a MAME software list file; ("", []) if it is not one."""
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        return "", []
    if root.tag != "softwarelist":
        return "", []
    entries = []
    for software in root.findall("software"):
        name = software.get("name")
        if name:
            entries.append((name, (software.findtext("description") or name).strip()))
    return str(root.get("name", "")), entries


def find_cartridges(rom_dir: Path, hardware_profiles: list[dict],
                    hash_dirs: list[Path] | None = None) -> dict[str, Cartridge]:
    """Cartridges of the known software lists found in the ROM folder or in its subfolders (one level), keyed by
    name; only those whose zip (or folder) is next to the list. The first one found wins a repeated name.
    Families matched by checksum use the lists in `hash_dirs` (MAME's hash folder)."""
    systems = cartridge_systems(hardware_profiles)
    found: dict[str, Cartridge] = {}
    if not systems or not rom_dir.is_dir():
        return found
    for list_name, system in systems.items():
        if system.get("match") == "checksum":
            find_checksum_cartridges(rom_dir, list_name, system, list(hash_dirs or []), found)
    folders = [rom_dir] + sorted(path for path in rom_dir.iterdir() if path.is_dir())
    for folder in folders:
        for list_name, system in systems.items():
            if system.get("match") == "checksum":
                continue
            # MAME reads <hashpath>/<list>.xml: the file must carry the list's name
            path = folder / f"{list_name}.xml"
            if not path.is_file():
                continue
            declared, entries = read_software_list(path)
            if declared != list_name:
                continue
            for name, title in entries:
                if name in found or not _cartridge_present(folder, list_name, name):
                    continue
                found[name] = Cartridge(name=name, title=title, software_list=list_name, system=system["system"],
                                        media=system["media"], folder=folder,
                                        hardware_profile=system["hardware_profile"])
    return found


def cartridge_folders(cartridges: dict[str, Cartridge]) -> set[Path]:
    """Folders holding cartridges: they are not machine sets themselves."""
    return {cartridge.folder for cartridge in cartridges.values()}


def cartridge_files(cartridges: dict[str, Cartridge]) -> set[Path]:
    """Files recognised by checksum: "Gods (Europe).zip" in the ROM folder is a cartridge, not a machine set."""
    return {cartridge.file for cartridge in cartridges.values() if cartridge.file is not None}
