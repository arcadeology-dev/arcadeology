"""Cartridges from MAME software lists in the ROM folder (homebrew built with ngdevkit, for example).

A homebrew Neo Geo game is not a machine set: MAME runs it as a cartridge of the `neogeo` system
(`mame neogeo -cart1 <name> -hashpath <folder>`), described by a software list `neogeo.xml` next to its zip. The ROM
folder is scanned for such lists, at its top level and one folder down (one folder per homebrew, as ngdevkit builds
them: list, cartridge zip and its open source BIOS together). Which lists are known, and the system and slot that
run them, come from the `cartridges` entry of the machine families (families/hardware_profiles.json).
"""
from __future__ import annotations

import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Cartridge:
    name: str               # the software name: the game's name in the app (sessions, profiles, output)
    title: str
    software_list: str      # e.g. "neogeo"
    system: str             # the MAME machine that runs it, e.g. "neogeo"
    media: str              # its slot option without the dash, e.g. "cart1"
    folder: Path            # where the list and the cartridge are: -hashpath and the first -rompath folder
    hardware_profile: str   # the family that reads it (families/hardware_profiles.json id)

    def rom_path(self, rom_dir: str | Path | None) -> str:
        """MAME -rompath: the cartridge folder first (its BIOS, if any, wins), then the user's ROM folder."""
        folders = [str(self.folder)]
        if rom_dir and Path(rom_dir) != self.folder:
            folders.append(str(rom_dir))
        return ";".join(folders)

    def capture_args(self, rom_dir: str | Path | None) -> list[str]:
        """capture.ps1 arguments that run this cartridge."""
        return ["-Machine", self.system, "-Media", self.media, "-HashPath", str(self.folder),
                "-RomPath", self.rom_path(rom_dir)]


def cartridge_systems(hardware_profiles: list[dict]) -> dict[str, dict]:
    """Software list name -> {system, media, hardware_profile} from the families that declare `cartridges`."""
    systems: dict[str, dict] = {}
    for hardware in hardware_profiles:
        entry = hardware.get("cartridges")
        if not isinstance(entry, dict) or not entry.get("software_list") or not entry.get("system"):
            continue
        systems[str(entry["software_list"])] = {
            "system": str(entry["system"]),
            "media": str(entry.get("media") or "cart"),
            "hardware_profile": str(hardware.get("id", "")),
        }
    return systems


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


def find_cartridges(rom_dir: Path, hardware_profiles: list[dict]) -> dict[str, Cartridge]:
    """Cartridges of the known software lists found in the ROM folder or in its subfolders (one level), keyed by
    name; only those whose zip (or folder) is next to the list. The first one found wins a repeated name."""
    systems = cartridge_systems(hardware_profiles)
    found: dict[str, Cartridge] = {}
    if not systems or not rom_dir.is_dir():
        return found
    folders = [rom_dir] + sorted(path for path in rom_dir.iterdir() if path.is_dir())
    for folder in folders:
        for list_name, system in systems.items():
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
