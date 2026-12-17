"""Check of a game folder (games/<set>/ or local/<set>/) before it is used or shared: `pysg check-game`.

Community folders (games/<set>/, or local folders checked with --community) may only hold data: profile.json,
cheats.txt, sound.json, tracks.txt, notes.md. Code (Lua, PowerShell, Python, executables...) is refused: it would
run on the computer of everyone who installs the profile. The user's own folders may keep hand-written cheats.lua
and sound.ps1 (reported as not shareable).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import game_data
from .i18n import tr
from .sprite_fixes import load_fixes

GRAPHICS = {"cps1", "cps2", "neogeo", "megadrive", "m4", "bublbobl", "konami88"}
FAMILY_GRAPHICS = {"cps1", "cps2", "neogeo", "megadrive"}
COMMUNITY_FILES = {game_data.PROFILE_FILE, game_data.CHEATS_DATA_FILE, game_data.SOUND_JSON_FILE,
                   game_data.TRACKS_FILE, game_data.NOTES_FILE}
LOCAL_ONLY_FILES = {game_data.CHEATS_FILE, game_data.SOUND_PS1_FILE}
CODE_SUFFIXES = {".lua", ".ps1", ".psm1", ".py", ".pyw", ".cmd", ".bat", ".exe", ".dll", ".js", ".vbs", ".sh"}
LIVE_CODE_RE = re.compile(r"^live(:\d+)?$")    # tracks.txt: the game's own sound, recorded from that frame
SOUND_KEYS = {"protocol", "cmd", "irq", "qs_cmd", "qs_wait", "qs_wait_max", "boot", "gap", "stop", "idle", "patch",
              "halt", "kick", "source", "mb_cpu", "mb_music", "mb_sfx", "mb_ready", "poke16", "call", "call_queue", "call_stub", "call_stack",
              "learn_stop"}
OBJECT_GROUPINGS = {"megadrive": ("vram_block", "contact", "owner"), "cps1": ("grid", "contact"),
                    "cps2": ("auto", "blocks", "contact")}
PROFILE_KEYS = {"setname", "title", "graphics", "hardware_profile", "capture_frames", "audio", "audio_auto",
                "capture_sampling", "auto_cheats", "auto_tour", "graphics_options", "level_addr", "notes",
                "controls_note", "sprite_owner"}
TRACK_RE = re.compile(r"^(music|sfx|voice)_[A-Za-z0-9_]+\.wav$")
CHEAT_DIRECTIVES = {"start", "cpu", "write", "setbits", "level", "choice", "player"}


@dataclass
class Finding:
    level: str          # "error" | "warning"
    message: str

    @property
    def label(self) -> str:
        return tr("ERROR") if self.level == "error" else tr("WARNING")


def _number(text) -> int | None:
    try:
        return int(str(text), 0)
    except (TypeError, ValueError):
        return None


def _work_ram(hardware: dict | None) -> tuple[int, int] | None:
    spec = ((hardware or {}).get("probe") or {}).get("work_ram")
    match = re.match(r"^\s*(\w+)\s*-\s*(\w+)\s*$", str(spec or ""))
    if not match:
        return None
    first, last = _number(match.group(1)), _number(match.group(2))
    return (first, last) if first is not None and last is not None else None


class GameCheck:
    def __init__(self, folder: Path, community: bool, hardware_profiles: list[dict]):
        self.folder = folder
        self.setname = folder.name
        self.community = community
        self.hardware_profiles = hardware_profiles
        self.findings: list[Finding] = []
        self.hardware: dict | None = None

    def error(self, message: str) -> None:
        self.findings.append(Finding("error", message))

    def warning(self, message: str) -> None:
        self.findings.append(Finding("warning", message))

    def has(self, name: str) -> bool:
        """Whether the game has a file: in this folder or, for the user's one, wherever the app would find it."""
        return (self.folder / name).is_file() or (
            not self.community and game_data.find_game_file(self.setname, name) is not None)

    def address(self, text, what: str) -> int | None:
        value = _number(text)
        if value is None or value < 0:
            self.error(tr("{what}: invalid address {text!r} (write for example \"0x10E3B7\")").format(what=what, text=text))
            return None
        ram = _work_ram(self.hardware)
        if ram and not ram[0] <= value <= ram[1]:
            self.warning(tr("{what}: {address} is outside the family's work RAM ({first}-{last}): check it").format(
                what=what, address=f"0x{value:X}", first=f"0x{ram[0]:X}", last=f"0x{ram[1]:X}"))
        return value

    # ------------------------------------------------------------------------------------------------- files
    def check_files(self) -> None:
        for path in sorted(self.folder.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(self.folder).as_posix()
            if path.suffix.lower() in CODE_SUFFIXES:
                if self.community or path.name not in LOCAL_ONLY_FILES:
                    self.error(tr("{file}: code file not allowed in a shared profile").format(file=relative)
                               + (" (" + tr("convert cheats.lua to cheats.txt") + ")"
                                  if path.name == game_data.CHEATS_FILE else ""))
                else:
                    self.warning(tr("{file}: fine for personal use but cannot be shared").format(file=relative))
            elif relative == game_data.SPRITE_FIXES_FILE and not self.community:
                try:
                    load_fixes(path)
                except (OSError, ValueError) as exc:
                    self.error(str(exc))
            elif relative not in COMMUNITY_FILES:
                self.warning(tr("{file}: file not part of the format (allowed: {allowed})").format(
                    file=relative, allowed=', '.join(sorted(COMMUNITY_FILES))))

    # ----------------------------------------------------------------------------------------------- profile
    def check_profile(self) -> dict | None:
        path = self.folder / game_data.PROFILE_FILE
        if not path.is_file() and not self.community:
            # the user's folder may hold only additions (sprite corrections, sound list): the profile is the
            # community's, or the family's for a draft
            path = game_data.find_game_file(self.setname, game_data.PROFILE_FILE)
            if path is None:
                self.warning(tr("no profile.json: the game uses the settings of its family"))
                return None
        if not path.is_file():
            self.error(tr("profile.json is missing"))
            return None
        try:
            profile = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.error(tr("profile.json unreadable: {error}").format(error=exc))
            return None
        if not isinstance(profile, dict):
            self.error(tr("profile.json must contain a JSON object"))
            return None
        for key in sorted(set(profile) - PROFILE_KEYS):
            self.warning(tr("profile.json: unknown key {key!r}").format(key=key))
        if profile.get("setname", self.setname) != self.setname:
            self.error(tr("profile.json: setname {setname!r} differs from the folder name").format(
                setname=profile.get('setname')))
        if not isinstance(profile.get("title"), str) or not profile["title"].strip():
            self.error(tr("profile.json: the title (title) is missing"))
        graphics = profile.get("graphics")
        if graphics not in GRAPHICS:
            self.error(tr("profile.json: unknown graphics {graphics!r} (allowed: {allowed})").format(
                graphics=graphics, allowed=', '.join(sorted(GRAPHICS))))
            return None
        if self.community and graphics not in FAMILY_GRAPHICS:
            self.warning(tr("graphics {graphics!r} is a single-game board: shared profiles are meant for the "
                            "families (cps2, neogeo, megadrive)").format(graphics=graphics))
        from .app import capture_sampling_args, family_of, with_family

        self.hardware = family_of({**profile, "setname": self.setname}, self.hardware_profiles)
        if graphics in FAMILY_GRAPHICS and self.hardware is None:
            self.error(tr("no family in families/hardware_profiles.json for graphics {graphics!r}").format(graphics=graphics))
        try:
            effective = with_family({**profile, "setname": self.setname}, self.hardware_profiles)
        except ValueError as exc:
            self.error(str(exc))
            return None
        try:
            capture_sampling_args(effective)
        except ValueError as exc:
            self.error(str(exc))
        self.check_levels(profile, effective)
        self.check_cheats_and_tour(profile, effective)
        return effective

    def check_levels(self, profile: dict, effective: dict) -> None:
        options = effective.get("graphics_options") or {}
        tour = effective.get("auto_tour") or {}
        level_addr = profile.get("level_addr") or tour.get("level_addr")
        if level_addr is not None:
            self.address(level_addr, tr("level address"))
        if options.get("level_read") == "level" and not level_addr:
            self.error(tr("graphics_options.level_read = \"level\" but the level address is missing "
                          "(level_addr or auto_tour.level_addr): the sheets cannot be split by level"))
        for number, name in (options.get("level_names") or {}).items():
            if _number(number) is None or not isinstance(name, str) or not name:
                self.error(tr("graphics_options.level_names: invalid entry {number!r}: {name!r}").format(
                    number=number, name=name))
        grouping = options.get("object_grouping")
        groupings = OBJECT_GROUPINGS.get(effective.get("graphics"), ())
        if grouping is not None and grouping not in groupings:
            self.error(tr("graphics_options.object_grouping: {value!r} is not one of {choices}").format(
                value=grouping, choices=", ".join(groupings) or "-"))
        linked = options.get("linked_colors")
        if linked is not None and not (isinstance(linked, list) and all(
                isinstance(colors, list) and len(colors) > 1 and all(
                    type(color) is int and 0 <= color < 32 for color in colors) for colors in linked)):
            self.error(tr("graphics_options.linked_colors: write {example} (colour groups 0-31)").format(
                example="[[30, 31]]"))
        owner = profile.get("sprite_owner")
        if owner is not None:
            if not isinstance(owner, dict) or not re.fullmatch(r"[AD][0-7]", str(owner.get("register", ""))) \
                    or not all(isinstance(owner.get(key), int) and owner[key] > 0 for key in ("entries", "stride")):
                self.error(tr("sprite_owner: write {example}").format(
                    example='{"table": "0xFFE000", "entries": 80, "stride": 8, "register": "A5"}'))
            else:
                self.address(owner.get("table"), tr("sprite list"))
        if grouping == "owner" and owner is None:
            self.warning(tr("graphics_options.object_grouping = \"owner\" without sprite_owner: the captures "
                            "cannot record the sprites' owners, the grouping falls back to contact"))

    def check_cheats_and_tour(self, profile: dict, effective: dict) -> None:
        cheats = profile.get("auto_cheats")
        has_cheats = self.has(game_data.CHEATS_DATA_FILE) or (not self.community and self.has(game_data.CHEATS_FILE))
        planes: list = []
        if cheats is not None:
            if not isinstance(cheats, dict):
                self.error(tr("auto_cheats must be an object"))
            else:
                levels = cheats.get("levels", 1)
                if not isinstance(levels, int) or levels < 1:
                    self.error(tr("invalid auto_cheats.levels: {value!r}").format(value=levels))
                planes = cheats.get("planes") or []
                if not isinstance(planes, list) or not all(isinstance(item, str) for item in planes):
                    self.error(tr("auto_cheats.planes must be a list of names"))
                    planes = []
                if not has_cheats:
                    self.error(tr("auto_cheats without a cheats file (cheats.txt)"))
        tour = profile.get("auto_tour")
        if tour is None:
            return
        if not isinstance(tour, dict):
            self.error(tr("auto_tour must be an object"))
            return
        if not tour.get("level_addr"):
            self.error(tr("auto_tour without level_addr: the tour cannot tell when the level changes"))
        last = tour.get("last_level", 7)
        if not isinstance(last, int) or last < 1:
            self.error(tr("invalid auto_tour.last_level: {value!r}").format(value=last))
        choice = tour.get("default_choice")
        if choice is not None and (not isinstance(choice, int) or not 0 <= choice < max(1, len(planes))):
            self.error(tr("auto_tour.default_choice {value!r} outside the auto_cheats.planes list").format(value=choice))
        if not has_cheats:
            self.error(tr("auto_tour without a cheats file: the automatic tour needs at least infinite lives"))
        for key, value in ((effective.get("auto_tour") or {}).get("env") or {}).items():
            if not str(key).startswith("SG_TOUR_"):
                self.error(tr("auto_tour.env: key not allowed {key!r}").format(key=key))
            elif key.endswith("_ADDR"):
                self.address(value, f"auto_tour.env.{key}")

    # ------------------------------------------------------------------------------------------ data files
    def check_cheats_file(self, effective: dict | None) -> None:
        path = self.folder / game_data.CHEATS_DATA_FILE
        if not path.is_file():
            return
        level_addr = None
        if effective:
            level_addr = _number(effective.get("level_addr") or (effective.get("auto_tour") or {}).get("level_addr"))
        for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            words = line.split()
            where = tr("{file} line {number}").format(file="cheats.txt", number=number)
            directive = words[0]
            if directive not in CHEAT_DIRECTIVES:
                self.error(tr("{where}: unknown directive {directive!r} (allowed: {allowed})").format(
                    where=where, directive=directive, allowed=', '.join(sorted(CHEAT_DIRECTIVES))))
                continue
            if directive == "cpu":
                if len(words) != 2 or not words[1].startswith(":"):
                    self.error(tr("{where}: cpu needs a tag, for example :maincpu").format(where=where))
                continue
            if directive == "start":
                if len(words) != 2 or _number(words[1]) is None:
                    self.error(tr("{where}: start needs a frame number").format(where=where))
                continue
            if directive == "player":
                if len(words) != 2 or not (words[1] == "all" or (_number(words[1]) or 0) in (1, 2, 3, 4)):
                    self.error(tr("{where}: player needs 1-4 or all").format(where=where))
                continue
            expected = {"write": (3,), "setbits": (3,), "level": (2,), "choice": (2, 3)}[directive]
            if len(words) not in expected:
                self.error(tr("{where}: {directive} needs {count} values").format(
                    where=where, directive=directive, count=tr(" or ").join(str(n - 1) for n in expected)))
                continue
            address = self.address(words[1], where)
            if len(words) == 3:
                value = _number(words[2])
                if value is None or not 0 <= value <= 0xFF:
                    self.error(tr("{where}: invalid value {value!r} (one byte, 0-255)").format(where=where, value=words[2]))
            if directive == "level" and address is not None and level_addr is not None and address != level_addr:
                self.warning(tr("{where}: level at {address} but the profile uses {profile}").format(
                    where=where, address=f"0x{address:X}", profile=f"0x{level_addr:X}"))

    def check_tracks(self) -> None:
        path = self.folder / game_data.TRACKS_FILE
        if not path.is_file():
            return
        names = set()
        try:
            lines = path.read_text(encoding="ascii").splitlines()
        except UnicodeDecodeError:
            self.error(tr("tracks.txt: ASCII characters only (MAME writes the files with these names)"))
            return
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            fields = line.split("|")
            where = tr("{file} line {number}").format(file="tracks.txt", number=number)
            if len(fields) != 3:
                self.error(tr("{where}: format \"code|name.wav|seconds\"").format(where=where))
                continue
            code, name, seconds = (field.strip() for field in fields)
            if _number(code) is None and not LIVE_CODE_RE.match(code):
                self.error(tr("{where}: invalid code {code!r}").format(where=where, code=code))
            if not TRACK_RE.match(name):
                self.error(tr("{where}: name {name!r}: it must start with music_, sfx_ or voice_ and end with .wav").format(
                    where=where, name=name))
            elif name in names:
                self.error(tr("{where}: repeated name {name}").format(where=where, name=name))
            names.add(name)
            try:
                if float(seconds) <= 0:
                    raise ValueError
            except ValueError:
                self.error(tr("{where}: invalid maximum length {value!r}").format(where=where, value=seconds))

    def check_sound(self, effective: dict | None) -> None:
        path = self.folder / game_data.SOUND_JSON_FILE
        if path.is_file():
            try:
                config = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as exc:
                self.error(tr("sound.json unreadable: {error}").format(error=exc))
                return
            for key in sorted(set(config) - SOUND_KEYS):
                self.warning(tr("sound.json: unknown key {key!r}").format(key=key))
            if not self.has(game_data.TRACKS_FILE):
                self.error(tr("sound.json without tracks.txt"))
        elif (effective and effective.get("audio") and not effective.get("audio_auto")
              and not (not self.community and (self.has(game_data.SOUND_PS1_FILE) or self.has(game_data.SOUND_JSON_FILE)))):
            self.error(tr("audio enabled but no configuration (sound.json + tracks.txt)"))

    def run(self) -> list[Finding]:
        if not self.folder.is_dir():
            self.error(tr("folder does not exist: {folder}").format(folder=self.folder))
            return self.findings
        self.check_files()
        effective = self.check_profile()
        self.check_cheats_file(effective)
        self.check_tracks()
        self.check_sound(effective)
        return self.findings


def check_game_folder(folder: Path, community: bool | None = None,
                      hardware_profiles: list[dict] | None = None) -> list[Finding]:
    """Findings for a game folder; community defaults to True for folders under games/."""
    from .hardware_profiles import load_hardware_profiles

    folder = Path(folder)
    if community is None:
        community = folder.parent.name == game_data.COMMUNITY_DIR.name
    if hardware_profiles is None:
        hardware_profiles = load_hardware_profiles(game_data.HARDWARE_PROFILES_FILE)
    return GameCheck(folder, community, hardware_profiles).run()
