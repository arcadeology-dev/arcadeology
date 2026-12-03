"""MAME machine discovery and reusable hardware-profile matching."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path


def parse_mame_machine_xml(xml_text: str, setname: str) -> dict[str, object]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"MAME returned invalid machine XML: {exc}") from exc

    machine = next(
        (node for node in root.findall("machine") if node.get("name") == setname),
        None,
    )
    if machine is None:
        raise ValueError(f"MAME XML does not contain machine '{setname}'.")

    region_sizes: dict[str, int] = {}
    region_rom_counts: dict[str, int] = {}
    for rom in machine.findall("rom"):
        region = rom.get("region")
        if not region:
            continue
        region_sizes[region] = region_sizes.get(region, 0) + int(rom.get("size", "0"))
        region_rom_counts[region] = region_rom_counts.get(region, 0) + 1

    regions = [
        {
            "tag": tag,
            "rom_count": region_rom_counts[tag],
            "rom_bytes": region_sizes[tag],
        }
        for tag in sorted(region_sizes)
    ]
    return {
        "setname": setname,
        "description": machine.findtext("description") or setname,
        "sourcefile": machine.get("sourcefile", ""),
        "cloneof": machine.get("cloneof"),
        "romof": machine.get("romof"),
        "regions": regions,
        "devices": sorted(
            {
                device.get("name", "")
                for device in machine.findall("device_ref")
                if device.get("name")
            }
        ),
        "chips": [
            {
                "type": chip.get("type", ""),
                "tag": chip.get("tag", ""),
                "name": chip.get("name", ""),
                "clock": chip.get("clock", ""),
            }
            for chip in machine.findall("chip")
        ],
    }


def load_hardware_profiles(path: Path) -> list[dict[str, object]]:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError(f"Expected a list of hardware profiles in {path}")
    for profile in records:
        if (
            not isinstance(profile, dict)
            or not isinstance(profile.get("id"), str)
            or not isinstance(profile.get("name"), str)
            or not isinstance(profile.get("sourcefiles"), list)
            or not all(isinstance(sourcefile, str) for sourcefile in profile["sourcefiles"])
        ):
            raise ValueError(f"Invalid hardware profile in {path}")
    return records


def match_hardware_profiles(
    machine: dict[str, object],
    profiles: list[dict[str, object]],
) -> list[dict[str, str]]:
    sourcefile = str(machine.get("sourcefile", "")).casefold()
    if not sourcefile:
        return []
    return [
        {
            "id": str(profile["id"]),
            "name": str(profile["name"]),
            "matched_sourcefile": str(machine["sourcefile"]),
        }
        for profile in profiles
        if sourcefile
        in {value.casefold() for value in profile.get("sourcefiles", [])}
    ]


def summarize_mame_inventory(text: str) -> dict[str, object]:
    sections: dict[str, list[str]] = {}
    current_section = ""
    for line in text.splitlines():
        if line.startswith("== "):
            current_section = line[3:].strip()
            sections[current_section] = []
        elif (
            current_section
            and line.strip()
            and not line.startswith("snapshot al frame ")
            and not line.startswith("ERRORE ")
        ):
            sections[current_section].append(line.strip())

    required = ("devices", "regions", "shares", "palettes", "screens", "address spaces")
    missing = [section for section in required if section not in sections]
    errors = [line for line in text.splitlines() if line.startswith("ERRORE ")]
    if missing or errors or not any(line.startswith("system: ") for line in text.splitlines()):
        details = "; ".join(errors) if errors else f"missing sections: {', '.join(missing)}"
        raise ValueError(f"MAME hardware inventory is incomplete ({details}).")
    if not any(line.startswith("snapshot al frame ") for line in text.splitlines()):
        raise ValueError("MAME hardware inventory did not complete its runtime snapshot.")

    return {
        "devices": len(sections["devices"]),
        "regions": len(sections["regions"]),
        "shares": len(sections["shares"]),
        "palettes": len(sections["palettes"]),
        "screens": len(sections["screens"]),
        "address_spaces": len(sections["address spaces"]),
    }
