"""M4 gng: estrazione statica degli script di animazione dalla ROM del 6809.

Reverse engineering (vedi CLAUDE.md, sezione M4):
  - F796 costruisce la sprite RAM: seleziona il bank 4 (STB $3E00) e per ogni oggetto attivo chiama F841.
  - F841: forma = [X-1] (0..10), puntatore definizione = word BE [X+3].
  - Definizione di frame = [code0, attr, code1, ..., codeN-1] (N tile per forma, attr condiviso):
      code = byte + ((attr << 2) & 0x300), color = (attr >> 4) & 3, flipx = attr & 4, flipy = attr & 8.
  - Script di animazione = sequenza di [definizione][ctrl]:
      ctrl == 0xFF            -> fine (frame tenuto)
      ctrl & 0x80             -> durata (ctrl & 0x7F), poi salto all'indirizzo BE nei 2 byte seguenti
      altrimenti              -> durata, poi frame successivo
Mappa CPU per i dati: 0x4000-0x5FFF = bank 4 = regione :maincpu 0x4000-0x5FFF; 0x6000-0xFFFF = regione 0x6000-0xFFFF.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

TILES_PER_SHAPE = (1, 2, 2, 4, 9, 3, 16, 4, 3, 6, 4)
DATA_LO, DATA_HI = 0x4000, 0x10000


class Cpu:
    def __init__(self, maincpu_region: np.ndarray):
        self.r = maincpu_region

    def read(self, a: int) -> int:
        if not (DATA_LO <= a < DATA_HI):
            raise IndexError(f"{a:04x} fuori dall'area dati")
        return int(self.r[a])          # bank 4 e area fissa coincidono con gli offset della regione

    def word(self, a: int) -> int:
        return (self.read(a) << 8) | self.read(a + 1)


@dataclass
class Frame:
    addr: int
    shape: int
    attr: int
    codes: list
    ctrl: int

    @property
    def color(self) -> int:
        return (self.attr >> 4) & 3


@dataclass
class Script:
    start: int
    shape: int
    frames: list = field(default_factory=list)
    jumps: list = field(default_factory=list)
    ok: bool = True
    error: str = ""


def decode_frame(cpu: Cpu, addr: int, shape: int) -> Frame:
    n = TILES_PER_SHAPE[shape]
    code0, attr = cpu.read(addr), cpu.read(addr + 1)
    raw = [code0] + [cpu.read(addr + 2 + i) for i in range(n - 1)]
    hi = (attr << 2) & 0x300
    ctrl = cpu.read(addr + n + 1)
    return Frame(addr, shape, attr, [b + hi for b in raw], ctrl)


def parse_script(cpu: Cpu, start: int, shape: int, max_frames: int = 96) -> Script:
    """Semantica dell'interprete 9074: passo = tile+2; se ctrl ha il bit 7 il prossimo frame e' la word BE
    che segue il ctrl (anche per 0xFF = 'tieni' con salto, tipicamente a se stesso). Lo script e' valido
    se si richiude su un frame gia' visitato (ciclo) entro max_frames."""
    s = Script(start, shape)
    a = start
    visited = set()
    try:
        for _ in range(max_frames):
            if a in visited:
                return s
            visited.add(a)
            f = decode_frame(cpu, a, shape)
            s.frames.append(f)
            nxt = a + TILES_PER_SHAPE[shape] + 2
            if f.ctrl & 0x80:
                tgt = cpu.word(nxt)
                s.jumps.append(tgt)
                a = tgt
            else:
                a = nxt
        s.ok, s.error = False, "nessun ciclo entro il limite"
    except IndexError as e:
        s.ok, s.error = False, str(e)
    return s


def plausible(script: Script, nonempty: np.ndarray, ncodes: int) -> bool:
    """Controlli di sanita' senza conoscenza del gioco: codici validi e non vuoti, bit 0 di attr libero
    (lo usa F841 per il bit alto di X)."""
    if not script.ok or not script.frames:
        return False
    for f in script.frames:
        if f.attr & 0x01:
            return False
        for c in f.codes:
            if c >= ncodes or not nonempty[c]:
                return False
    return True


def plausible_shapes(cpu: Cpu, ptr: int, nonempty: np.ndarray, ncodes: int) -> list[int]:
    return [sh for sh in range(len(TILES_PER_SHAPE))
            if plausible(parse_script(cpu, ptr, sh), nonempty, ncodes)]


def discover_tables(cpu: Cpu, known: dict, nonempty: np.ndarray, ncodes: int, max_len: int = 128):
    """Cerca tabelle di puntatori (word BE consecutive) che contengono script noti.
    Per ogni sito di riferimento estende la tabella avanti e indietro finche' le word puntano a script
    plausibili con la stessa forma del riferimento. Ritorna lista di (shape, ptr, sito_tabella)."""
    starts = {}
    for (shape, ptr), s in known.items():
        starts.setdefault(ptr, set()).add(shape)
    found = []
    for a in range(DATA_LO, DATA_HI - 1):
        w = cpu.word(a)
        if w not in starts:
            continue
        for shape in starts[w]:
            for step in (2, -2):
                b = a + step
                for _ in range(max_len):
                    if not (DATA_LO <= b < DATA_HI - 1):
                        break
                    p = cpu.word(b)
                    if not (DATA_LO <= p < DATA_HI):
                        break
                    if not plausible(parse_script(cpu, p, shape), nonempty, ncodes):
                        break
                    found.append((shape, p, b))
                    b += step
    return found


def crawl(cpu: Cpu, seeds: list[tuple[int, int]], nonempty: np.ndarray, ncodes: int) -> dict:
    """Segue gli script dai semi (shape, ptr) e dai loro salti. Ritorna {(shape, start): Script}."""
    out = {}
    todo = list(seeds)
    while todo:
        shape, ptr = todo.pop()
        if (shape, ptr) in out:
            continue
        s = parse_script(cpu, ptr, shape)
        out[(shape, ptr)] = s
        if plausible(s, nonempty, ncodes):
            todo.extend((shape, j) for j in s.jumps)
    return out
