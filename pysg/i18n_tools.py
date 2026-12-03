"""Translation tools (no external dependency):

    python -m pysg.i18n_tools update     extract the texts of pysg/*.py into locale/arcadeology.pot and merge them
                                         into every locale/<lang>/LC_MESSAGES/arcadeology.po (new texts empty)
    python -m pysg.i18n_tools compile    .po -> .mo for every language
    python -m pysg.i18n_tools check      report untranslated or obsolete texts (exit 1 if any)

Texts are found in calls to tr("..."), N_("...") and ntr("...", "...", n) with literal strings.
"""
from __future__ import annotations

import ast
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "pysg"
LOCALE_DIR = ROOT / "locale"
DOMAIN = "arcadeology"
POT = LOCALE_DIR / f"{DOMAIN}.pot"
PLURAL_FORMS = {"it": "nplurals=2; plural=(n != 1);", "en": "nplurals=2; plural=(n != 1);"}


@dataclass
class Entry:
    msgid: str
    plural: str | None = None
    msgstr: list[str] = field(default_factory=lambda: [""])
    references: list[str] = field(default_factory=list)
    fuzzy: bool = False


# ------------------------------------------------------------------------------------------------- extraction
def extract(source_dir: Path = SOURCE_DIR) -> dict[str, Entry]:
    entries: dict[str, Entry] = {}
    for path in sorted(source_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            name = node.func.id
            args = node.args
            strings = [a.value for a in args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if name in ("tr", "N_") and len(args) == 1 and len(strings) == 1:
                msgid, plural = strings[0], None
            elif name == "ntr" and len(args) == 3 and len(strings) >= 2 and isinstance(args[0], ast.Constant) \
                    and isinstance(args[1], ast.Constant):
                msgid, plural = args[0].value, args[1].value
            else:
                continue
            reference = f"{path.relative_to(ROOT).as_posix()}:{node.lineno}"
            entry = entries.setdefault(msgid, Entry(msgid, plural, [""] if plural is None else ["", ""]))
            entry.references.append(reference)
    return entries


# --------------------------------------------------------------------------------------------------- .po files
def _quote(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
    if "\n" not in escaped:
        return f'"{escaped.replace(chr(13), "")}"'
    parts = escaped.split("\n")
    lines = [f'"{part}\\n"' for part in parts[:-1]] + ([f'"{parts[-1]}"'] if parts[-1] else [])
    return '""\n' + "\n".join(lines)


def _unquote(text: str) -> str:
    body = text.strip()[1:-1]
    result, i = [], 0
    while i < len(body):
        char = body[i]
        if char == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            result.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
            i += 2
        else:
            result.append(char)
            i += 1
    return "".join(result)


def read_po(path: Path) -> tuple[str, dict[str, Entry]]:
    """(header msgstr, entries) of a .po file; obsolete (#~) entries are ignored."""
    header, entries = "", {}
    current: dict | None = None
    key = None
    flags: list[str] = []

    def finish():
        nonlocal current, header
        if current is None:
            return
        msgid = current.get("msgid", "")
        if msgid == "":
            header = current.get("msgstr00", "")
        else:
            plural = current.get("msgid_plural")
            msgstr = [current[k] for k in sorted(k for k in current if k.startswith("msgstr"))] or [""]
            if plural is None:
                msgstr = msgstr[:1]
            entries[msgid] = Entry(msgid, plural, msgstr, fuzzy="fuzzy" in current.get("flags", []))
        current = None

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("#~"):
            continue
        if line.startswith("#,"):
            flags = [flag.strip() for flag in line[2:].split(",")]
            continue
        if not line or line.startswith("#"):
            if not line:
                finish()
            continue
        if line.startswith('"'):
            if current is not None and key is not None:
                current[key] += _unquote(line)
            continue
        word, _, rest = line.partition(" ")
        if word == "msgid":
            finish()
            current = {"flags": flags}
            flags = []
        if current is None:
            continue
        key = word if not word.startswith("msgstr[") else f"msgstr{int(word[7:-1]):02d}"
        if word == "msgstr":
            key = "msgstr00"
        current[key] = _unquote(rest)
    finish()
    return header, entries


def write_po(path: Path, header: str, entries: dict[str, Entry]) -> None:
    lines = ['msgid ""', "msgstr " + _quote(header), ""]
    for entry in sorted(entries.values(), key=lambda e: (e.references[:1] or ["~"], e.msgid)):
        for reference in entry.references:
            lines.append(f"#: {reference}")
        if entry.fuzzy:
            lines.append("#, fuzzy")
        if "{" in entry.msgid:
            lines.append("#, python-brace-format")
        lines.append("msgid " + _quote(entry.msgid))
        if entry.plural is not None:
            lines.append("msgid_plural " + _quote(entry.plural))
            for index, text in enumerate(entry.msgstr):
                lines.append(f"msgstr[{index}] " + _quote(text))
        else:
            lines.append("msgstr " + _quote(entry.msgstr[0] if entry.msgstr else ""))
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def default_header(language: str | None) -> str:
    plural = PLURAL_FORMS.get(language or "", "nplurals=2; plural=(n != 1);")
    return (f"Project-Id-Version: Arcadeology\nLanguage: {language or ''}\nMIME-Version: 1.0\n"
            f"Content-Type: text/plain; charset=UTF-8\nContent-Transfer-Encoding: 8bit\nPlural-Forms: {plural}\n")


def update() -> list[str]:
    """Write the .pot and merge it into every .po; returns a summary line per language."""
    extracted = extract()
    write_po(POT, default_header(None), extracted)
    summary = []
    for po in sorted(LOCALE_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.po")):
        language = po.parent.parent.name
        header, old = read_po(po)
        merged = {}
        for msgid, entry in extracted.items():
            previous = old.get(msgid)
            merged[msgid] = Entry(msgid, entry.plural,
                                  previous.msgstr if previous and len(previous.msgstr) == len(entry.msgstr)
                                  else list(entry.msgstr), list(entry.references), previous.fuzzy if previous else False)
        write_po(po, header or default_header(language), merged)
        missing = sum(1 for e in merged.values() if not all(e.msgstr))
        summary.append(f"{language}: {len(merged)} testi, {missing} da tradurre, {len(set(old) - set(merged))} obsoleti tolti")
    return summary


# ------------------------------------------------------------------------------------------------ compilation
def compile_po(po: Path, mo: Path) -> int:
    """GNU .mo writer (as msgfmt): untranslated and fuzzy entries are left out (the English text is shown)."""
    header, entries = read_po(po)
    catalog = {"": header}
    for entry in entries.values():
        if entry.fuzzy or not all(entry.msgstr):
            continue
        key = entry.msgid if entry.plural is None else entry.msgid + "\0" + entry.plural
        catalog[key] = "\0".join(entry.msgstr)
    keys = sorted(catalog)
    ids = b"".join(key.encode("utf-8") + b"\0" for key in keys)
    strs = b"".join(catalog[key].encode("utf-8") + b"\0" for key in keys)
    offsets, id_pos, str_pos = [], 0, 0
    for key in keys:
        id_len, str_len = len(key.encode("utf-8")), len(catalog[key].encode("utf-8"))
        offsets.append((id_len, id_pos, str_len, str_pos))
        id_pos += id_len + 1
        str_pos += str_len + 1
    count = len(keys)
    key_start = 7 * 4 + 16 * count
    value_start = key_start + len(ids)
    output = struct.pack("Iiiiiii", 0x950412DE, 0, count, 7 * 4, 7 * 4 + count * 8, 0, 0)
    output += b"".join(struct.pack("ii", id_len, key_start + id_off) for id_len, id_off, _, _ in offsets)
    output += b"".join(struct.pack("ii", s_len, value_start + s_off) for _, _, s_len, s_off in offsets)
    mo.parent.mkdir(parents=True, exist_ok=True)
    mo.write_bytes(output + ids + strs)
    return count - 1


def compile_all() -> list[str]:
    return [f"{po.parent.parent.name}: {compile_po(po, po.with_suffix('.mo'))} testi tradotti"
            for po in sorted(LOCALE_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.po"))]


def check() -> list[str]:
    extracted = extract()
    problems = []
    for po in sorted(LOCALE_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.po")):
        language = po.parent.parent.name
        _, entries = read_po(po)
        for msgid in sorted(set(extracted) - set(entries)):
            problems.append(f"{language}: non nel .po (eseguire update): {msgid[:70]!r}")
        for msgid, entry in sorted(entries.items()):
            if msgid in extracted and not all(entry.msgstr):
                problems.append(f"{language}: da tradurre: {msgid[:70]!r}")
    return problems


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command == "update":
        print("\n".join(update()))
    elif command == "compile":
        print("\n".join(compile_all()))
    elif command == "check":
        problems = check()
        print("\n".join(problems) or "tutte le traduzioni sono complete")
        return 1 if problems else 0
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
