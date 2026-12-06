"""Persistence and MAME metadata helpers for incomplete game profiles."""
from __future__ import annotations

import json
import re
from pathlib import Path


def parse_mame_title(output: str, setname: str) -> str | None:
    match = re.search(
        rf'(?m)^\s*{re.escape(setname)}\s+"(?P<title>[^"]+)"\s*$',
        output,
    )
    return match.group("title") if match else None


MISSING_ROM_RE = re.compile(r"^\s*(?P<set>\S+)\s*:\s*(?P<rom>.+?)\s+\(\d+ bytes\)\s+-\s+NOT FOUND", re.MULTILINE)


def missing_roms(setname: str, output: str) -> list[str]:
    """ROM names `mame -verifyroms` reports as NOT FOUND for the set."""
    return [m.group("rom") for m in MISSING_ROM_RE.finditer(output) if m.group("set") == setname]


def optional_bios_roms(setname: str, listxml: str) -> set[str]:
    """ROMs of the set's alternative BIOS versions (biosset other than the default one) from `mame -listxml`.

    The machine boots with the default BIOS, so missing alternative BIOS files do not stop it (e.g. Neo Geo
    games list ~30 BIOS versions)."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(listxml)
    for machine in root.iter("machine"):
        if machine.get("name") != setname:
            continue
        biossets = machine.findall("biosset")
        default = next((b.get("name") for b in biossets if b.get("default") == "yes"), None)
        if default is None and biossets:
            default = biossets[0].get("name")   # MAME uses the first BIOS when none is marked default
        return {
            rom.get("name")
            for rom in machine.findall("rom")
            if rom.get("bios") and rom.get("bios") != default
        }
    return set()


def romset_runs_with_default_bios(setname: str, output: str, listxml: str) -> bool:
    """True when every ROM `-verifyroms` misses belongs to a non-default BIOS version."""
    missing = missing_roms(setname, output)
    if not missing or re.search(r"(?im)INCORRECT|BAD CHECKSUM", output):
        return False
    return set(missing) <= optional_bios_roms(setname, listxml)


def romset_is_verified(setname: str, return_code: int, output: str) -> bool:
    if return_code != 0:
        return False
    # "best available": only chips that nobody has dumped are missing (e.g. PALs): MAME runs the game
    return re.search(
        rf'(?im)^\s*romset\s+"?{re.escape(setname)}"?\s+is (?:good|best available)\s*$',
        output,
    ) is not None


def load_profile_drafts(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError(f"Expected a list of profile drafts in {path}")
    drafts = {}
    for record in records:
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("setname"), str)
            or not isinstance(record.get("title"), str)
        ):
            raise ValueError(f"Invalid profile draft in {path}")
        drafts[record["setname"]] = record
    return drafts


def save_profile_drafts(path: Path, drafts: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    records = [drafts[setname] for setname in sorted(drafts)]
    path.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
