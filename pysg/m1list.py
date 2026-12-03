"""Converte una lista M1 (BridgeM1 lists/en/<gioco>.lst) nel file tracce del sound test: "codice|file.wav|secondi_max".
Uso: python -m pysg.m1list <file.lst> <uscita.txt> [--music-max 150] [--sfx-max 8]
Le voci della sezione principale sono 'music_', quelle marcate [SFX] sono 'sfx_'. Nomi file solo ASCII.
<time="N"> nella lista = durata nota del brano: si registrano N + 2 s (poi il silenzio viene tagliato)."""
from __future__ import annotations

import argparse
import re


def convert(src: str, out: str, music_max: float = 150, sfx_max: float = 8) -> list[str]:
    seen, lines = set(), []
    with open(src, encoding="utf-8", errors="replace") as source:
        for line in source:
            # "#nnn" = decimal code, "$hhh" = hexadecimal code (M1 list syntax)
            match = re.match(r"([#$])([0-9A-Fa-f]+)\s+(.*)", line.strip())
            if not match or (match.group(1) == "#" and not match.group(2).isdigit()):
                continue
            code = int(match.group(2), 10 if match.group(1) == "#" else 16)
            if code in seen:
                continue
            seen.add(code)
            title = match.group(3)
            if title.lstrip().startswith("[Command"):
                continue        # driver commands (e.g. Neo Geo "#000 [Command] Bank Switcher"): no sound of their own
            duration = re.search(r'<time="([\d.]+)">', title)
            voice = title.startswith("[Voice]")
            title = re.sub(r"<[^>]*>", "", title).strip()
            sfx = title.startswith("[SFX]")
            category = "sfx" if sfx else "voice" if voice else "music"
            title = title.replace("[SFX]", "").replace("[Voice]", "").strip() or "untitled"
            seconds = float(duration.group(1)) + 2 if duration else (
                sfx_max if category != "music" else music_max)
            slug = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")
            lines.append(f"{code}|{category}_{code:03d}_{slug}.wav|{seconds:g}")
    with open(out, "w", encoding="ascii") as destination:
        destination.write("\n".join(lines) + "\n")
    return lines


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--music-max", type=float, default=150)
    ap.add_argument("--sfx-max", type=float, default=8)
    a = ap.parse_args()
    ls = convert(a.src, a.out, a.music_max, a.sfx_max)
    print(len(ls), "tracce ->", a.out)
