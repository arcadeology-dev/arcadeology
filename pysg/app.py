"""Windows desktop interface for capturing and extracting MAME game assets."""
from __future__ import annotations

import json
from html import escape as html_escape
import os
import re
import subprocess
import sys
import shutil
import time
from datetime import datetime
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Callable

from PySide6.QtCore import QSettings, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import (QCloseEvent, QColor, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPixmap,
                           QShortcut, QTextCursor, QTransform)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QStyle,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from .session_processing import (
    collect_graphics_result,
    load_graphics_status,
    save_graphics_attempt,
)
from . import __version__, desktop_notices, disk_space, game_data, notice, paths, power
from .desktop_notices import DesktopNotices
from .orientation import parse_orientation
from .taskbar_progress import TaskbarProgress
from .cartridges import Cartridge, cartridge_files, cartridge_folders, find_cartridges
from .i18n import N_, ntr, tr
from .activity_bar import ActivityBar, app_icon, svg_icon
from .theme import THEME_LABELS, THEMES, apply_theme, set_status_state, theme_name
from .keep_awake import keep_awake
from .process_tree import CREATE_SUSPENDED, ProcessTree
from .hardware_profiles import (
    load_hardware_profiles,
    match_hardware_profiles,
    parse_mame_machine_xml,
    summarize_mame_inventory,
)
from .profile_drafts import (
    load_profile_drafts,
    missing_roms,
    parse_mame_title,
    romset_is_verified,
    rom_problems,
    romset_runs_anyway,
    save_profile_drafts,
)

APP_NAME = "Arcadeology"
ROOT = paths.DATA_DIR          # the user's data: sessions/, output/, local/ (the project folder from the sources)
APP_DIR = paths.APP_DIR       # the program: capture.ps1, soundtest.ps1, mame_probe/
PROFILE_DRAFTS_FILE = game_data.PROFILE_DRAFTS_FILE
HARDWARE_PROFILES_FILE = game_data.HARDWARE_PROFILES_FILE
ProgressCallback = Callable[[int, int, str], None]
ProcessTreeCallback = Callable[[ProcessTree | None], None]
Operation = Callable[[Callable[[str], None], ProgressCallback, ProcessTreeCallback], object]
SOUNDTEST_TRACK_RE = re.compile(
    r"^traccia (\d+) codice \S+ -> (.+): [\d.,]+ s registrati$"
)


class JobThread(QThread):
    log_line = Signal(str)
    progress = Signal(int, int, str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, operation: Operation):
        super().__init__()
        self.operation = operation
        self.cancel_requested = Event()
        self._process_tree_lock = Lock()
        self._process_tree: ProcessTree | None = None

    def set_process_tree(self, process_tree: ProcessTree | None) -> None:
        with self._process_tree_lock:
            self._process_tree = process_tree
            cancel_requested = self.cancel_requested.is_set()
        if process_tree is not None and cancel_requested:
            process_tree.close()

    def cancel(self) -> None:
        self.cancel_requested.set()
        with self._process_tree_lock:
            process_tree = self._process_tree
        if process_tree is not None:
            process_tree.close()

    def run(self) -> None:
        try:
            # no idle sleep while the job runs (it does not stop the laptop lid action)
            with keep_awake():
                result = self.operation(
                    self.log_line.emit,
                    self.progress.emit,
                    self.set_process_tree,
                )
            if not self.cancel_requested.is_set():
                self.completed.emit(result)
        except SystemExit as exc:
            if self.cancel_requested.is_set():
                return
            if exc.code in (None, 0):
                self.completed.emit(None)
            else:
                self.failed.emit(str(exc.code))
        except Exception as exc:
            if not self.cancel_requested.is_set():
                self.failed.emit(str(exc))


def load_profiles(hardware_profiles: list[dict] | None = None) -> dict[str, dict]:
    """Effective game profiles: games/<set>/ and local/<set>/ (local wins), each on top of its machine family
    (families/hardware_profiles.json). May be empty (only family drafts then)."""
    if hardware_profiles is None:
        hardware_profiles = load_hardware_profiles(HARDWARE_PROFILES_FILE)
    return {setname: with_family(profile, hardware_profiles)
            for setname, profile in game_data.load_game_profiles().items()}


def capture_sampling_args(profile: dict | None) -> list[str]:
    """capture.ps1 arguments for the profile's sparse share sampling (CPS-2 :gfxram), if configured."""
    sampling = (profile or {}).get("capture_sampling")
    if not isinstance(sampling, dict):
        return []
    arguments = []
    if "every" in sampling or "share_every" not in sampling:
        # sampled shares (CPS-2 :gfxram); Neo Geo profiles only use share_every (sparse VRAM)
        every = sampling.get("every")
        phase = sampling.get("phase", 0)
        if not isinstance(every, int) or every <= 0 or not isinstance(phase, int) or phase < 0:
            raise ValueError(tr("Invalid capture_sampling in the {setname} profile: {sampling}").format(
                setname=profile.get('setname'), sampling=sampling))
        arguments = ["-SampleEvery", str(every), "-SamplePhase", str(phase)]
    share_every = sampling.get("share_every")
    if share_every is not None:
        share_phase = sampling.get("share_phase", 1)
        if not isinstance(share_every, int) or share_every <= 0 or not isinstance(share_phase, int) or share_phase < 1:
            raise ValueError(tr("Invalid capture_sampling in the {setname} profile: {sampling}").format(
                setname=profile.get('setname'), sampling=sampling))
        arguments += ["-ShareEvery", str(share_every), "-SharePhase", str(share_phase)]
    return arguments


# family audio_auto -> (pysg command writing local/<set>/sound.json + tracks.txt, label)
AUDIO_SETUP = {
    "cps1_latch": ("cps1-audio-setup", "CPS-1"),
    "cps2_qsound": ("cps2-audio-setup", "CPS-2"),
    "neogeo_latch": ("neogeo-audio-setup", "Neo Geo"),
}


def has_scanned_effects(track_file: Path) -> bool:
    """The track list still has scanned, ungrouped effects (sfx_NNN.wav): group them after the extraction."""
    from .sfx_groups import SCANNED_RE

    try:
        lines = track_file.read_text(encoding="ascii").splitlines()
    except OSError:
        return False
    return any(len(line.split("|")) >= 3 and SCANNED_RE.match(line.split("|")[1].strip()) for line in lines)


def profile_has_audio(profile: dict | None) -> bool:
    """Audio extraction is available with a configured sound test or an automatic family setup (CPS-2 QSound)."""
    return bool(profile and (profile.get("audio") or profile.get("audio_auto")))


def merge_profile(base: dict, override: dict) -> dict:
    """`override` on top of `base`; nested dicts (capture_sampling, graphics_options, auto_tour, env...) merged."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_profile(merged[key], value)
        else:
            merged[key] = value
    return merged


def family_of(profile: dict, hardware_profiles: list[dict]) -> dict | None:
    """The machine family of a game profile: `hardware_profile` id if given, else the family whose app_profile uses
    the same graphics pipeline (cps2, neogeo). Single-board games (gng, bublbobl, 88games) have none."""
    wanted = profile.get("hardware_profile")
    for hardware in hardware_profiles:
        family = hardware.get("app_profile")
        if not isinstance(family, dict):
            continue
        if hardware.get("id") == wanted or (not wanted and family.get("graphics") == profile.get("graphics")):
            return hardware
    return None


def resolve_tour_template(profile: dict, hardware: dict | None) -> dict:
    """auto_tour.env = the family tour template's inputs (auto_tour.template) + the game's own env on top."""
    tour = profile.get("auto_tour")
    if not isinstance(tour, dict) or not tour.get("template") or hardware is None:
        return profile
    template = (hardware.get("tour_templates") or {}).get(tour["template"])
    if not isinstance(template, dict):
        raise ValueError(tr("{setname}: tour template {template!r} missing in {family}").format(
            setname=profile.get('setname'), template=tour['template'], family=hardware.get('id')))
    env = {**(template.get("env") or {}), **(tour.get("env") or {})}
    resolved = {**tour, "env": env}
    if template.get("two_players") or tour.get("two_players"):
        resolved["two_players"] = {**(template.get("two_players") or {}), **(tour.get("two_players") or {})}
    return {**profile, "auto_tour": resolved}


def with_family(profile: dict, hardware_profiles: list[dict]) -> dict:
    """Effective profile of a game: its family's app_profile, then the game's own fields on top."""
    hardware = family_of(profile, hardware_profiles)
    if hardware is None:
        return profile
    merged = merge_profile(hardware["app_profile"], profile)
    merged.setdefault("hardware_profile", hardware["id"])
    return resolve_tour_template(merged, hardware)


def remove_partial(root: Path, path: Path, log: Callable[[str], None] | None = None, attempts: int = 10) -> bool:
    """Deletes a folder a cancelled job left half made, only inside `root` (MAME may hold its files a moment after
    being closed: a few tries). True if it is gone."""
    try:
        path, root = Path(path).resolve(), Path(root).resolve()
    except OSError:
        return False
    if path == root or root not in path.parents:
        return False
    for attempt in range(attempts):
        if not path.exists():
            if log and attempt:
                log(tr("Deleted: {path}").format(path=path))
            return True
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            time.sleep(0.3)
    if log:
        log(tr("Could not delete {path}: delete it by hand.").format(path=path))
    return not path.exists()


def stretch_available(profile: dict | None) -> bool:
    """Stretches of a recorded game can be captured: its sprites can be turned into animations (Neo Geo, CPS-1,
    CPS-2, Mega Drive)."""
    return bool(profile) and profile.get("graphics") in ("neogeo", "cps1", "cps2", "megadrive")


def stretch_origin(session: Path) -> Path:
    """The recorded game session a stretch was cut from (<game>_stretch_<first>-<last>); the session itself
    otherwise."""
    name, marker, _ = session.name.partition("_stretch_")
    return session.with_name(name) if marker else session


def session_frame_count(session: Path) -> int:
    try:
        return int(json.loads((session / "manifest.json").read_text(encoding="utf-8")).get("frames", 0))
    except (OSError, ValueError, TypeError):
        return 0


def tour_available(profile: dict | None) -> bool:
    """The automatic tour needs the game's level address (the family template only gives the inputs)."""
    tour = (profile or {}).get("auto_tour")
    return isinstance(tour, dict) and bool(tour.get("level_addr"))


def experimental_family_profile(
    game: str, draft: dict | None, hardware_profiles: list[dict]
) -> dict | None:
    """Family defaults (`app_profile` in hardware_profiles.json) for a draft with verified ROMs whose
    hardware analysis matched that family; marked `experimental`."""
    if not isinstance(draft, dict) or draft.get("rom_status") != "verified":
        return None
    analysis = draft.get("hardware_analysis")
    if not isinstance(analysis, dict) or analysis.get("status") != "completed":
        return None
    candidates = analysis.get("candidates")
    candidate_ids = [
        candidate.get("id") for candidate in candidates if isinstance(candidate, dict)
    ] if isinstance(candidates, list) else []
    # hardware profiles added after the analysis: match the saved MAME driver source file as well
    machine = analysis.get("machine")
    sourcefile = str(machine.get("sourcefile", "")).casefold() if isinstance(machine, dict) else ""
    if sourcefile:
        candidate_ids += [
            hardware.get("id") for hardware in hardware_profiles
            if sourcefile in {str(value).casefold() for value in hardware.get("sourcefiles", [])}
        ]
    for hardware in hardware_profiles:
        family = hardware.get("app_profile")
        if hardware.get("id") in candidate_ids and isinstance(family, dict):
            return resolve_tour_template({
                **family,
                "setname": game,
                "title": draft.get("title", game),
                "experimental": True,
                "hardware_profile": hardware["id"],
            }, hardware)
    return None


def cartridge_profile(cartridge: Cartridge | None, hardware_profiles: list[dict]) -> dict | None:
    """Family defaults for a cartridge (homebrew from a software list): its family is known from the list, so there is
    no ROM check or hardware analysis; marked `experimental` like a draft matched to a family. No audio from the family:
    a game profile with sound.json + tracks.txt turns it on."""
    if cartridge is None:
        return None
    for hardware in hardware_profiles:
        family = hardware.get("app_profile")
        if hardware.get("id") == cartridge.hardware_profile and isinstance(family, dict):
            profile = resolve_tour_template({
                **family,
                "setname": cartridge.name,
                "title": cartridge.title,
                "experimental": True,
                "cartridge": True,
                "hardware_profile": hardware["id"],
            }, hardware)
            profile["audio"] = False
            profile.pop("audio_auto", None)
            return profile
    return None


def auto_cheat_args(profile: dict | None, level: int, plane: int | None) -> list[str]:
    """capture.ps1 -Record arguments for the profile's deterministic cheats (cheats\\<set>.lua).

    The choice is saved next to the .inp (<name>.sgcheat.json) and reapplied by -Playback."""
    cheats = (profile or {}).get("auto_cheats")
    if not isinstance(cheats, dict):
        return []
    levels = int(cheats.get("levels", 1))
    if not 1 <= level <= levels:
        raise ValueError(tr("Starting level {level} outside the range 1-{levels}").format(level=level, levels=levels))
    arguments = ["-AutoCheat", "-Level", str(level)]
    if plane is not None:
        planes = cheats.get("planes") or []
        if not 0 <= plane < len(planes):
            raise ValueError(tr("Choice {choice} not available").format(choice=plane))
        arguments += ["-Plane", str(plane)]
    return arguments


# Labels of the cheat choice that community profiles use ("choice_label"): translated in the interface. Other labels
# and the names of the choices are shown as written in the profile (translated only when the catalogue has them).
CHOICE_LABELS = (N_("Weapon"), N_("Character"), N_("Plane"))


def choice_label(cheats: dict) -> str:
    label = cheats.get("choice_label")
    return tr(str(label)) if label else tr("Choice")


def check_captured_session(manifest: dict, profile: dict | None) -> None:
    """Reject a capture that lacks the runtime data the profile's graphics pipeline needs."""
    graphics = (profile or {}).get("graphics")
    if graphics in ("neogeo", "megadrive", "cps1"):
        if graphics == "neogeo":
            from .boards.snk_neogeo import SESSION_ITEMS
        elif graphics == "cps1":
            from .boards.capcom_cps1 import SESSION_ITEMS
        else:
            from .boards.sega_megadrive import SESSION_ITEMS

        items = manifest.get("frame_items", [])
        tags = {item.get("tag") for item in items if isinstance(item, dict)} if isinstance(items, list) else set()
        missing = set(SESSION_ITEMS) - tags
        if missing:
            raise RuntimeError(tr("The {family} capture is incomplete; missing: {items}").format(
                family=GRAPHICS_LABELS[graphics], items=', '.join(sorted(missing))))
        if graphics != "cps1":
            return
    elif graphics == "cps2":
        from .boards.capcom_cps2 import OBJECT_RAM_SHARES

        shares = manifest.get("frame_shares", [])
        available = ({share.get("tag") for share in shares if isinstance(share, dict)} if isinstance(shares, list)
                     else set())
        missing = set(OBJECT_RAM_SHARES) - available
        if missing:
            raise RuntimeError(tr("The CPS-2 capture is incomplete; missing object RAM shares: {shares}").format(
                shares=', '.join(sorted(missing))))
    else:
        return
    if capture_sampling_args(profile):
        sampled = manifest.get("sampled_frame_shares", [])
        tags = {share.get("tag") for share in sampled if isinstance(share, dict)} if isinstance(sampled, list) else set()
        if not {":gfxram", ":cps_a_regs"} <= tags:
            raise RuntimeError(tr("The {family} capture lacks the :gfxram/:cps_a_regs samples the profile requires")
                               .format(family=GRAPHICS_LABELS[graphics]))


def cps2_extraction_args(profile: dict, sessions: list[Path], output_root: Path,
                         sprites_only: bool = False) -> list[str]:
    """pysg arguments for a supported CPS-2 profile: sheets published under <output_root>\\<set>\\sprites."""
    options = profile.get("graphics_options") or {}
    arguments = ["cps2", *[str(path) for path in sessions], "--output-root", str(output_root)]
    if "scale" in options:
        arguments += ["--scale", str(int(options["scale"]))]
    if "sample_every" in options:
        arguments += ["--sample-every", str(int(options["sample_every"]))]
    if options.get("level_read"):
        arguments += ["--level-read", str(options["level_read"])]
    for number, name in (options.get("level_names") or {}).items():
        arguments += ["--level-name", f"{number}={name}"]
    if options.get("validate"):
        arguments.append("--validate")
    if sprites_only:
        arguments.append("--sprites-only")
    return arguments


def maps_available(profile: dict | None) -> bool:
    """The scroll layers of the family can be put together into maps (cps_maps, md_maps, neogeo_maps)."""
    return bool(profile) and profile.get("graphics") in ("cps1", "cps2", "megadrive", "neogeo")


def maps_args(profile: dict, sessions: list[Path], output_root: Path, mame: Path) -> list[str]:
    """pysg arguments for the maps, published under <output_root>\\<set>\\maps; levels as for the sheets."""
    options = profile.get("graphics_options") or {}
    arguments = ["maps", *[str(path) for path in sessions], "--output-root", str(output_root), "--mame", str(mame)]
    if options.get("level_read"):
        arguments += ["--level-read", str(options["level_read"])]
    for number, name in (options.get("level_names") or {}).items():
        arguments += ["--level-name", f"{number}={name}"]
    return arguments


def fonts_available(profile: dict | None) -> bool:
    """The text layer of the family is read by pysg fonts (Neo Geo fix layer, CPS-1 and CPS-2 scroll1)."""
    return bool(profile) and profile.get("graphics") in ("cps1", "cps2", "neogeo")


def fonts_args(sessions: list[Path], output_root: Path, mame: Path) -> list[str]:
    """pysg arguments for the fonts, published under <output_root>\\<set>\\fonts."""
    return ["fonts", *[str(path) for path in sessions], "--output-root", str(output_root), "--mame", str(mame)]


GRAPHICS_LABELS = {"cps1": "CPS-1", "cps2": "CPS-2", "neogeo": "Neo Geo", "megadrive": "Mega Drive"}
SIDE_PANEL_WIDTH = 260   # default width of the game list (pixels)
BOTTOM_PANEL_HEIGHT = 180   # default height of the log panel (pixels)
# N_: translated where shown (tr(...)), after the language has been chosen
SESSION_COLUMNS = [N_("Session"), N_("Date"), N_("Type"), N_("Frames"), N_("Size"), N_("Levels"), N_("Animations"),
                   N_("Graphics")]
ANIMATIONS_COLUMN = 6
BUSY_COLOR = "#e0a800"          # the Animations cell of the session a job is working on
SESSION_KINDS = (("_stretch_", N_("Animations")), ("_tour", N_("Automatic tour")), ("_play_", N_("Game")),
                 ("_capture_", N_("Demo")))
TOUR_LEVEL_RE = re.compile(r"^level value \d+ \(level (\d+)\)")
GAME_STATUS_ROLE = Qt.ItemDataRole.UserRole + 1
GAME_SYSTEM_ROLE = Qt.ItemDataRole.UserRole + 2     # graphics family (GRAPHICS_LABELS key) or OTHER_SYSTEM
OTHER_SYSTEM = "other"
GAME_STATUS_COLORS = {"supported": "#2e7d32", "draft": "#f9a825", "cartridge": "#f9a825", "unsupported": "#9e9e9e"}
SORT_ROLE = Qt.ItemDataRole.UserRole + 2


class SessionItem(QTreeWidgetItem):
    """Session row: numeric columns (date, frames, size, levels) sort by value, not by text."""

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        tree = self.treeWidget()
        column = tree.sortColumn() if tree is not None else 0
        mine, theirs = self.data(column, SORT_ROLE), other.data(column, SORT_ROLE)
        if mine is not None and theirs is not None:
            return mine < theirs
        return self.text(column).lower() < other.text(column).lower()


class SessionTree(QTreeWidget):
    """Sessions table where the highlighted rows and the ticked ones are always the same: a click on a row takes only
    that one, Ctrl / Shift + click several; a click on a tick box adds or removes its row and leaves the others."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._box_pressed = False
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.itemSelectionChanged.connect(self._tick_selected)
        self.itemChanged.connect(self._select_ticked)

    def add_session(self, item: QTreeWidgetItem) -> None:
        self.addTopLevelItem(item)
        item.setSelected(item.checkState(0) == Qt.CheckState.Checked)

    def _tick_selected(self) -> None:
        blocked = self.blockSignals(True)
        for row in range(self.topLevelItemCount()):
            item = self.topLevelItem(row)
            state = Qt.CheckState.Checked if item.isSelected() else Qt.CheckState.Unchecked
            if item.checkState(0) != state:
                item.setCheckState(0, state)
        self.blockSignals(blocked)

    def _select_ticked(self, item: QTreeWidgetItem, column: int) -> None:
        ticked = item.checkState(0) == Qt.CheckState.Checked
        if column == 0 and item.isSelected() != ticked:         # ticked with the keyboard or by the code
            item.setSelected(ticked)

    def box_item(self, position) -> QTreeWidgetItem | None:
        """The row whose tick box is at `position`."""
        index = self.indexAt(position)
        if not index.isValid() or index.column() != 0:
            return None
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        option.rect = self.visualRect(index)
        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        box = self.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, self)
        return self.itemFromIndex(index) if box.contains(position) else None

    def mousePressEvent(self, event) -> None:
        item = self.box_item(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None
        self._box_pressed = item is not None
        if item is None:
            super().mousePressEvent(event)
        else:
            item.setSelected(not item.isSelected())

    mouseDoubleClickEvent = mousePressEvent

    def mouseMoveEvent(self, event) -> None:
        if not self._box_pressed:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if not self._box_pressed:
            super().mouseReleaseEvent(event)
        self._box_pressed = False


def session_kind(name: str) -> str:
    for marker, label in SESSION_KINDS:
        if marker in name:
            return tr(label)
    return tr("Other")


def directory_size(path: Path) -> int:
    total = 0
    for entry in os.scandir(path):
        if entry.is_dir(follow_symlinks=False):
            total += directory_size(Path(entry.path))
        elif entry.is_file(follow_symlinks=False):
            total += entry.stat().st_size
    return total


def format_size(size: int) -> str:
    if size >= 1 << 30:
        return f"{size / (1 << 30):.2f} GB"
    return f"{size / (1 << 20):.0f} MB"


def tour_levels(session: Path) -> list[int]:
    """Levels reached by an automatic tour, from <session>\\tour_log.txt (empty for other captures)."""
    try:
        lines = (session / "tour_log.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    levels = []
    for line in lines:
        match = TOUR_LEVEL_RE.match(line)
        if match and int(match.group(1)) not in levels:
            levels.append(int(match.group(1)))
    return levels


def published_sheet_sessions(graphics: str, output: Path) -> list[str]:
    """Sessions the sheets currently published in `output` were generated from (from the graphics reports)."""
    from .session_processing import REPORTS_BY_GRAPHICS, report_sessions

    names: list[str] = []
    for report_name in REPORTS_BY_GRAPHICS.get(graphics, ()):
        try:
            report_names = report_sessions(output / report_name, report_name)
        except (OSError, ValueError, TypeError):
            continue
        for name in report_names:
            if name not in names and not name.startswith(("osservazioni salvate:", "saved observations:")):
                names.append(name)
    return names


def is_stretch(name: str) -> bool:
    """A short dense piece of another session, captured for the animations: no backgrounds, few sprites."""
    return "_stretch_" in name


def default_sheet_sessions(names: list[str], published: list[str]) -> list[str]:
    """Sessions ticked when a game is opened, from `names` (newest first): the ones its sheets were generated from,
    otherwise the newest one; stretches only when there is nothing else."""
    whole = [name for name in names if not is_stretch(name)]
    sources = [name for name in whole if name in published]
    return sources or whole[:1] or names[:1]


def pysg_command(arguments: list[str]) -> list[str]:
    """Command line running pysg in a child process with the app's interpreter (pythonw.exe when started from
    Arcadeology.cmd: no console window)."""
    if paths.FROZEN:
        return [str(paths.CLI_EXE), *arguments]     # portable build: the engine is a separate console executable
    return [sys.executable, "-m", "pysg", *arguments]


LEVEL_MIN_FRAMES = 600   # a level counts in the sessions table when the game stays on it for at least 10 s


def read_levels(session: Path, max_level: int | None = None, min_frames: int = LEVEL_MIN_FRAMES) -> list[int]:
    """Levels of a capture from its per-frame `level` read (value + 1; recorded games and tours): levels held for at
    least `min_frames` frames, within 1..max_level (the BIOS boot leaves random values, e.g. 184 in mslug)."""
    try:
        manifest = json.loads((session / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    read = next((r for r in manifest.get("frame_reads", []) if isinstance(r, dict) and r.get("tag") == "level"), None)
    if read is None or read.get("size") != 1:
        return []
    try:
        values = (session / read["file"]).read_bytes()
    except OSError:
        return []
    counts: dict[int, int] = {}
    for value in values:
        counts[value + 1] = counts.get(value + 1, 0) + 1
    return sorted(level for level, count in counts.items()
                  if count >= min_frames and (max_level is None or 1 <= level <= max_level))


def profile_max_level(profile: dict | None) -> int | None:
    """Highest level number of a profile: auto_cheats levels, or a named extra level (gigawing 8 = tutorial)."""
    if not profile:
        return None
    numbers = [int((profile.get("auto_cheats") or {}).get("levels", 0))]
    numbers += [int(key) for key in ((profile.get("graphics_options") or {}).get("level_names") or {})]
    return max(numbers) or None


def tour_two_players(profile: dict | None) -> bool:
    """The tour can be played by two players: the family's tour template (or the game) has `two_players` inputs."""
    tour = (profile or {}).get("auto_tour")
    return isinstance(tour, dict) and bool(tour.get("two_players"))


def tour_environment(profile: dict | None, plane: int | None, base: dict[str, str] | None = None,
                     players: int = 1) -> dict[str, str]:
    """Environment for capture.ps1 -Script mame_probe\\shmup_tour.lua from the profile's `auto_tour`; with
    players=2 the `two_players` inputs on top (coin and Start for two, player 2 mirroring player 1)."""
    tour = (profile or {}).get("auto_tour")
    if not isinstance(tour, dict) or not tour.get("level_addr"):
        raise ValueError(tr("Automatic tour not configured for {setname}").format(
            setname=(profile or {}).get('setname')))
    env = dict(os.environ if base is None else base)
    env["SG_TOUR_LEVEL_ADDR"] = str(tour["level_addr"])
    env["SG_TOUR_LAST"] = str(int(tour.get("last_level", 7)))
    for key, name in (("end_seconds", "SG_TOUR_END_SECONDS"), ("static_seconds", "SG_TOUR_STATIC_SECONDS"),
                      ("max_frames", "SG_TOUR_MAXF")):
        if key in tour:
            env[name] = str(int(tour[key]))
    env["SG_LEVEL"] = "0"                       # cheats: start from level 1 (no level write)
    env["SG_PLANE"] = "" if plane is None else str(plane)
    env["SG_WEAPON"] = ""
    # board / genre specific inputs and stall handling (e.g. Neo Geo run-and-gun: see shmup_tour.lua)
    for key, value in (tour.get("env") or {}).items():
        if not str(key).startswith("SG_TOUR_"):
            raise ValueError(tr("auto_tour.env: key not allowed {key!r}").format(key=key))
        env[str(key)] = str(value)
    env["SG_PLAYERS"] = "1"
    if players == 2:
        if not tour_two_players(profile):
            raise ValueError(tr("Automatic tour for two players not configured for {setname}").format(
                setname=(profile or {}).get('setname')))
        for key, value in tour["two_players"].items():
            if not str(key).startswith("SG_TOUR_"):
                raise ValueError(tr("auto_tour.env: key not allowed {key!r}").format(key=key))
            env[str(key)] = str(value)
        env["SG_PLAYERS"] = "1,2"
    return env


STRETCH_TOOLTIP = N_("Animations of the characters and enemies of the selected recorded game, automatic tour or "
                    "demo: you choose a stretch of it, which is played again saving every frame (Animations tab).")
CAPTURE_SETTINGS_FILE = "capture.json"  # {"clean_nvram": true}: written by capture.ps1 -CleanNvram (new demos)
TOUR_SETTINGS_FILE = "tour.json"        # {"choice": index or null, "players": 1|2}, written by every new tour
TOUR_NAME_RE = re.compile(r"_tour_(2p_)?(.+?)(?:_\d{8}_\d{6})?$")
TOUR_PLAYERS_RE = re.compile(r"players ([\d,]+)")


def choice_key(name: object) -> str:
    """A choice name as it appears in tour session names ("Heavy Machine Gun" -> "heavymachinegun")."""
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def demo_clean_nvram(session: Path) -> bool:
    """Whether a demo capture started from an empty NVRAM (capture.ps1 -CleanNvram): then it plays again identically
    even if other runs changed the game's saved state (high scores) in between."""
    try:
        settings = json.loads((session / CAPTURE_SETTINGS_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    return isinstance(settings, dict) and bool(settings.get("clean_nvram"))


def tour_settings(session: Path, profile: dict | None) -> dict | None:
    """The choice and the number of players an automatic tour was played with, so it can be played again: from
    <session>/tour.json, or for older tours from the session name (the choice in the user's or in the community
    profile, whatever the language of its names) and tour_log.txt. None when the session is not a tour or the
    choice is not known."""
    if not tour_available(profile):
        return None
    try:
        saved = json.loads((session / TOUR_SETTINGS_FILE).read_text(encoding="utf-8"))
        choice = saved.get("choice")
        return {"choice": None if choice is None else int(choice), "players": int(saved.get("players", 1))}
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    match = TOUR_NAME_RE.search(session.name)
    if not match:
        return None
    players = 2 if match.group(1) else 1
    try:
        log = (session / "tour_log.txt").read_text(encoding="utf-8", errors="replace")
        found = TOUR_PLAYERS_RE.search(log.splitlines()[0] if log else "")
        if found:
            players = len(found.group(1).split(","))
    except OSError:
        pass
    suffix = match.group(2)
    lists = [(profile.get("auto_cheats") or {}).get("planes") or []]
    try:
        community = json.loads((game_data.game_layers()[0] / str(profile.get("setname")) / game_data.PROFILE_FILE)
                               .read_text(encoding="utf-8"))
        lists.append((community.get("auto_cheats") or {}).get("planes") or [])
    except (OSError, ValueError, AttributeError):
        pass
    if not lists[0]:
        return {"choice": None, "players": players} if suffix == "auto" else None
    for names in lists:
        keys = [choice_key(name) for name in names]
        if suffix in keys:
            return {"choice": keys.index(suffix), "players": players}
        if suffix.isdigit() and int(suffix) < len(lists[0]):
            return {"choice": int(suffix), "players": players}
    return None


def neogeo_extraction_args(profile: dict, sessions: list[Path], output_root: Path,
                           sprites_only: bool = False) -> list[str]:
    """pysg arguments for a Neo Geo (or Mega Drive: same options) profile: sheets in <output_root>\\<set>\\sprites."""
    options = profile.get("graphics_options") or {}
    command = "megadrive" if profile.get("graphics") == "megadrive" else "neogeo"
    arguments = [command, *[str(path) for path in sessions], "--output-root", str(output_root)]
    if "scale" in options:
        arguments += ["--scale", str(int(options["scale"]))]
    if "sample_every" in options:
        arguments += ["--sample-every", str(int(options["sample_every"]))]
    if options.get("level_read"):
        arguments += ["--level-read", str(options["level_read"])]
    for number, name in (options.get("level_names") or {}).items():
        arguments += ["--level-name", f"{number}={name}"]
    if options.get("validate"):
        arguments.append("--validate")
    if sprites_only:
        arguments.append("--sprites-only")
    return arguments


POWER_CHECK_SECONDS = 5


def power_message(state: power.PowerState | None) -> str:
    if state is not None and state.on_battery:
        return tr("The PC is running on battery: Windows slows the processor down to save power, and this job can "
                  "take up to ten times longer.")
    return tr("Battery saver is on: Windows slows the processor down, and this job can take much longer.")


def parse_soundtest_completion(line: str) -> tuple[int, str] | None:
    match = SOUNDTEST_TRACK_RE.match(line)
    return (int(match.group(1)), match.group(2)) if match else None


def native_path(value: object) -> str:
    r"""A folder as Windows writes it (D:\Games\MAME): Qt's dialogs and older settings use forward slashes."""
    text = str(value or "").strip()
    return os.path.normpath(text) if text else ""


def rom_hint(setname: str, output: str) -> str:
    """An explanation for the most frequent verification failure: a CPS-2 set dumped before MAME needed the
    decryption key (<set>.key, 20 bytes) has every ROM right but cannot start without it."""
    if missing_roms(setname, output) == [f"{setname}.key"] and not re.search(r"(?im)INCORRECT|BAD CHECKSUM", output):
        return "\n\n" + tr(
            "Only {key} is missing: the decryption key of CPS-2 games. Every other ROM is correct, but without the "
            "key MAME cannot start the game. Older ROM sets do not contain it: you need a set updated for recent "
            "MAME versions, with {key} inside the zip."
        ).format(key=f"{setname}.key")
    return ""


PREVIEW_WIDTH, PREVIEW_HEIGHT = 384, 224     # CPS-2 screen at 1:1; Neo Geo (320) and others fit inside
PREVIEW_INTERVAL_MS = 2000


def read_capture_preview(session: Path) -> dict | None:
    """The latest screenshot of a running capture (session/preview.json + shots/<n>.argb, see the spritegrab
    plugin): {"frame", "shot", "image": QImage, "level"}; None while there is none yet or a file is incomplete."""
    try:
        info = json.loads((session / "preview.json").read_text(encoding="utf-8"))
        width, height = int(info["width"]), int(info["height"])
        data = (session / str(info["shot"])).read_bytes()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if width <= 0 or height <= 0 or len(data) < width * height * 4:
        return None
    # uint32 little-endian ARGB = Qt's 32-bit RGB; the alpha byte of MAME's pixels is not meaningful
    image = QImage(data, width, height, width * 4, QImage.Format.Format_RGB32).copy()
    turn = parse_orientation(str(info.get("orientation", "")))      # turned monitor: upright, as on the cabinet
    if turn:
        image = image.transformed(QTransform().rotate(turn))
    reads = info.get("reads") if isinstance(info.get("reads"), dict) else {}
    return {"frame": int(info.get("frame", 0)), "shot": str(info["shot"]), "image": image, "level": reads.get("level"),
            "user_mode": reads.get("user_mode")}


# Every child process (PowerShell scripts, MAME, the engine) runs with a hidden console: the app shows their output in
# its log and progress bar. A console window in front only puzzled users, and closing it stopped the capture. MAME's
# own game window (recorded games) is not a console and still appears.
CREATE_NO_WINDOW = 0x08000000



class WavSpeedMeter:
    """MAME's speed during a sound test (1.0 = real time), from the growth of the WAV it is recording: measured over
    SPEED_WINDOW seconds, so a short pause between two tracks does not show."""

    SPEED_WINDOW = 3.0

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.sample: tuple[Path, int, float] | None = None
        self.speed: float | None = None

    def update(self, now: float | None = None) -> float | None:
        now = time.monotonic() if now is None else now
        try:
            newest = max(self.folder.glob("*.wav"), key=lambda path: path.stat().st_mtime, default=None)
            size = newest.stat().st_size if newest is not None else 0
        except OSError:
            return self.speed
        if newest is None:
            return self.speed
        if self.sample is None or self.sample[0] != newest:
            self.sample = (newest, size, now)
            return self.speed
        path, before, since = self.sample
        if now - since < self.SPEED_WINDOW:
            return self.speed
        channels, rate = wav_format(path)
        speed = power.wav_speed(before, size, now - since, channels, rate)
        if speed is not None:
            self.speed = round(speed, 1)
        self.sample = (path, size, now)
        return self.speed


def wav_format(path: Path) -> tuple[int, int]:
    """(channels, sample rate) from a WAV header; (2, 48000) when it cannot be read yet (MAME's sound test)."""
    try:
        with path.open("rb") as handle:
            header = handle.read(28)
        if len(header) == 28 and header[:4] == b"RIFF" and header[8:12] == b"WAVE":
            channels = int.from_bytes(header[22:24], "little")
            rate = int.from_bytes(header[24:28], "little")
            if channels > 0 and rate > 0:
                return channels, rate
    except OSError:
        pass
    return 2, 48000


def run_process(
    command: list[str],
    cwd: Path,
    log: Callable[[str], None],
    *,
    audio_log: Path | None = None,
    audio_total: int = 0,
    progress: ProgressCallback | None = None,
    process_tree_changed: ProcessTreeCallback | None = None,
    output_lines: list[str] | None = None,
    log_output: bool = True,
    env: dict[str, str] | None = None,
    disk_path: Path | None = None,
    stop_session: Path | None = None,
) -> None:
    """Runs `command` in its own process tree. With `disk_path`, the free space of that drive is watched: below
    disk_space.MIN_FREE_BYTES a capture (`stop_session`) is asked to stop cleanly, then ended after a grace time;
    other commands are ended at once. The job then fails with the reason."""
    log("> " + subprocess.list2cmdline(command))
    process_tree = ProcessTree()
    try:
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_SUSPENDED | CREATE_NO_WINDOW,
            env=env,
        )
    except Exception:
        process_tree.close()
        raise
    try:
        process_tree.assign(process)
        process_tree.resume(process)
    except Exception as exc:
        process_tree.close()
        if process.poll() is None:
            process.kill()
            process.wait()
        raise RuntimeError(f"Unable to control process tree for {command[0]}: {exc}") from exc
    if process_tree_changed is not None:
        process_tree_changed(process_tree)
    assert process.stdout is not None
    stop_monitor = Event()
    reported_tracks = 0
    last_track = ""
    speed_meter = WavSpeedMeter(audio_log.parent) if audio_log is not None else None
    shown_speed: float | None = None

    def report_audio_progress() -> None:
        nonlocal reported_tracks, last_track, shown_speed
        if audio_log is None or progress is None or audio_total <= 0:
            return
        try:
            lines = audio_log.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            return
        changed = False
        for line in lines:
            completion = parse_soundtest_completion(line)
            if completion is None:
                continue
            completed, track_name = completion
            if completed > reported_tracks:
                reported_tracks, last_track, changed = completed, track_name, True
        speed = speed_meter.update() if speed_meter is not None else None
        if speed is not None and speed != shown_speed:
            shown_speed, changed = speed, True
        if changed:
            label = (tr("Audio tracks · {track}").format(track=last_track) if last_track
                     else tr("Audio tracks"))
            if shown_speed is not None:
                label += " · " + tr("speed {speed}x").format(speed=f"{shown_speed:.1f}")
            progress(min(reported_tracks, audio_total), audio_total, label)

    monitor: Thread | None = None
    if audio_log is not None and progress is not None and audio_total > 0:
        def watch_audio_log() -> None:
            while not stop_monitor.wait(0.5):
                report_audio_progress()

        monitor = Thread(target=watch_audio_log, name="soundtest-progress", daemon=True)
        monitor.start()
    watch = None
    if disk_path is not None:
        def stop_for_disk_space() -> None:
            log(watch.message())
            if stop_session is not None:
                disk_space.request_stop(stop_session)
                if not stop_monitor.wait(disk_space.STOP_GRACE_SECONDS) and process.poll() is None:
                    process_tree.close()
            else:
                process_tree.close()

        watch = disk_space.DiskWatch(disk_path, stop_for_disk_space)
        watch.__enter__()
    try:
        with process.stdout:
            for line in process.stdout:
                line = line.rstrip()
                if line:
                    if output_lines is not None:
                        output_lines.append(line)
                    if log_output:
                        log(line)
    finally:
        return_code = process.wait()
        stop_monitor.set()
        if watch is not None:
            watch.__exit__(None, None, None)
            if stop_session is not None:
                (stop_session / disk_space.STOP_REQUEST).unlink(missing_ok=True)
        if monitor is not None:
            monitor.join()
            report_audio_progress()
        try:
            process_tree.close()
        finally:
            if process_tree_changed is not None:
                process_tree_changed(None)
    if watch is not None and watch.triggered:
        message = watch.message()
        if stop_session is not None and (stop_session / "manifest.json").is_file():
            message += " " + tr("The capture so far is kept in {path}.").format(path=stop_session)
        raise RuntimeError(message)
    if return_code:
        raise RuntimeError(f"Command failed with exit code {return_code}: {command[0]}")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.hardware_profiles = load_hardware_profiles(HARDWARE_PROFILES_FILE)
        self.profiles = load_profiles(self.hardware_profiles)
        self.profile_drafts = load_profile_drafts(PROFILE_DRAFTS_FILE)
        self.cartridges: dict[str, Cartridge] = {}
        self.settings = QSettings(*SETTINGS_SCOPE)
        self.worker: JobThread | None = None
        self.selected_game: str | None = None
        self.pending_session: str | None = None
        self.active_graphics_sessions: set[Path] = set()
        self.active_animation_source: Path | None = None   # session a stretch is being taken from
        self.active_animation_stretch: tuple[int, int] | None = None
        self.active_animation_progress = ""
        self._close_requested = False
        self.notices = DesktopNotices(self, self.settings)
        self.taskbar = TaskbarProgress(self)
        self._job_title = ""
        self._job_started = time.monotonic()
        self._job_was_slowed = False
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1040, 700)
        self._build_ui()
        self._load_settings()
        self.scan_roms()

    def _build_ui(self) -> None:
        # VS Code-like frame: activity bar | side panel (game list) | game card and result tabs
        central = QWidget()
        outer_layout = QHBoxLayout(central)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # Paths live in a separate Settings dialog: they are set once
        self.settings_dialog = QDialog(self)
        self.settings_dialog.setWindowTitle(tr("Settings"))
        self.settings_dialog.resize(720, 0)
        settings_layout = QVBoxLayout(self.settings_dialog)
        paths_box = QGroupBox(tr("Folders"))
        paths_form = QFormLayout(paths_box)
        self.mame_path = self._path_row(paths_form, tr("MAME folder"), self._browse_mame)
        self.rom_path = self._path_row(paths_form, tr("ROM folder"), self._browse_roms)
        self.output_path = self._path_row(paths_form, tr("Output folder"), self._browse_output)
        self.m1_path = self._path_row(paths_form, tr("BridgeM1 folder (track lists)"), self._browse_m1)
        self.m1_path.setToolTip(
            tr("BridgeM1 folder with m1.xml and lists\\en: used to configure the audio of CPS-2 and Neo Geo games "
               "automatically.")
        )
        settings_layout.addWidget(paths_box)
        language_box = QGroupBox(tr("Language"))
        language_form = QFormLayout(language_box)
        self.language = QComboBox()
        from . import i18n

        self.language.addItem(tr("Windows language"), "")
        for code, name in i18n.available_languages().items():
            self.language.addItem(name, code)
        saved = str(self.settings.value("language", "") or "")
        self.language.setCurrentIndex(max(0, self.language.findData(saved)))
        self.language.currentIndexChanged.connect(self._language_changed)
        language_form.addRow(tr("Interface language"), self.language)
        settings_layout.addWidget(language_box)
        appearance_box = QGroupBox(tr("Appearance"))
        appearance_form = QFormLayout(appearance_box)
        self.theme = QComboBox()
        for code, label in THEME_LABELS.items():
            self.theme.addItem(tr(label), code)
        self.theme.setCurrentIndex(max(0, self.theme.findData(theme_name(self.settings.value("theme", "")))))
        self.theme.currentIndexChanged.connect(self._theme_changed)
        appearance_form.addRow(tr("Theme"), self.theme)
        self.notifications_check = QCheckBox(tr("When a long job ends or needs you and the app is in the background"))
        self.notifications_check.setChecked(desktop_notices.notifications_enabled(self.settings))
        self.notifications_check.toggled.connect(self._notifications_changed)
        appearance_form.addRow(tr("Windows notifications"), self.notifications_check)
        settings_layout.addWidget(appearance_box)
        about_box = QGroupBox(tr("About Arcadeology"))
        about_layout = QHBoxLayout(about_box)
        about_layout.addWidget(QLabel(f"Arcadeology {__version__}"))
        self.updates_check = QCheckBox(tr("Check for new versions (once a day, on GitHub)"))
        self.updates_check.setChecked(notice.updates_enabled(self.settings))
        self.updates_check.toggled.connect(
            lambda checked: self.settings.setValue(notice.CHECK_UPDATES_KEY, bool(checked)))
        about_layout.addWidget(self.updates_check, 1)
        self.notice_button = QPushButton(tr("License and terms…"))
        self.notice_button.clicked.connect(self.show_notice)
        about_layout.addWidget(self.notice_button)
        settings_layout.addWidget(about_box)
        close_settings = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_settings.rejected.connect(self.settings_dialog.reject)
        settings_layout.addWidget(close_settings)
        self.settings_dialog.finished.connect(lambda *_: self._settings_closed())
        for edit in (self.mame_path, self.rom_path, self.output_path, self.m1_path):
            edit.editingFinished.connect(self._update_settings_banner)

        self.activity_bar = ActivityBar()
        self.activity_bar.add("games", tr("Games (Ctrl+B shows or hides the list)"), kind="toggle")
        self.activity_bar.add("sessions", tr("Sessions"))
        self.activity_bar.add("sprites", tr("Sprites"))
        self.activity_bar.add("audio", tr("Audio"))
        self.activity_bar.add("animations", tr("Animations"))
        self.activity_bar.add("maps", tr("Maps"))
        self.activity_bar.add("log", tr("Log (Ctrl+J shows or hides the panel)"), kind="toggle")
        self.activity_bar.add_stretch()
        self.settings_button = self.activity_bar.add("settings", tr("Settings…"), kind="action")
        self.activity_bar.set_colors(THEMES[theme_name(self.settings.value("theme", ""))])
        self.activity_bar.triggered.connect(self._activity_triggered)
        outer_layout.addWidget(self.activity_bar)

        # side panel: the ROM sets
        self.side_panel = QWidget()
        self.side_panel.setObjectName("sidePanel")
        self.side_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        game_layout = QVBoxLayout(self.side_panel)
        game_layout.setContentsMargins(10, 8, 6, 8)
        side_header = QHBoxLayout()
        side_title = QLabel(tr("Games").upper())
        side_title.setObjectName("sidePanelTitle")
        side_header.addWidget(side_title)
        side_header.addStretch(1)
        self.scan_button = QToolButton()
        self.scan_button.setObjectName("sidePanelButton")
        self.scan_button.setToolTip(tr("Scan ROMs"))
        self.scan_button.setAccessibleName(tr("Scan ROMs"))
        self.scan_button.clicked.connect(self.scan_roms)
        side_header.addWidget(self.scan_button)
        game_layout.addLayout(side_header)
        self.game_search = QLineEdit()
        self.game_search.setPlaceholderText(tr("Search by name or set…"))
        self.game_search.setClearButtonEnabled(True)
        self.game_search.textChanged.connect(lambda *_: self._apply_game_filter())
        game_layout.addWidget(self.game_search)
        self.game_system = QComboBox()
        self.game_system.setToolTip(tr("Show only the games of one system"))
        self.game_system.setAccessibleName(tr("System"))
        self._fill_game_systems({})
        self.game_system.currentIndexChanged.connect(lambda *_: self._game_system_changed())
        game_layout.addWidget(self.game_system)
        self.only_supported = QCheckBox(tr("Only supported games and drafts"))
        self.only_supported.toggled.connect(lambda *_: self._apply_game_filter())
        game_layout.addWidget(self.only_supported)
        self.games = QListWidget()
        self.games.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.games.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.games.setUniformItemSizes(True)
        self.games.currentItemChanged.connect(self._game_changed)
        game_layout.addWidget(self.games)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.side_panel)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(16, 10, 16, 6)
        self.settings_banner = QLabel("")
        self.settings_banner.setWordWrap(True)
        self.settings_banner.setObjectName("settingsBanner")   # colours from the theme (pysg/theme.py)
        self.settings_banner.setVisible(False)
        right_layout.addWidget(self.settings_banner)
        # game card, kept short: title + set name + draft actions on one row, the state as chips, one note saying
        # what to do next (only when there is something to do) and the technical details folded away
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.game_title = QLabel("")
        self.game_title.setObjectName("gameTitle")
        self.game_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title_row.addWidget(self.game_title)
        self.game_setname = QLabel("")
        self.game_setname.setObjectName("gameSummary")
        self.game_setname.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title_row.addWidget(self.game_setname, 0, Qt.AlignmentFlag.AlignBaseline)
        title_row.addStretch(1)
        self.create_profile_button = QPushButton(tr("Create draft profile"))
        self.create_profile_button.clicked.connect(self.create_profile_draft)
        title_row.addWidget(self.create_profile_button)
        self.analyze_hardware_button = QPushButton(tr("Analyse hardware"))
        self.analyze_hardware_button.clicked.connect(self.analyze_hardware)
        title_row.addWidget(self.analyze_hardware_button)
        right_layout.addLayout(title_row)
        chips_row = QHBoxLayout()
        self.game_chips = QHBoxLayout()
        self.game_chips.setSpacing(6)
        chips_row.addLayout(self.game_chips, 1)
        self.details_button = QToolButton()
        self.details_button.setText(tr("Details"))
        self.details_button.setCheckable(True)
        self.details_button.setAutoRaise(True)
        self.details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_button.setChecked(self.settings.value("game_details_visible", False, type=bool))
        self.details_button.toggled.connect(self._details_toggled)
        chips_row.addWidget(self.details_button)
        right_layout.addLayout(chips_row)
        self.game_summary = QLabel(tr("Select a game."))
        self.game_summary.setObjectName("gameSummary")
        self.game_summary.setWordWrap(True)
        self.game_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right_layout.addWidget(self.game_summary)
        self.game_details = QLabel("")
        self.game_details.setObjectName("gameSummary")
        self.game_details.setWordWrap(True)
        self.game_details.setTextFormat(Qt.TextFormat.RichText)
        self.game_details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.game_details.linkActivated.connect(lambda link: QDesktopServices.openUrl(QUrl(link)))
        right_layout.addWidget(self.game_details)

        actions_row = QHBoxLayout()
        capture_box = QGroupBox(tr("Capture"))
        capture_layout = QHBoxLayout(capture_box)
        self.capture_button = QPushButton(tr("Demo"))
        self.capture_button.setToolTip(tr(
            "Starts the game without playing and captures what it shows by itself (title, high scores, demo) "
            "for the given number of frames.\n"
            "Useful for a first test and for validation; the demo usually covers only a few levels: "
            "for full coverage record a game or use the automatic tour."
        ))
        self.capture_button.clicked.connect(self.capture_graphics)
        self.record_button = QPushButton(tr("Game"))
        self.record_button.setToolTip(tr("You play in MAME; when MAME is closed the game is replayed and captured"))
        self.record_button.clicked.connect(self.record_gameplay)
        self.tour_button = QPushButton(tr("Automatic tour"))
        self.tour_button.setToolTip(tr(
            "The game completes itself with infinite lives and invincibility (automatic cheats) and is captured: "
            "every level without playing. It takes about 15-30 minutes."
        ))
        self.tour_button.clicked.connect(self.start_tour)
        self.frame_count = QSpinBox()
        self.frame_count.setRange(1, 1_000_000)
        self.frame_count.setValue(12000)
        self.frame_count.setSuffix(" " + tr("frames"))
        self.frame_count.setToolTip(tr("Length of the demo capture (about 60 frames per second of play)"))
        for widget in (self.capture_button, self.frame_count, self.record_button, self.tour_button):
            capture_layout.addWidget(widget)
        actions_row.addWidget(capture_box)
        extract_box = QGroupBox(tr("Extract"))
        extract_layout = QHBoxLayout(extract_box)
        self.extract_button = QPushButton(tr("Generate sprite sheets"))
        self.extract_button.setToolTip(tr("Processes the sessions ticked in the table: sprite and background sheets"))
        self.extract_button.clicked.connect(lambda: self.extract_graphics())
        self.extract_button.setProperty("primary", True)   # main action: dark (light theme) / accent (dark theme)
        self.audio_button = QPushButton(tr("Extract audio"))
        self.audio_button.clicked.connect(self.extract_audio)
        extract_layout.addWidget(self.extract_button)
        self.maps_button = QPushButton(tr("Rebuild the maps"))
        self.maps_button.setToolTip(tr("Puts together the backgrounds of the ticked sessions into maps of the levels: "
                                       "one picture per zone and layer, and one of all the layers"))
        self.maps_button.clicked.connect(self.extract_maps)
        extract_layout.addWidget(self.audio_button)
        extract_layout.addWidget(self.maps_button)
        self.fonts_button = QPushButton(tr("Extract the fonts"))
        self.fonts_button.setToolTip(tr("Finds the fonts drawn by the text layer in the ticked sessions: a picture of "
                                        "the characters, a bitmap font (.fnt) and a preview for each"))
        self.fonts_button.clicked.connect(self.extract_fonts)
        extract_layout.addWidget(self.fonts_button)
        actions_row.addWidget(extract_box)
        actions_row.addStretch(1)
        right_layout.addLayout(actions_row)

        # Preview of a running capture: the latest screenshot written by the plugin (preview.json), so the user sees
        # what MAME is doing while it runs hidden and fast. Shown only during captures.
        self.capture_preview = QFrame()
        self.capture_preview.setObjectName("capturePreview")
        preview_layout = QHBoxLayout(self.capture_preview)
        preview_layout.setContentsMargins(0, 4, 0, 4)
        self.preview_image = QLabel()
        self.preview_image.setFixedSize(PREVIEW_WIDTH, PREVIEW_HEIGHT)
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image.setObjectName("previewImage")
        preview_layout.addWidget(self.preview_image)
        preview_text = QVBoxLayout()
        preview_title = QLabel(tr("Capture preview"))
        preview_title.setObjectName("panelTitle")
        preview_text.addWidget(preview_title)
        self.preview_caption = QLabel()
        self.preview_caption.setWordWrap(True)
        preview_text.addWidget(self.preview_caption)
        preview_note = QLabel(tr("MAME runs in the background without a window, faster than the real game: the "
                                 "picture is updated every few seconds."))
        preview_note.setWordWrap(True)
        preview_note.setObjectName("gameSummary")
        preview_text.addWidget(preview_note)
        preview_text.addStretch(1)
        preview_layout.addLayout(preview_text, 1)
        self.capture_preview.hide()
        right_layout.addWidget(self.capture_preview)
        self.preview_session: Path | None = None
        self._preview_stamp: tuple | None = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(PREVIEW_INTERVAL_MS)
        self._preview_timer.timeout.connect(self._update_preview)

        # sessions table
        session_box = QWidget()
        session_layout = QVBoxLayout(session_box)
        session_layout.setContentsMargins(0, 0, 0, 0)
        session_layout.addWidget(QLabel(tr("Choose the session to use. For \"{button}\" you can choose several (Ctrl + click or the tick boxes).").format(
            button=tr("Generate sprite sheets"))))
        self.sessions = SessionTree()
        self.sessions.setColumnCount(len(SESSION_COLUMNS))
        self.sessions.setHeaderLabels([tr(column) for column in SESSION_COLUMNS])
        self.sessions.setRootIsDecorated(False)
        self.sessions.setSortingEnabled(True)
        self.sessions.itemChanged.connect(self._sessions_changed)
        self.sessions.itemSelectionChanged.connect(lambda: self._set_actions_enabled(True))
        session_layout.addWidget(self.sessions, 1)
        session_buttons = QHBoxLayout()
        self.delete_session_button = QPushButton(tr("Delete selected sessions…"))
        self.delete_session_button.clicked.connect(self.delete_selected_sessions)
        self.open_session_button = QPushButton(tr("Open session folder"))
        self.open_session_button.clicked.connect(self.open_selected_session)
        self.open_output_button = QPushButton(tr("Open output folder"))
        self.open_output_button.clicked.connect(self.open_output)
        self.stretch_button = QPushButton(tr("Extract animations…"))
        self.stretch_button.setToolTip(tr(STRETCH_TOOLTIP))
        self.stretch_button.clicked.connect(self.capture_stretch)
        session_buttons.addWidget(self.delete_session_button)
        session_buttons.addWidget(self.open_session_button)
        session_buttons.addWidget(self.stretch_button)
        session_buttons.addStretch(1)
        session_buttons.addWidget(self.open_output_button)
        session_layout.addLayout(session_buttons)

        from .animation_view import AnimationPanel
        from .map_view import MapPanel
        from .results_view import AudioPanel, SpritePanel

        self.result_tabs = QTabWidget()
        self.result_tabs.addTab(session_box, tr("Sessions"))
        self.sprite_panel = SpritePanel()
        self.sprite_panel.regenerate_requested.connect(self.regenerate_sheets)
        self.result_tabs.addTab(self.sprite_panel, tr("Sprites"))
        self.audio_panel = AudioPanel()
        self.result_tabs.addTab(self.audio_panel, tr("Audio"))
        self.animation_panel = AnimationPanel()
        self.animation_panel.new_animation_requested.connect(self.new_animation)
        self.result_tabs.addTab(self.animation_panel, tr("Animations"))
        self.map_panel = MapPanel()
        self.result_tabs.addTab(self.map_panel, tr("Maps"))
        self._results_loaded_for: dict[int, tuple] = {}
        self.result_tabs.currentChanged.connect(lambda *_: self._refresh_results())
        self._view_widgets = {"sessions": session_box, "audio": self.audio_panel, "sprites": self.sprite_panel,
                              "animations": self.animation_panel, "maps": self.map_panel}
        self.result_tabs.currentChanged.connect(lambda *_: self._result_view_changed())

        # bottom panel: the log, as the Output panel of VS Code (opens by itself when a task fails)
        self.bottom_panel = QWidget()
        self.bottom_panel.setObjectName("bottomPanel")
        bottom_layout = QVBoxLayout(self.bottom_panel)
        bottom_layout.setContentsMargins(0, 4, 0, 0)
        bottom_header = QHBoxLayout()
        bottom_title = QLabel(tr("Log").upper())
        bottom_title.setObjectName("panelTitle")
        bottom_header.addWidget(bottom_title)
        bottom_header.addStretch(1)
        self.clear_log_button = QToolButton()
        self.clear_log_button.setObjectName("sidePanelButton")
        self.clear_log_button.setToolTip(tr("Clear the log"))
        self.clear_log_button.setAccessibleName(tr("Clear the log"))
        self.clear_log_button.clicked.connect(lambda: self.log.clear())
        self.close_log_button = QToolButton()
        self.close_log_button.setObjectName("sidePanelButton")
        self.close_log_button.setToolTip(tr("Close the panel (Ctrl+J)"))
        self.close_log_button.setAccessibleName(tr("Close the panel (Ctrl+J)"))
        self.close_log_button.clicked.connect(lambda: self.set_bottom_panel_visible(False))
        bottom_header.addWidget(self.clear_log_button)
        bottom_header.addWidget(self.close_log_button)
        bottom_layout.addLayout(bottom_header)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText(tr("Tasks and their progress will appear here."))
        bottom_layout.addWidget(self.log, 1)
        self.vertical_splitter = QSplitter(Qt.Orientation.Vertical)
        self.vertical_splitter.setChildrenCollapsible(False)
        self.vertical_splitter.addWidget(self.result_tabs)
        self.vertical_splitter.addWidget(self.bottom_panel)
        self.vertical_splitter.setStretchFactor(0, 1)
        self.vertical_splitter.splitterMoved.connect(lambda *_: self._bottom_panel_moved())
        right_layout.addWidget(self.vertical_splitter, 1)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(1, 3)
        self.splitter.splitterMoved.connect(lambda *_: self._side_panel_moved())
        outer_layout.addWidget(self.splitter, 1)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self.toggle_side_panel)
        QShortcut(QKeySequence("Ctrl+J"), self, activated=self.toggle_bottom_panel)
        height = self.settings.value("bottom_panel_height", BOTTOM_PANEL_HEIGHT, type=int)
        self.vertical_splitter.setSizes([1000, max(80, height)])
        self.set_bottom_panel_visible(self.settings.value("bottom_panel_visible", False, type=bool))
        width = self.settings.value("side_panel_width", SIDE_PANEL_WIDTH, type=int)
        self.splitter.setSizes([max(160, width), 1000])
        self.set_side_panel_visible(self.settings.value("side_panel_visible", True, type=bool))
        view = str(self.settings.value("result_view", "sessions") or "sessions")
        self.result_tabs.setCurrentWidget(self._view_widgets.get(view, session_box))
        self._result_view_changed()

        # status bar: progress, cancel
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setVisible(False)
        self.progress.setMinimumWidth(320)
        self.cancel_button = QPushButton(tr("Cancel"))
        self.cancel_button.setVisible(False)
        self.cancel_button.clicked.connect(self.cancel_job)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.cancel_button)
        # shown only when the update check finds a newer version (start_update_check)
        self.update_label = QLabel()
        self.update_label.setObjectName("updateLabel")
        self.update_label.setOpenExternalLinks(True)
        self.update_label.hide()
        self.statusBar().addPermanentWidget(self.update_label)
        # the log panel from the status bar too: easier to find than the activity bar icon or Ctrl+J
        self.log_status_button = QToolButton()
        self.log_status_button.setObjectName("logStatusButton")
        self.log_status_button.setText(tr("Log"))
        self.log_status_button.setCheckable(True)
        self.log_status_button.setAutoRaise(True)
        self.log_status_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_status_button.setToolTip(tr("Show or hide the log (Ctrl+J)"))
        self.log_status_button.clicked.connect(self.toggle_bottom_panel)
        self.statusBar().addPermanentWidget(self.log_status_button)
        self.log_status_button.setChecked(not self.bottom_panel.isHidden())
        self.version_label = QLabel(f"{APP_NAME} {__version__}")
        self.statusBar().addPermanentWidget(self.version_label)
        set_status_state(self.statusBar(), "")
        # elapsed time / estimated end refreshed every second, also between progress reports
        self._job_clock = QTimer(self)
        self._job_clock.setInterval(1000)
        self._job_clock.timeout.connect(self._update_job_status)
        self._job_started = time.monotonic()
        self._job_label = ""
        self._job_phase = None
        self._phase_started = self._job_started
        self._phase_start_done = self._phase_done = 0
        self.progress.setMinimumWidth(240)
        self.progress.setTextVisible(False)   # the status bar message carries the text

        self.setCentralWidget(central)
        self._paint_icons(str(self.settings.value("theme", "") or ""))
        self.statusBar().showMessage(tr("Ready"))
        self._set_actions_enabled(False)

    def _path_row(self, form: QFormLayout, label: str, browse: Callable[[], None]) -> QLineEdit:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        edit = QLineEdit()
        button = QPushButton(tr("Browse…"))
        button.clicked.connect(browse)
        layout.addWidget(edit, 1)
        layout.addWidget(button)
        form.addRow(label, row)
        return edit

    def _load_settings(self) -> None:
        default_mame = paths.INSTALL_DIR.parent / "MAME"
        self.mame_path.textChanged.connect(lambda text: os.environ.update(SG_MAME=text.strip()))  # pysg/orientation.py
        self.mame_path.setText(native_path(self.settings.value("mame_path", default_mame)))
        self.rom_path.setText(native_path(self.settings.value("rom_path", default_mame / "roms")))
        self.output_path.setText(native_path(self.settings.value("output_path", ROOT / "output")))
        self.m1_path.setText(native_path(self.settings.value("m1_path", paths.INSTALL_DIR.parent / "BridgeM1")))

    def _save_settings(self) -> None:
        self.settings.setValue("mame_path", self.mame_path.text().strip())
        self.settings.setValue("rom_path", self.rom_path.text().strip())
        self.settings.setValue("output_path", self.output_path.text().strip())
        self.settings.setValue("m1_path", self.m1_path.text().strip())

    def _browse_directory(self, edit: QLineEdit, caption: str) -> None:
        selected = QFileDialog.getExistingDirectory(self, caption, edit.text())
        if selected:
            edit.setText(native_path(selected))     # the dialog answers with "/": Windows shows "\\"

    def _browse_mame(self) -> None:
        self._browse_directory(self.mame_path, tr("Select the MAME folder"))

    def _browse_roms(self) -> None:
        self._browse_directory(self.rom_path, tr("Select the ROM folder"))

    def _browse_output(self) -> None:
        self._browse_directory(self.output_path, tr("Select the output folder"))

    def _browse_m1(self) -> None:
        self._browse_directory(self.m1_path, tr("Select the BridgeM1 folder"))

    def settings_problems(self) -> list[str]:
        problems = []
        mame = Path(self.mame_path.text().strip())
        if not self.mame_path.text().strip() or not (mame / "mame.exe").is_file():
            problems.append(tr("mame.exe not found in the MAME folder ({folder})").format(folder=mame))
        rom_dir = Path(self.rom_path.text().strip())
        if not self.rom_path.text().strip() or not rom_dir.is_dir():
            problems.append(tr("the ROM folder does not exist ({folder})").format(folder=rom_dir))
        if not self.output_path.text().strip():
            problems.append(tr("output folder not set"))
        return problems

    def _update_settings_banner(self) -> None:
        problems = self.settings_problems()
        self.settings_banner.setText(
            tr("Set the folders in Settings: {problems}.").format(problems="; ".join(problems)) if problems else ""
        )
        self.settings_banner.setVisible(bool(problems))

    def _language_changed(self, *_args) -> None:
        self.settings.setValue("language", self.language.currentData() or "")
        QMessageBox.information(
            self, tr("Language"),
            tr("The new language will be used the next time the application starts."),
        )

    def _theme_changed(self, *_args) -> None:
        """The theme is applied at once (unlike the language, it needs no restart)."""
        name = apply_theme(QApplication.instance(), self.theme.currentData())
        self.settings.setValue("theme", name)
        self._paint_icons(name)

    def _notifications_changed(self, checked: bool) -> None:
        self.settings.setValue(desktop_notices.ENABLED_KEY, bool(checked))
        if not checked:
            self.notices.hide()

    def _paint_icons(self, theme: str) -> None:
        """The SVG icons take the colours of the theme (they are repainted when it changes)."""
        colors = THEMES[theme_name(theme)]
        self.activity_bar.set_colors(colors)
        for button, icon in ((self.scan_button, "refresh"), (self.clear_log_button, "clear"),
                             (self.close_log_button, "close")):
            button.setIcon(QIcon(svg_icon(icon, colors.muted, 16)))
        self.log_status_button.setIcon(QIcon(svg_icon("activity_log", colors.status_text, 14)))

    def _activity_triggered(self, key: str) -> None:
        if key == "games":
            self.set_side_panel_visible(self.activity_bar.buttons["games"].isChecked())
        elif key == "log":
            self.set_bottom_panel_visible(self.activity_bar.buttons["log"].isChecked())
        elif key == "settings":
            self.open_settings()
        else:
            self.result_tabs.setCurrentWidget(self._view_widgets[key])

    def set_side_panel_visible(self, visible: bool) -> None:
        """Shows or hides the game list (activity bar "Games", Ctrl+B); remembered between runs."""
        self.side_panel.setVisible(visible)
        self.activity_bar.set_checked("games", visible)
        self.settings.setValue("side_panel_visible", visible)

    def toggle_side_panel(self) -> None:
        self.set_side_panel_visible(self.side_panel.isHidden())

    def set_bottom_panel_visible(self, visible: bool) -> None:
        """Shows or hides the log panel (activity bar "Log", Ctrl+J); remembered between runs."""
        self.bottom_panel.setVisible(visible)
        self.activity_bar.set_checked("log", visible)
        if hasattr(self, "log_status_button"):
            self.log_status_button.setChecked(visible)
        self.settings.setValue("bottom_panel_visible", visible)

    def toggle_bottom_panel(self) -> None:
        self.set_bottom_panel_visible(self.bottom_panel.isHidden())

    def _bottom_panel_moved(self) -> None:
        height = self.vertical_splitter.sizes()[1]
        if height > 0:
            self.settings.setValue("bottom_panel_height", height)

    def _side_panel_moved(self) -> None:
        width = self.splitter.sizes()[0]
        if width > 0:
            self.settings.setValue("side_panel_width", width)

    def _result_view_changed(self) -> None:
        """Keeps the activity bar in step with the result tab shown, and remembers it."""
        current = self.result_tabs.currentWidget()
        for key, widget in self._view_widgets.items():
            if widget is current:
                self.activity_bar.set_checked(key, True)
                self.settings.setValue("result_view", key)

    def _update_game_header(self) -> None:
        """Title and chips of the game card: machine family, support status, family profile, automatic tour."""
        while self.game_chips.count():
            widget = self.game_chips.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        game = self.selected_game
        if not game:
            self.game_title.setText("")
            self.game_setname.setText("")
            return
        record = self.profiles.get(game) or self.profile_drafts.get(game) or {}
        cartridge = self.cartridges.get(game)
        title = str(record.get("title") or (cartridge.title if cartridge else game))
        self.game_title.setText(title)
        self.game_setname.setText(game if title != game else "")
        status = self._game_status(game)
        chips = []
        profile = self._effective_profile(game)
        if profile and profile.get("graphics") in GRAPHICS_LABELS:
            chips.append((GRAPHICS_LABELS[profile["graphics"]], "family"))
        chips.append({"supported": (tr("Supported"), "ok"), "draft": (tr("Draft"), "draft"),
                      "cartridge": (tr("Cartridge"), "ok"),
                      "unsupported": (tr("Not supported yet"), "none")}[status])
        if profile and profile.get("experimental"):
            chips.append((tr("Family profile"), "draft"))
        draft = self.profile_drafts.get(game)
        if game not in self.profiles and isinstance(draft, dict):
            chips.append((tr("ROMs verified"), "ok") if draft.get("rom_status") == "verified"
                         else (tr("ROMs incomplete"), "error"))
        if tour_available(profile):
            chips.append((tr("Automatic tour"), "none"))
        if profile_has_audio(profile):
            _, tracks, _ = self._audio_report_status(game)
            chips.append((ntr("Audio: {n} track", "Audio: {n} tracks", tracks).format(n=tracks), "ok")
                         if tracks else (tr("Audio"), "none"))
        for text, kind in chips:
            label = QLabel(text)
            label.setProperty("chip", kind)
            self.game_chips.addWidget(label)
        self.game_chips.addStretch(1)

    def start_preview(self, session: Path) -> None:
        """Watch session/preview.json (written by the capture plugin) until the job ends."""
        self.preview_session = Path(session)
        self._preview_stamp = None
        self.preview_image.clear()
        self.preview_caption.setText(tr("Waiting for the first picture…"))
        self._preview_timer.start()

    def stop_preview(self) -> None:
        self._preview_timer.stop()
        self.preview_session = None
        self.capture_preview.hide()

    def _update_preview(self) -> None:
        preview = read_capture_preview(self.preview_session) if self.preview_session else None
        if preview is None:
            return
        stamp = (preview["frame"], preview["shot"])
        if stamp == self._preview_stamp:
            return
        self._preview_stamp = stamp
        pixmap = QPixmap.fromImage(preview["image"]).scaled(
            PREVIEW_WIDTH, PREVIEW_HEIGHT, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation)          # pixel art: no smoothing
        self.preview_image.setPixmap(pixmap)
        parts = [tr("Frame {frame}").format(frame=f"{preview['frame']:,}".replace(",", "."))]
        if preview.get("user_mode") is not None and preview["user_mode"] != 2:
            parts.append(tr("attract mode"))     # Neo Geo BIOS: 2 = game running; the level byte means nothing yet
        elif preview.get("level") is not None:
            # the profiles' level byte holds level - 1 (pysg/game_data.py, games/README.md)
            parts.append(tr("Level {level}").format(level=int(preview["level"]) + 1))
        self.preview_caption.setText(" · ".join(parts))
        self.capture_preview.show()

    def start_update_check(self) -> None:
        """At most once a day, when the user allows it (first-start notice, Settings): never from the tests."""
        from .updates import UpdateChecker

        self.update_checker = UpdateChecker(self.settings, self)
        self.update_checker.found.connect(self.show_update)
        self.update_checker.start_if_due()

    def show_update(self, version: str, url: str) -> None:
        text = tr("Arcadeology {version} is available").format(version=version)
        # white and bold like the rest of the status bar (status_text is white in both themes)
        self.update_label.setText(f'<a href="{url}" style="color: #ffffff; font-weight: 600;">{text} ↗</a>')
        self.update_label.setToolTip(tr("Open the release page: download the new version and unpack it over this "
                                        "one (your data folder is kept)."))
        self.update_label.show()
        self.log.append(text + ": " + url)

    def show_notice(self) -> None:
        notice.NoticeDialog(self.settings, self.settings_dialog, read_only=True).exec()

    def open_settings(self) -> None:
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def _settings_closed(self) -> None:
        self._save_settings()
        self._update_settings_banner()
        self.scan_roms()

    def _game_status(self, setname: str) -> str:
        if setname in self.profiles:
            return "supported"
        if setname in self.cartridges:
            return "cartridge"
        if setname in self.profile_drafts:
            return "draft"
        return "unsupported"

    @staticmethod
    def _status_icon(status: str) -> QIcon:
        pixmap = QPixmap(12, 12)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(GAME_STATUS_COLORS[status]))
        painter.drawEllipse(1, 1, 10, 10)
        painter.end()
        return QIcon(pixmap)

    def _fill_game_systems(self, counts: dict[str, int]) -> None:
        """The System filter: every graphics family the app knows, then the other games, with how many there are
        (after a scan); the choice is kept in the settings."""
        wanted = self.game_system.currentData() if self.game_system.count() else str(
            self.settings.value("game_system", "") or "")
        entries = [("", tr("All systems"), sum(counts.values()))]
        entries += [(key, label, counts.get(key, 0)) for key, label in GRAPHICS_LABELS.items()]
        entries.append((OTHER_SYSTEM, tr("Other systems"), counts.get(OTHER_SYSTEM, 0)))
        blocked = self.game_system.blockSignals(True)
        try:
            self.game_system.clear()
            for key, label, count in entries:
                self.game_system.addItem(f"{label} ({count})" if counts else label, key)
            index = self.game_system.findData(wanted)
            self.game_system.setCurrentIndex(max(index, 0))
        finally:
            self.game_system.blockSignals(blocked)

    def _game_system_changed(self) -> None:
        self.settings.setValue("game_system", self.game_system.currentData() or "")
        self._apply_game_filter()

    def _game_system(self, setname: str) -> str:
        """The system of a listed game: the graphics family of its profile, draft or cartridge; OTHER_SYSTEM for the
        boards without a family and the sets not analysed yet."""
        profile = self._effective_profile(setname)
        graphics = profile.get("graphics") if isinstance(profile, dict) else None
        return graphics if graphics in GRAPHICS_LABELS else OTHER_SYSTEM

    def _apply_game_filter(self) -> None:
        text = self.game_search.text().strip().lower()
        only_supported = self.only_supported.isChecked()
        system = self.game_system.currentData() or ""
        current = self.games.currentItem()
        first_visible = None
        for index in range(self.games.count()):
            item = self.games.item(index)
            hidden = bool(text and text not in item.text().lower()) or (
                only_supported and item.data(GAME_STATUS_ROLE) == "unsupported"
            ) or bool(system and item.data(GAME_SYSTEM_ROLE) != system)
            item.setHidden(hidden)
            if not hidden and first_visible is None:
                first_visible = item
        if (current is None or current.isHidden()) and first_visible is not None:
            self.games.setCurrentItem(first_visible)

    def scan_roms(self) -> None:
        self._update_settings_banner()
        rom_dir = Path(self.rom_path.text().strip())
        if not rom_dir.is_dir():
            self.statusBar().showMessage(tr("Invalid ROM folder: open Settings"))
            return
        self._save_settings()
        mame_dir = self.mame_path.text().strip()
        self.cartridges = find_cartridges(rom_dir, self.hardware_profiles,
                                          [Path(mame_dir) / "hash"] if mame_dir else [])
        holders = cartridge_folders(self.cartridges)
        files = cartridge_files(self.cartridges)
        # holders inside the ROM folder are cartridge folders (not sets); the ROM folder itself is not one
        holders.discard(rom_dir)
        setnames = {path.stem for path in rom_dir.glob("*.zip") if path.is_file() and path not in files}
        setnames.update(path.name for path in rom_dir.iterdir() if path.is_dir() and path not in holders)
        # a machine set wins over a cartridge with the same name; the cartridge zips themselves are not sets
        for name in list(self.cartridges):
            if name in setnames and self.cartridges[name].folder != rom_dir:
                del self.cartridges[name]
        setnames.update(self.cartridges)
        previous = self.selected_game
        self.games.blockSignals(True)
        self.games.clear()
        labels = {"supported": tr("supported"), "draft": tr("draft profile"),
                  "cartridge": tr("cartridge, family profile"), "unsupported": tr("not supported yet")}
        counts: dict[str, int] = {}
        for setname in sorted(setnames):
            status = self._game_status(setname)
            system = self._game_system(setname)
            counts[system] = counts.get(system, 0) + 1
            record = self.profiles.get(setname) or self.profile_drafts.get(setname)
            title = record["title"] if record else (self.cartridges[setname].title if setname in self.cartridges
                                                    else None)
            label = f"{title}  ({setname})" if title else setname
            item = QListWidgetItem(self._status_icon(status), label)
            item.setData(Qt.ItemDataRole.UserRole, setname)
            item.setData(GAME_STATUS_ROLE, status)
            item.setData(GAME_SYSTEM_ROLE, system)
            item.setToolTip(f"{setname}: {labels[status]}")
            self.games.addItem(item)
        self._fill_game_systems(counts)
        self._apply_game_filter()
        target = None
        for index in range(self.games.count()):
            item = self.games.item(index)
            if not item.isHidden() and (target is None or item.data(Qt.ItemDataRole.UserRole) == previous):
                target = item
        if target is not None:
            self.games.setCurrentItem(target)
        self.games.blockSignals(False)
        self._game_changed(target, None)
        self.statusBar().showMessage(ntr("{n} ROM set found", "{n} ROM sets found", len(setnames)).format(
            n=len(setnames)))
        self._log(ntr("Scan completed: {n} ROM set in {folder}", "Scan completed: {n} ROM sets in {folder}",
                      len(setnames)).format(n=len(setnames), folder=rom_dir))

    def _game_changed(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self.selected_game = current.data(Qt.ItemDataRole.UserRole) if current else None
        self._populate_sessions()
        profile = self.profiles.get(self.selected_game or "")
        draft = self.profile_drafts.get(self.selected_game or "")
        settings = profile or draft or {}
        self.frame_count.setValue(settings.get("capture_frames", 12000))
        self._update_game_controls()
        self._refresh_results()

    def _refresh_results(self, force: bool = False) -> None:
        """Load the Audio / Sprite tab of the selected game when it is shown (lazily: big sheets take time)."""
        if not hasattr(self, "result_tabs"):
            return
        panel = self.result_tabs.currentWidget()
        if panel not in (self.audio_panel, self.sprite_panel, self.animation_panel, self.map_panel):
            return
        value = self.output_path.text().strip()
        root = Path(value) if value else ROOT / "output"
        game = self.selected_game
        key = (game, str(root))
        if not force and self._results_loaded_for.get(id(panel)) == key:
            return
        self._results_loaded_for[id(panel)] = key
        if panel is self.audio_panel:
            self.audio_panel.load(
                root / game / "audio" if game else None,
                game_data.find_game_file(game, game_data.TRACKS_FILE) if game else None,
            )
        elif panel is self.animation_panel:
            self.animation_panel.load(root / game / "animations" if game else None,
                                      select=getattr(self, "_animation_to_select", None))
            self._animation_to_select = None
        elif panel is self.map_panel:
            self.map_panel.load(root / game / "maps" if game else None, maps_available(self._effective_profile(game)))
        else:
            self.sprite_panel.load(root / game / "sprites" if game else None, game, ROOT / "sessions")

    def _sessions_changed(self, _item: QTreeWidgetItem, column: int = 0) -> None:
        if column == 0:
            self._set_actions_enabled(True)

    def _session_items(self) -> list[QTreeWidgetItem]:
        return [self.sessions.topLevelItem(index) for index in range(self.sessions.topLevelItemCount())]

    def _populate_sessions(self, select_name: str | None = None) -> None:
        self.sessions.blockSignals(True)
        self.sessions.setSortingEnabled(False)
        try:
            self._fill_sessions(select_name)
        finally:
            self.sessions.setSortingEnabled(True)
            self.sessions.blockSignals(False)
        for column in range(len(SESSION_COLUMNS) - 1):
            self.sessions.resizeColumnToContents(column)

    def _published_sessions(self) -> list[str]:
        """Sessions the sheets of the selected game were generated from."""
        profile = self._effective_profile(self.selected_game)
        if not profile or not profile.get("graphics"):
            return []
        try:
            output = self._output_directory() / self.selected_game / "sprites"
        except (OSError, ValueError):
            return []
        return published_sheet_sessions(profile["graphics"], output)

    def _fill_sessions(self, select_name: str | None) -> None:
        self.sessions.clear()
        self.sessions.setColumnHidden(ANIMATIONS_COLUMN,
                                      not stretch_available(self._effective_profile(self.selected_game)))
        if not self.selected_game:
            return
        found = []
        sessions_dir = ROOT / "sessions"
        if sessions_dir.is_dir():
            for path in sessions_dir.iterdir():
                manifest_path = path / "manifest.json"
                if not manifest_path.is_file():
                    continue
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(manifest, dict) and manifest.get("setname") == self.selected_game:
                    found.append((manifest_path.stat().st_mtime, path, manifest))
        found.sort(reverse=True)
        names = [path.name for _, path, _ in found]
        if select_name in names and not is_stretch(select_name):
            ticked = {select_name}
        else:
            ticked = set(default_sheet_sessions(names, self._published_sessions()))
        for modified, path, manifest in found:
            item = SessionItem()
            item.setData(0, Qt.ItemDataRole.UserRole, str(path))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                0,
                Qt.CheckState.Checked if path.name in ticked else Qt.CheckState.Unchecked,
            )
            item.setText(0, path.name)
            item.setText(1, datetime.fromtimestamp(modified).strftime("%Y-%m-%d %H:%M"))
            item.setData(1, SORT_ROLE, modified)
            item.setText(2, session_kind(path.name))
            frames = manifest.get("frames")
            if isinstance(frames, int):
                item.setText(3, f"{frames:,}")
                item.setData(3, SORT_ROLE, frames)
            try:
                size = directory_size(path)
            except OSError:
                size = 0
            item.setText(4, format_size(size))
            item.setData(4, SORT_ROLE, size)
            # tours log the levels they reach; recorded games have only the per-frame level read
            levels = tour_levels(path) or read_levels(path, profile_max_level(self._effective_profile(self.selected_game)))
            item.setText(5, ", ".join(str(level) for level in sorted(levels)))
            item.setData(5, SORT_ROLE, len(levels))
            for column in (3, 4, 5):
                item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._update_session_item(item, path)
            self.sessions.add_session(item)
        self.sessions.sortByColumn(1, Qt.SortOrder.DescendingOrder)

    def _update_game_controls(self) -> None:
        self._update_game_header()
        note, details = self._game_card_texts(self.selected_game)
        self.game_summary.setText(note)
        self.game_summary.setVisible(bool(note))
        self.game_details.setText(details)
        self.details_button.setVisible(bool(details))
        self._details_toggled(self.details_button.isChecked())
        self._set_actions_enabled(True)

    def _details_toggled(self, shown: bool) -> None:
        """Technical details of the game card, folded away by default; the choice is remembered."""
        self.details_button.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)
        self.game_details.setVisible(shown and bool(self.game_details.text()))
        self.settings.setValue("game_details_visible", shown)

    def _game_card_texts(self, game: str | None) -> tuple[str, str]:
        """The note of the game card (what to do next; empty when nothing is missing) and its technical details
        (rich text)."""
        if not game:
            return tr("Select a game."), ""
        profile = self.profiles.get(game)
        draft = self.profile_drafts.get(game)
        lines: list[str] = []
        if profile is not None:
            audio_status, _, _ = self._audio_report_status(game)
            audio = tr("available") + f" ({audio_status})" if profile.get("audio") else tr("not available")
            lines.append(tr("Graphics extraction: {graphics} · Audio: {audio}").format(
                graphics=profile["graphics"], audio=audio))
            return "", "<br>".join(html_escape(line) for line in lines)
        cartridge = self.cartridges.get(game)
        if cartridge is not None:
            lines.append(tr("Cartridge of the software list \"{software_list}\", run as {system} -{media}.").format(
                software_list=cartridge.software_list, system=cartridge.system, media=cartridge.media))
            lines.append(tr("Folder: {folder}").format(folder=cartridge.folder))
            link = '<a href="{url}">{text}</a>'.format(
                url=html_escape(QUrl.fromLocalFile(str(cartridge.folder)).toString()),
                text=html_escape(tr("Open the cartridge folder")))
            note = tr("Uses the family parameters: sheets per level, cheats and the automatic tour need a profile of "
                      "the game. Audio extraction is not available for cartridges yet.")
            return note, "<br>".join(html_escape(line) for line in lines) + "<br>" + link
        if not isinstance(draft, dict):
            return tr("No extraction profile available at the moment: create a draft profile to check its ROMs "
                      "with MAME."), ""
        verified = draft.get("rom_status") == "verified"
        note = ""
        link = ""
        analysis = draft.get("hardware_analysis")
        family = self._effective_profile(game)
        if not verified:
            note = tr("The ROMs are incomplete or not verified: replace the zip, then edit the draft to check them "
                      "again.")
        elif not (isinstance(analysis, dict) and analysis.get("status") == "completed"):
            note = tr("Analyse the hardware to recognise the machine family.")
        if isinstance(analysis, dict) and analysis.get("status") == "completed":
            machine = analysis.get("machine")
            if isinstance(machine, dict) and machine.get("sourcefile"):
                lines.append(tr("MAME driver: {source}.").format(source=machine["sourcefile"]))
            candidates = analysis.get("candidates")
            names = [str(candidate.get("name")) for candidate in candidates
                     if isinstance(candidate, dict) and candidate.get("name")] if isinstance(candidates, list) else []
            if names:
                lines.append(tr("Standard profiles to try: {names}.").format(names=", ".join(names)))
            if family and family.get("experimental"):
                if not names:
                    name = next((h.get("name") for h in self.hardware_profiles
                                 if h.get("id") == family.get("hardware_profile")), family.get("hardware_profile"))
                    lines.append(tr("Family recognised from the driver: {name}.").format(name=name))
                note = note or tr("Uses the family parameters: sheets per level, cheats and the automatic tour need a "
                                  "profile of the game.")
                lines.append(tr("The scene validation in the summary of the sessions tells whether the family "
                                "parameters also hold for this game."))
            elif not names:
                note = note or tr("No matching standard hardware profile: the hardware of this game is not "
                                  "supported yet.")
            inventory = analysis.get("inventory")
            if isinstance(inventory, dict):
                lines.append(tr("Inventory: {regions} regions, {shares} shares, {devices} devices.").format(
                    regions=inventory.get("regions", 0), shares=inventory.get("shares", 0),
                    devices=inventory.get("devices", 0)))
            report_path = analysis.get("report_path")
            if report_path:
                link = '<a href="{url}">{text}</a>'.format(
                    url=html_escape(QUrl.fromLocalFile(str(report_path)).toString()),
                    text=html_escape(tr("Open the hardware report")))
        details = "<br>".join(html_escape(line) for line in lines)
        return note, details + ("<br>" + link if link else "")

    def _is_cps2_candidate(self, game: str | None) -> bool:
        if not game:
            return False
        analysis = self.profile_drafts.get(game, {}).get("hardware_analysis")
        if not isinstance(analysis, dict) or analysis.get("status") != "completed":
            return False
        candidates = analysis.get("candidates")
        return isinstance(candidates, list) and any(
            isinstance(candidate, dict) and candidate.get("id") == "capcom_cps2"
            for candidate in candidates
        )

    def _effective_profile(self, game: str | None) -> dict | None:
        """The game's supported profile or, for a draft with verified ROMs whose hardware analysis matched a
        family profile carrying an `app_profile` (CPS-2), that family profile marked as experimental."""
        if not game:
            return None
        profile = self.profiles.get(game)
        if profile is not None:
            return profile
        if game in self.cartridges:
            return cartridge_profile(self.cartridges[game], self.hardware_profiles)
        return experimental_family_profile(game, self.profile_drafts.get(game), self.hardware_profiles)

    def _launch_args(self, game: str) -> list[str]:
        """capture.ps1 arguments that tell MAME what to run: a cartridge (system + slot + its software list) or a
        machine set from the ROM folder."""
        rom_path = self.rom_path.text().strip()
        cartridge = self.cartridges.get(game)
        if cartridge is not None:
            return cartridge.capture_args(rom_path or None)
        return ["-RomPath", rom_path] if rom_path else []

    def _graphics_output_path(self, game: str) -> Path:
        value = self.output_path.text().strip()
        root = Path(value) if value else ROOT / "output"
        return root / game / "sprites"

    def _update_session_item(self, item: QTreeWidgetItem, path: Path) -> None:
        graphics_column = len(SESSION_COLUMNS) - 1
        blocked = self.sessions.blockSignals(True)
        try:
            label, tooltip = self._session_graphics_status(path)
            item.setText(graphics_column, label)
            for column in range(len(SESSION_COLUMNS)):
                item.setToolTip(column, tooltip)
            text, reason = self._session_animation_status(path)
            item.setText(ANIMATIONS_COLUMN, text)
            if reason:
                item.setToolTip(ANIMATIONS_COLUMN, reason)
            busy = self.active_animation_source is not None and path == self.active_animation_source
            font = item.font(ANIMATIONS_COLUMN)
            font.setBold(busy)
            item.setFont(ANIMATIONS_COLUMN, font)
            if busy:
                item.setForeground(ANIMATIONS_COLUMN, QColor(BUSY_COLOR))
            else:
                item.setData(ANIMATIONS_COLUMN, Qt.ItemDataRole.ForegroundRole, None)
        finally:
            self.sessions.blockSignals(blocked)

    def _session_animation_status(self, path: Path) -> tuple[str, str]:
        """(Animations column text, its tooltip): whether animations can be extracted from the session."""
        if not stretch_available(self._effective_profile(self.selected_game)):
            return "", ""
        if self.active_animation_source is not None and path == self.active_animation_source:
            first, last = self.active_animation_stretch or (0, 0)
            text = tr("In progress")
            if self.active_animation_progress:
                text += f" · {self.active_animation_progress}"
            return text, tr("Animations are being extracted from frames {first}-{last} of this session.").format(
                first=first, last=last)
        if "_stretch_" in path.name:
            from .animation_studio import load_proposals, session_folder_for

            output = self.output_path.text().strip()
            folder = session_folder_for(Path(output), self.selected_game or "", path.name) if output else None
            if folder is None or load_proposals(folder) is None:
                return tr("Not analysed"), tr("A stretch whose animations are not in the output folder (never "
                                              "analysed there, or deleted). \"{button}\" takes a new stretch of the "
                                              "same game.").format(button=tr("Extract animations…"))
            return tr("Extracted"), tr("Its animations are in the Animations tab; \"{button}\" takes another "
                                       "stretch of the same game.").format(button=tr("Extract animations…"))
        plan, reason = self._stretch_plan(path)
        if plan is None:
            return tr("No"), reason
        return tr("Yes"), tr("Animations can be extracted: select the session and press \"{button}\".").format(
            button=tr("Extract animations…"))

    def _session_graphics_status(self, path: Path) -> tuple[str, str]:
        """(Grafica column text, row tooltip) of a session."""
        profile = self._effective_profile(self.selected_game)
        session_line = tr("Session: {name}").format(name=path.name)
        if not profile:
            return "", session_line
        if path in self.active_graphics_sessions:
            return tr("Processing"), session_line + "\n" + tr("Graphics processing in progress.")
        result = load_graphics_status(
            path,
            profile["graphics"],
            self._graphics_output_path(self.selected_game or ""),
        )
        status = result.get("status", "unreadable")
        summary = result.get("summary", "")
        if status == "never":
            state = tr("not processed")
        elif status == "completed":
            state = tr("completed · {summary}").format(summary=summary)
        elif status == "partial":
            state = tr("partial · {summary}").format(summary=summary)
        elif status == "in_progress":
            state = tr("in progress or not finished")
        elif status == "failed":
            state = tr("last attempt failed")
            previous = result.get("last_success")
            if isinstance(previous, dict):
                summary = previous.get("summary", "")
        else:
            state = tr("unreadable status")
        label = tr("Graphics: {state}").format(state=state)

        detail_result = result
        previous = result.get("last_success")
        if status == "failed" and isinstance(previous, dict):
            detail_result = previous

        details = [session_line, label]
        completed_at = result.get("completed_at") or result.get("started_at")
        if completed_at:
            details.append(tr("Last attempt: {date}").format(date=completed_at))
        if status == "failed" and isinstance(previous, dict) and previous.get("completed_at"):
            details.append(tr("Last valid result from: {date}").format(date=previous['completed_at']))
        session_names = detail_result.get("session_names")
        if isinstance(session_names, list) and session_names:
            details.append(tr("Sessions in the batch: {names}").format(names=', '.join(session_names)))
        summary = detail_result.get("summary", summary)
        if summary:
            details.append(
                tr("Last valid result: {summary}").format(summary=summary) if status == "failed"
                else tr("Result: {summary}").format(summary=summary)
            )
        reports = detail_result.get("reports")
        if isinstance(reports, list) and reports:
            details.append(tr("Report: {path}").format(path=', '.join(reports)))
        output = detail_result.get("output")
        if output:
            details.append(tr("Output: {path}").format(path=output))
        error = result.get("error")
        if error:
            details.append(tr("Error: {error}").format(error=error))
        return state[:1].upper() + state[1:], "\n".join(details)

    def _refresh_session_items(self) -> None:
        for item in self._session_items():
            self._update_session_item(item, Path(item.data(0, Qt.ItemDataRole.UserRole)))

    def _selected_session_paths(self) -> list[Path]:
        return [Path(item.data(0, Qt.ItemDataRole.UserRole)) for item in self.sessions.selectedItems()]

    def delete_selected_sessions(self) -> None:
        paths = self._selected_session_paths()
        if not paths or self.worker is not None:
            return
        sessions_root = (ROOT / "sessions").resolve()
        sizes = []
        for path in paths:
            if path.resolve().parent != sessions_root:
                QMessageBox.warning(self, tr("Delete sessions"),
                                    tr("Path outside the sessions folder: {path}").format(path=path))
                return
            try:
                sizes.append(directory_size(path))
            except OSError:
                sizes.append(0)
        names = "\n".join(f"• {path.name} ({format_size(size)})" for path, size in zip(paths, sizes))
        answer = QMessageBox.question(
            self,
            tr("Delete sessions"),
            ntr("Permanently delete {n} capture session ({size})?", "Permanently delete {n} capture sessions ({size})?",
                len(paths)).format(n=len(paths), size=format_size(sum(sizes)))
            + f"\n\n{names}\n\n" + tr("The sheets and audio already generated in the output are not touched."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        import shutil

        for path in paths:
            try:
                shutil.rmtree(path)
                self._log(tr("Session deleted: {path}").format(path=path))
            except OSError as exc:
                self._log(tr("ERROR: cannot delete {path}: {error}").format(path=path, error=exc))
                QMessageBox.critical(self, tr("Delete sessions"), f"{path.name}: {exc}")
        self._populate_sessions()
        self._set_actions_enabled(True)

    def open_selected_session(self) -> None:
        paths = self._selected_session_paths()
        if paths:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths[0])))

    def _audio_report_status(self, game: str) -> tuple[str, int | None, Path]:
        value = self.output_path.text().strip()
        root = Path(value) if value else ROOT / "output"
        report_path = root / game / "audio" / "audio_report.json"
        if not report_path.is_file():
            return tr("not extracted"), None, report_path
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return tr("unreadable report: {error}").format(error=exc), None, report_path
        tracks = report.get("tracks") if isinstance(report, dict) else None
        if not isinstance(tracks, dict):
            return tr("invalid report"), None, report_path
        return ntr("extracted: {n} track", "extracted: {n} tracks", len(tracks)).format(n=len(tracks)), \
            len(tracks), report_path

    def _set_actions_enabled(self, enabled: bool) -> None:
        busy = self.worker is not None
        is_unsupported_game = bool(
            self.selected_game and self.selected_game not in self.profiles
            and self.selected_game not in self.cartridges
        )
        profile = self._effective_profile(self.selected_game)
        self.sprite_panel.apply_button.setEnabled(not busy)
        self.create_profile_button.setText(
            tr("Edit draft profile")
            if self.selected_game in self.profile_drafts
            else tr("Create draft profile")
        )
        self.create_profile_button.setToolTip(
            tr("Change the name and check the ROMs again with MAME (e.g. after replacing the zip)")
            if self.selected_game in self.profile_drafts
            else tr("Save the game as a draft after checking its ROMs with MAME")
        )
        self.create_profile_button.setVisible(is_unsupported_game)
        self.create_profile_button.setEnabled(is_unsupported_game and not busy)
        is_draft = bool(is_unsupported_game and self.selected_game in self.profile_drafts)
        analysis = self.profile_drafts.get(self.selected_game or "", {}).get("hardware_analysis")
        self.analyze_hardware_button.setText(
            tr("Repeat hardware analysis")
            if isinstance(analysis, dict) and analysis.get("status") == "completed"
            else tr("Analyse hardware")
        )
        self.analyze_hardware_button.setVisible(is_draft)
        self.analyze_hardware_button.setEnabled(is_draft and not busy)
        record_available = profile is not None
        self.record_button.setVisible(record_available)
        self.record_button.setEnabled(enabled and record_available and not busy)
        self.capture_button.setEnabled(enabled and profile is not None and not busy)
        self.extract_button.setText(tr("Generate sprite sheets"))
        self.extract_button.setEnabled(
            enabled
            and not busy
            and bool(self._checked_sessions())
            and profile is not None
        )
        self.audio_button.setEnabled(enabled and not busy and profile_has_audio(profile))
        self.maps_button.setVisible(maps_available(profile))
        self.maps_button.setEnabled(enabled and not busy and bool(self._checked_sessions()))
        self.fonts_button.setVisible(fonts_available(profile))
        self.fonts_button.setEnabled(enabled and not busy and bool(self._checked_sessions()))
        has_tour = tour_available(profile)
        self.tour_button.setVisible(has_tour)
        self.tour_button.setEnabled(enabled and has_tour and not busy)
        has_selection = bool(self.sessions.selectedItems())
        self.delete_session_button.setEnabled(has_selection and not busy)
        self.open_session_button.setEnabled(has_selection)
        selected = self._selected_session_paths()
        single = selected[0] if len(selected) == 1 else None
        self.stretch_button.setVisible(stretch_available(profile))
        plan, reason = self._stretch_plan(single) if single is not None else (None, "")
        self.stretch_button.setEnabled(not busy and plan is not None)
        self.stretch_button.setToolTip(reason or tr(STRETCH_TOOLTIP))
        self.scan_button.setEnabled(not busy)
        self.settings_button.setEnabled(not busy)
        self.cancel_button.setVisible(busy and getattr(self, "_job_cancellable", True))

    def create_profile_draft(self) -> None:
        game = self.selected_game
        if not game or game in self.profiles or self.worker is not None:
            return
        try:
            mame = self._mame_directory()
            rom_path = self.rom_path.text().strip()
            if not rom_path:
                raise ValueError(tr("Select a ROM folder."))
            rom_dir = Path(rom_path)
            if not rom_dir.is_dir():
                raise ValueError(tr("The ROM folder does not exist: {folder}").format(folder=rom_dir))
            metadata = subprocess.run(
                [str(mame / "mame.exe"), "-listfull", game],
                cwd=str(mame),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
            if metadata.returncode:
                raise RuntimeError(metadata.stdout.strip() or tr("MAME returned no metadata."))
            mame_title = parse_mame_title(metadata.stdout, game)
            if not mame_title:
                raise ValueError(tr("MAME does not know the ROM set '{setname}'.").format(setname=game))
            verification = subprocess.run(
                [
                    str(mame / "mame.exe"),
                    "-rompath",
                    str(rom_dir),
                    "-verifyroms",
                    game,
                ],
                cwd=str(mame),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            QMessageBox.warning(self, tr("Profile creation"), str(exc))
            return

        existing = self.profile_drafts.get(game, {})
        title, accepted = QInputDialog.getText(
            self,
            tr("Draft game profile"),
            tr("Name shown for {setname}:").format(setname=game),
            text=str(existing.get("title", mame_title)),
        )
        if not accepted:
            return
        title = title.strip()
        if not title:
            QMessageBox.warning(self, tr("Profile creation"), tr("The game name cannot be empty."))
            return

        verified = romset_is_verified(game, verification.returncode, verification.stdout)
        rom_note = None
        if not verified and rom_problems(game, verification.stdout):
            # only alternative BIOS versions missing (e.g. Neo Geo: MAME boots with the default BIOS) or logic
            # dumps (PALs) that differ (MAME warns and runs)
            try:
                listxml = subprocess.run(
                    [str(mame / "mame.exe"), "-listxml", game],
                    cwd=str(mame), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
                    creationflags=CREATE_NO_WINDOW,
                ).stdout
                reason = romset_runs_anyway(game, verification.stdout, listxml)
                if reason:
                    verified = True
                    problems = rom_problems(game, verification.stdout)
                    notes = []
                    if "bios" in reason:
                        notes.append(tr(
                            "only {n} ROMs of alternative BIOS versions are missing: the game starts with the default "
                            "BIOS").format(n=sum(p.upper().startswith("NOT FOUND") for p in problems.values())))
                    if "pld" in reason:
                        notes.append(tr(
                            "{n} logic chip dumps (PAL) differ from MAME's: they hold no program, graphics or sound, "
                            "MAME starts the game with a warning").format(
                                n=sum(not p.upper().startswith("NOT FOUND") for p in problems.values())))
                    rom_note = "; ".join(notes)
            except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
                self._log(tr("Alternative BIOS check failed: {error}").format(error=exc))
        draft = {
            **existing,
            "setname": game,
            "title": title,
            "mame_title": mame_title,
            "status": "draft",
            "capture_frames": self.frame_count.value(),
            "rom_status": "verified" if verified else "incomplete",
            "rom_check": verification.stdout.strip(),
            **({"rom_note": rom_note} if rom_note else {}),
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        updated_drafts = {**self.profile_drafts, game: draft}
        try:
            save_profile_drafts(PROFILE_DRAFTS_FILE, updated_drafts)
        except OSError as exc:
            QMessageBox.critical(self, tr("Saving the profile"), str(exc))
            return
        self.profile_drafts = updated_drafts
        item = self.games.currentItem()
        if item and item.data(Qt.ItemDataRole.UserRole) == game:
            item.setText(f"{title}  ({game})")
            item.setIcon(self._status_icon("draft"))
            item.setData(GAME_STATUS_ROLE, "draft")
            item.setData(GAME_SYSTEM_ROLE, self._game_system(game))
            item.setToolTip(f"{game}: {tr('draft profile')}")
        self._update_game_controls()
        self._log(tr("Draft profile saved for {setname}.").format(setname=game))
        if verified:
            self.statusBar().showMessage(
                tr("Draft profile saved for {setname}; ROMs verified").format(setname=game)
                + (f" ({rom_note})." if rom_note else ".")
            )
            if rom_note:
                self._log(f"{game}: {rom_note}.")
        else:
            self.statusBar().showMessage(tr("Draft profile saved for {setname}; ROMs incomplete.").format(setname=game))
            QMessageBox.warning(
                self,
                tr("ROM check"),
                tr("The draft was saved, but MAME reports missing or invalid ROMs:") + "\n\n"
                + (verification.stdout.strip() or tr("No details given by MAME."))
                + rom_hint(game, verification.stdout),
            )

    def analyze_hardware(self) -> None:
        game = self.selected_game
        draft = self.profile_drafts.get(game or "")
        if not game or not draft or game in self.profiles or self.worker is not None:
            return
        if draft.get("rom_status") != "verified":
            QMessageBox.warning(
                self,
                tr("Hardware analysis"),
                tr("First fix or check the ROMs again by updating the draft."),
            )
            return
        try:
            mame = self._mame_directory()
            rom_path = self.rom_path.text().strip()
            if not rom_path or not Path(rom_path).is_dir():
                raise ValueError(tr("The ROM folder does not exist: {folder}").format(folder=rom_path))
            inventory_script = APP_DIR / "mame_probe" / "inventory.lua"
            if not inventory_script.is_file():
                raise FileNotFoundError(tr("MAME probe not found: {path}").format(path=inventory_script))
            probe_name = (
                f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', game)}_hardware_probe_"
                f"{datetime.now():%Y%m%d_%H%M%S_%f}"
            )
            probe_dir = ROOT / "sessions" / probe_name
            probe_dir.mkdir(parents=True, exist_ok=False)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Hardware analysis"), str(exc))
            return

        rom_dir = Path(rom_path)
        self._start_job(
            tr("Hardware analysis of {setname}").format(setname=game),
            self._hardware_analysis_operation(
                game,
                mame,
                rom_dir,
                inventory_script,
                probe_dir,
            ),
        )

    def _hardware_analysis_operation(
        self,
        game: str,
        mame: Path,
        rom_dir: Path,
        inventory_script: Path,
        probe_dir: Path,
    ) -> Operation:
        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> object:
            progress(0, 0, tr("Reading the MAME metadata"))
            xml_lines: list[str] = []
            run_process(
                [str(mame / "mame.exe"), "-listxml", game],
                mame,
                log,
                process_tree_changed=process_tree_changed,
                output_lines=xml_lines,
                log_output=False,
            )
            machine = parse_mame_machine_xml("\n".join(xml_lines), game)
            candidates = match_hardware_profiles(machine, self.hardware_profiles)

            progress(0, 0, tr("MAME runtime inventory"))
            environment = os.environ.copy()
            environment["SG_OUT"] = probe_dir.as_posix()
            environment["SG_FRAME"] = "1500"
            run_process(
                [
                    str(mame / "mame.exe"),
                    "-rompath",
                    str(rom_dir),
                    game,
                    "-skip_gameinfo",
                    "-autoboot_script",
                    str(inventory_script),
                    "-video",
                    "none",
                    "-sound",
                    "none",
                    "-nothrottle",
                ],
                mame,
                log,
                process_tree_changed=process_tree_changed,
                env=environment,
            )
            inventory_path = probe_dir / "inventory.txt"
            inventory_text = inventory_path.read_text(encoding="utf-8")
            inventory = summarize_mame_inventory(inventory_text)
            analysis = {
                "status": "completed",
                "analyzed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "machine": machine,
                "candidates": candidates,
                "inventory": inventory,
                "inventory_path": str(inventory_path),
                "report_path": str(probe_dir / "hardware_analysis.json"),
            }
            Path(analysis["report_path"]).write_text(
                json.dumps(analysis, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            log(tr("Inventory saved: {path}").format(path=inventory_path))
            if candidates:
                log(tr("Candidate standard profiles: {names}").format(
                    names=", ".join(candidate["name"] for candidate in candidates)))
            else:
                log(tr("No matching standard hardware profile."))
            return {
                "kind": "hardware_analysis",
                "setname": game,
                "analysis": analysis,
            }

        return operation

    def _checked_sessions(self) -> list[Path]:
        return [
            Path(item.data(0, Qt.ItemDataRole.UserRole))
            for item in self._session_items()
            if item.checkState(0) == Qt.CheckState.Checked
        ]

    def _mame_directory(self) -> Path:
        path = Path(self.mame_path.text().strip())
        if not (path / "mame.exe").is_file():
            raise ValueError(tr("mame.exe not found in {folder}").format(folder=path))
        return path

    def _output_directory(self) -> Path:
        value = self.output_path.text().strip()
        if not value:
            raise ValueError(tr("Select an output folder."))
        path = Path(value)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def record_gameplay(self) -> None:
        game = self.selected_game
        profile = self._effective_profile(game)
        if not game or self.worker is not None or profile is None:
            return
        try:
            mame = self._mame_directory()
            rom_path = Path(self.rom_path.text().strip())
            if not rom_path.is_dir():
                raise ValueError(tr("The ROM folder does not exist: {folder}").format(folder=rom_path))
            inp_dir = mame / "inp"
            inp_dir.mkdir(parents=True, exist_ok=True)
            name = f"{game}_play_{datetime.now():%Y%m%d_%H%M%S_%f}"
            recording_path = inp_dir / f"{name}.inp"
            session_path = ROOT / "sessions" / name
            if recording_path.exists() or session_path.exists():
                raise FileExistsError(tr("A recording or session named {name} already exists.").format(name=name))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Game recording"), str(exc))
            return

        if not self._confirm_disk_space(tr("Game recording"),
                                        disk_space.capture_bytes(profile, disk_space.RECORDING_FRAMES)):
            return
        if not self._confirm_power(tr("Game recording")):
            return
        cheat_args = self._ask_auto_cheats(profile)
        if cheat_args is None:
            return

        controls = tr(
            "Default MAME controls for player 1:\n"
            "Arrows = movement · Left Ctrl = button 1 · Left Alt = button 2\n"
            "5 = insert coin · 1 = Start."
        ) + "\n"
        if profile.get("controls_note"):
            controls += str(profile["controls_note"]) + "\n"       # e.g. what the buttons do in this game
        controls += tr(
            "If the keys do not match, open the menu with Tab and check \"Input (this Machine)\"."
        ) + "\n\n"
        if cheat_args:
            if int((profile.get("auto_cheats") or {}).get("levels", 1)) > 1:
                level = cheat_args[cheat_args.index("-Level") + 1]
                controls += tr(
                    "Automatic cheats active: infinite lives and invincibility, starting from level {level}. "
                    "They are reapplied identically in the replay."
                ).format(level=level) + "\n\n"
            else:
                controls += tr(
                    "Automatic cheats active: infinite lives and invincibility. "
                    "They are reapplied identically in the replay."
                ) + "\n\n"
        answer = QMessageBox.question(
            self,
            tr("Game recording"),
            controls
            + tr("MAME will open in normal mode, without capture.\n"
                 "Play the game and close MAME with Esc: the app will then replay the recording "
                 "automatically and capture the session."),
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Ok:
            return

        script = str(APP_DIR / "capture.ps1")
        common = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script,
            "-Game",
            game,
            "-Mame",
            str(mame),
            *self._launch_args(game),
        ]
        record_command = [*common, "-Record", name, *cheat_args]
        try:
            sampling = capture_sampling_args(profile)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Game recording"), str(exc))
            return
        playback_command = [*common, "-Playback", name, "-Name", name, *sampling]

        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> str:
            progress(0, 0, tr("Play in MAME and close it with Esc to start the replay"))
            run_process(
                record_command,
                ROOT,
                log,
                process_tree_changed=process_tree_changed,
                disk_path=ROOT / "sessions",
            )
            if not recording_path.is_file() or recording_path.stat().st_size == 0:
                raise RuntimeError(tr("MAME did not create a valid recording: {path}").format(path=recording_path))

            log(tr("Recording saved: {path}").format(path=recording_path))
            progress(0, 0, tr("Automatic replay and capture of the session"))
            run_process(
                playback_command,
                ROOT,
                log,
                process_tree_changed=process_tree_changed,
                disk_path=ROOT / "sessions",
                stop_session=session_path,
            )
            manifest_path = session_path / "manifest.json"
            if not manifest_path.is_file():
                raise RuntimeError(tr("The replay did not create the manifest: {path}").format(path=manifest_path))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            frame_count = manifest.get("frames") if isinstance(manifest, dict) else None
            if not isinstance(frame_count, int) or frame_count <= 0:
                raise RuntimeError(tr("The captured session contains no frames: {path}").format(path=manifest_path))
            if manifest.get("setname") != game:
                raise RuntimeError(tr("The captured session does not belong to the set {setname}.").format(setname=game))
            frames_path = session_path / "frames.jsonl"
            if not frames_path.is_file() or frames_path.stat().st_size == 0:
                raise RuntimeError(tr("The captured session lacks the per-frame data: {path}").format(path=frames_path))
            check_captured_session(manifest, profile)
            self._pack_session(session_path, log, progress, process_tree_changed)
            log(tr("Session captured: {path}").format(path=session_path))
            return name

        self.pending_session = name
        self._start_job(tr("Recording and capture of a game of {setname}").format(setname=game), operation)
        if self.worker is not None:
            self.start_preview(ROOT / "sessions" / name)

    def _ask_auto_cheats(self, profile: dict | None) -> list[str] | None:
        """Ask starting level and plane when the profile has automatic cheats.

        Returns the capture.ps1 arguments ([] = no cheats configured) or None if the user cancelled."""
        cheats = (profile or {}).get("auto_cheats")
        if not isinstance(cheats, dict):
            return []
        levels = int(cheats.get("levels", 1))
        level, accepted = 1, True
        if levels > 1:                      # no starting-level cheat (e.g. Gods: passwords): nothing to ask
            level, accepted = QInputDialog.getInt(
                self,
                tr("Automatic cheats"),
                tr("The game will use infinite lives and invincibility, so you can reach every level.\n"
                   "Starting level (1-{levels}):").format(levels=levels),
                1,
                1,
                levels,
            )
        if not accepted:
            return None
        plane = None
        planes = cheats.get("planes") or []
        if planes:
            choices = [tr("Chosen in the game"), *(tr(name) for name in planes)]
            choice, accepted = QInputDialog.getItem(
                self, tr("Automatic cheats"), f"{choice_label(cheats)}:", choices, 0, False
            )
            if not accepted:
                return None
            plane = choices.index(choice) - 1 if choice in choices[1:] else None
        try:
            return auto_cheat_args(profile, level, plane)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Automatic cheats"), str(exc))
            return None

    def capture_graphics(self) -> None:
        game = self.selected_game
        profile = self._effective_profile(game)
        if not profile:
            return
        try:
            mame = self._mame_directory()
        except ValueError as exc:
            QMessageBox.warning(self, tr("MAME configuration"), str(exc))
            return
        frames = self.frame_count.value()
        if not self._confirm_disk_space(tr("Demo capture"), disk_space.capture_bytes(profile, frames)):
            return
        if not self._confirm_power(tr("Demo capture")):
            return
        name = f"{game}_capture_{datetime.now():%Y%m%d_%H%M%S}"
        command = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(APP_DIR / "capture.ps1"),
            "-Game",
            game,
            "-Frames",
            str(frames),
            "-Name",
            name,
            "-Mame",
            str(mame),
            "-CleanNvram",          # so the demo can be played again identically (Extract animations)
        ]
        command.extend(self._launch_args(game))
        try:
            command.extend(capture_sampling_args(profile))
        except ValueError as exc:
            QMessageBox.warning(self, tr("Demo capture"), str(exc))
            return

        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> str:
            session_path = ROOT / "sessions" / name
            run_process(command, ROOT, log, process_tree_changed=process_tree_changed,
                        disk_path=ROOT / "sessions", stop_session=session_path)
            manifest_path = session_path / "manifest.json"
            if not manifest_path.is_file():
                raise RuntimeError(tr("The capture did not create the manifest: {path}").format(path=session_path))
            check_captured_session(json.loads(manifest_path.read_text(encoding="utf-8")), profile)
            self._pack_session(session_path, log, progress, process_tree_changed)
            return name

        self.pending_session = name
        self._start_job(tr("Demo capture (attract mode) of {setname}").format(setname=game), operation)
        if self.worker is not None:
            self.start_preview(ROOT / "sessions" / name)

    def start_tour(self) -> None:
        """Automatic tour: the game plays itself with the profile's cheats (shmup_tour.lua) and is captured."""
        game = self.selected_game
        profile = self._effective_profile(game)
        if not game or self.worker is not None or not tour_available(profile):
            return
        try:
            mame = self._mame_directory()
            sampling = capture_sampling_args(profile)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Automatic tour"), str(exc))
            return
        cheats = profile.get("auto_cheats") or {}
        planes = cheats.get("planes") or []
        plane = None
        suffix = "auto"
        if planes:
            choice, accepted = QInputDialog.getItem(
                self,
                tr("Automatic tour"),
                tr("The game will complete itself with infinite lives and invincibility.") + "\n"
                + f"{choice_label(cheats)}:",
                [tr(name) for name in planes],
                int(profile["auto_tour"].get("default_choice", 0)),
                False,
            )
            if not accepted:
                return
            plane = [tr(name) for name in planes].index(choice)
            # the session name keeps the profile's own (English) name, whatever the interface language
            suffix = choice_key(planes[plane]) or str(plane)
        players = 1
        if tour_two_players(profile):
            number = self._ask_player_count(tr("Automatic tour"))
            if number is None:
                return
            players = number
        try:
            env = tour_environment(profile, plane, players=players)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Automatic tour"), str(exc))
            return
        if not self._confirm_disk_space(tr("Automatic tour"),
                                        disk_space.capture_bytes(profile, disk_space.TOUR_FRAMES)):
            return
        if not self._confirm_power(tr("Automatic tour")):
            return
        players_suffix = "2p_" if players == 2 else ""
        name = f"{game}_tour_{players_suffix}{suffix}_{datetime.now():%Y%m%d_%H%M%S}"
        session_path = ROOT / "sessions" / name
        command = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(APP_DIR / "capture.ps1"),
            "-Game",
            game,
            "-Frames",
            "0",
            "-Name",
            name,
            "-Mame",
            str(mame),
            "-Script",
            str(APP_DIR / "mame_probe" / "shmup_tour.lua"),
            *sampling,
        ]
        command.extend(self._launch_args(game))
        last_level = int(profile["auto_tour"].get("last_level", 7))

        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> str:
            stop = Event()

            def watch_tour() -> None:
                reported = None
                while not stop.wait(2.0):
                    levels = tour_levels(session_path)
                    current = levels[-1] if levels else None
                    if current != reported:
                        reported = current
                        label = (tr("level {level} of {last}").format(level=current, last=last_level) if current
                                 else tr("game starting"))
                        progress(0, 0, tr("Automatic tour: {state}").format(state=label))
                        if current:
                            log(tr("Automatic tour: level {level} reached").format(level=current))

            progress(0, 0, tr("Automatic tour: {state}").format(state=tr("game starting")))
            watcher = Thread(target=watch_tour, name="tour-progress", daemon=True)
            watcher.start()
            try:
                run_process(command, ROOT, log, process_tree_changed=process_tree_changed, env=env,
                            disk_path=ROOT / "sessions", stop_session=session_path)
            finally:
                stop.set()
                watcher.join()
            manifest_path = session_path / "manifest.json"
            if not manifest_path.is_file():
                raise RuntimeError(tr("The automatic tour did not create the manifest: {path}").format(path=session_path))
            check_captured_session(json.loads(manifest_path.read_text(encoding="utf-8")), profile)
            # how to play the same tour again (Extract animations from a stretch of it)
            (session_path / TOUR_SETTINGS_FILE).write_text(
                json.dumps({"choice": plane, "players": players}), encoding="utf-8")
            self._pack_session(session_path, log, progress, process_tree_changed)
            levels = tour_levels(session_path)
            log(tr("Automatic tour finished: levels {levels}").format(
                levels=', '.join(map(str, sorted(levels))) or tr("none")))
            return name

        self.pending_session = name
        self._start_job(tr("Automatic tour of {setname}").format(setname=game), operation)
        if self.worker is not None:
            self.start_preview(ROOT / "sessions" / name)

    def cancel_job(self) -> None:
        worker = self.worker
        if worker is None or not worker.isRunning():
            return
        answer = QMessageBox.question(
            self,
            tr("Cancel task"),
            tr("Stop the running task? MAME will be closed and the files made so far will be deleted.")
            if getattr(self, "_job_cleanup", None) else
            tr("Stop the running task? MAME will be closed and the partial session will stay in the table."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or self.worker is not worker:
            return
        self.cancel_button.setEnabled(False)
        self.statusBar().showMessage(tr("Stopping the running task…"))
        self._log(tr("Cancellation requested."))
        try:
            worker.cancel()
        except OSError as exc:
            self._log(tr("Cannot stop the MAME processes: {error}").format(error=exc))
            QMessageBox.critical(self, tr("Cancel task"), str(exc))

    def regenerate_sheets(self) -> None:
        """The published sheets again, from the same sessions (after the user corrected some sprites)."""
        profile = self._effective_profile(self.selected_game)
        if not profile:
            return
        output = self._output_directory() / self.selected_game / "sprites"
        sessions = [ROOT / "sessions" / name for name in published_sheet_sessions(profile["graphics"], output)]
        missing = [path.name for path in sessions if not (path / "manifest.json").is_file()]
        if missing or not sessions:
            QMessageBox.warning(self, tr("Sprite corrections"),
                                tr("The sheets cannot be generated again: these sessions are no longer there:")
                                + "\n" + "\n".join(missing))
            return
        self.extract_graphics(sessions)

    def extract_graphics(self, regenerate: list[Path] | None = None) -> None:
        """Sheets from the checked sessions; `regenerate`: from these, without asking to replace the old ones."""
        game = self.selected_game
        # supported profile, or the family defaults for a verified draft (family profile)
        profile = self._effective_profile(game)
        sessions = regenerate or self._checked_sessions()
        if not sessions or not profile:
            return
        try:
            output = self._output_directory() / game / "sprites"
            output.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Output folder"), str(exc))
            return
        may_overwrite = []
        previous_results = {}
        for path in sessions:
            result = load_graphics_status(path, profile["graphics"], output)
            previous_results[path.name] = result
            if result.get("status") in (
                "completed", "partial", "in_progress", "failed", "unreadable"
            ) or result.get("last_success"):
                may_overwrite.append(path.name)
        # sheets already published in the output folder from OTHER sessions are replaced as well: say which
        selected_names = {path.name for path in sessions}
        other_sources = [name for name in published_sheet_sessions(profile["graphics"], output)
                         if name not in selected_names]
        warnings = []
        if all(is_stretch(path.name) for path in sessions):
            warnings.append(
                tr("Only stretches captured for the animations are selected: the sheets will hold only the graphics "
                   "of those moments (on CPS-1 and CPS-2 without the backgrounds). For complete sheets select the whole "
                   "sessions (demo, game, automatic tour).")
            )
        if may_overwrite:
            warnings.append(
                tr("These sessions already have results or an earlier / incomplete state:") + "\n"
                + ', '.join(may_overwrite)
            )
        if other_sources:
            warnings.append(
                tr("The folder {folder} holds sheets generated from other sessions, not selected now:").format(
                    folder=output) + "\n"
                + "\n".join(f"• {name}" for name in other_sources)
                + "\n" + tr("Those sheets will be replaced by the ones of the selected sessions.")
            )
        if warnings and not regenerate:
            answer = QMessageBox.question(
                self,
                tr("Overwriting the sheets"),
                "\n\n".join(warnings) + "\n\n" + tr("Do you want to continue?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        self.active_graphics_sessions = set(sessions)
        self._refresh_session_items()

        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> None:
            session_args = [str(path) for path in sessions]
            started_at = datetime.now().astimezone().isoformat(timespec="seconds")
            attempt = {
                "status": "in_progress",
                "started_at": started_at,
                "session_names": [path.name for path in sessions],
                "output": str(output),
            }
            save_graphics_attempt(sessions, attempt, previous_results)
            try:
                if profile["graphics"] == "m4":
                    args = ["m4", *session_args, "--out", str(output)]
                    observed = game_data.find_game_file(game, "observed_legacy.json")
                    if observed is not None:
                        args.extend(["--observed", str(observed)])
                    self._run_pysg(args, log, progress, process_tree_changed)
                    self._run_pysg(["tilemaps", *session_args, "--out", str(output)], log, progress,
                                   process_tree_changed)
                elif profile["graphics"] == "bublbobl":
                    self._run_pysg(["bublbobl", *session_args, "--out", str(output)], log, progress,
                                   process_tree_changed)
                elif profile["graphics"] == "konami88":
                    if len(sessions) != 1:
                        raise ValueError(tr("For '88 Games select a single capture session."))
                    self._run_pysg(["88games", str(sessions[0]), "--out", str(output)], log, progress,
                                   process_tree_changed)
                elif profile["graphics"] in ("cps2", "cps1"):
                    # output = <root>\<set>\sprites: cps2 (also for CPS-1) works in sprites\work\<batch> and
                    # publishes there
                    self._run_pysg(cps2_extraction_args(profile, sessions, output.parent.parent,
                                                        sprites_only=regenerate is not None), log, progress,
                                   process_tree_changed)
                elif profile["graphics"] in ("neogeo", "megadrive"):
                    self._run_pysg(neogeo_extraction_args(profile, sessions, output.parent.parent,
                                                          sprites_only=regenerate is not None), log, progress,
                                   process_tree_changed)
                else:
                    raise ValueError(tr("Graphics command not configured: {graphics}").format(graphics=profile['graphics']))
                result = collect_graphics_result(
                    profile["graphics"],
                    output,
                    [path.name for path in sessions],
                )
                completed_attempt = {
                    **attempt,
                    **result,
                    "status": "completed",
                    "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
                save_graphics_attempt(sessions, completed_attempt)
            except (Exception, SystemExit) as exc:
                failed_attempt = {
                    **attempt,
                    "status": "failed",
                    "completed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "error": str(exc),
                }
                save_graphics_attempt(sessions, failed_attempt)
                raise
            return None

        label = tr("Graphics generation of {setname}").format(setname=game)
        if not self._confirm_power(label):
            return
        # runs in a child process (_run_pysg): Cancel closes it like a MAME capture
        self._start_job(label, operation, result_view="sprites")

    def extract_maps(self) -> None:
        """Maps of the levels from the checked sessions."""
        from .map_view import load_report

        game = self.selected_game
        profile = self._effective_profile(game)
        sessions = self._checked_sessions()
        if not sessions or not maps_available(profile):
            return
        try:
            root = self._output_directory()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Output folder"), str(exc))
            return
        whole = [path for path in sessions if not is_stretch(path.name)]    # stretches have no backgrounds
        if not whole:
            QMessageBox.information(self, tr("Maps"), tr(
                "Only stretches captured for the animations are selected, and they hold no backgrounds: select a whole "
                "session (demo, game, automatic tour)."))
            return
        names = {path.name for path in whole}
        others = [name for name in (load_report(root / game / "maps") or {}).get("sessions", []) if name not in names]
        if others:
            answer = QMessageBox.question(
                self, tr("Maps"),
                tr("The maps of this game were also made from sessions not selected now:") + "\n"
                + "\n".join(f"• {name}" for name in others)
                + "\n\n" + tr("They will be replaced by the ones of the selected sessions.")
                + "\n\n" + tr("Do you want to continue?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return

        def operation(log: Callable[[str], None], progress: ProgressCallback,
                      process_tree_changed: ProcessTreeCallback) -> None:
            self._run_pysg(maps_args(profile, whole, root, mame), log, progress, process_tree_changed)

        mame = Path(self.mame_path.text().strip())
        label = tr("Maps of {setname}").format(setname=game)
        if self._confirm_power(label):
            self._start_job(label, operation, result_view="maps")

    def extract_fonts(self) -> None:
        """Fonts of the text layer from the checked sessions, shown in the Sprite tab."""
        game = self.selected_game
        profile = self._effective_profile(game)
        sessions = self._checked_sessions()
        if not sessions or not fonts_available(profile):
            return
        try:
            root = self._output_directory()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Output folder"), str(exc))
            return
        mame = Path(self.mame_path.text().strip())

        def operation(log: Callable[[str], None], progress: ProgressCallback,
                      process_tree_changed: ProcessTreeCallback) -> None:
            self._run_pysg(fonts_args(sessions, root, mame), log, progress, process_tree_changed)

        label = tr("Fonts of {setname}").format(setname=game)
        if self._confirm_power(label):
            self._start_job(label, operation, result_view="sprites")

    def _ask_player_count(self, title: str) -> int | None:
        """1 or 2 players (the second one repeats what the first does: both characters are captured); None if
        cancelled."""
        labels = [tr("1 player"), tr("2 players (both characters in the sheets)")]
        picked, accepted = QInputDialog.getItem(self, title, tr("Players:"), labels, 0, False)
        return labels.index(picked) + 1 if accepted else None

    def _stretch_plan(self, session: Path) -> tuple[dict | None, str]:
        """How a stretch of the session (or of the one a stretch was cut from) can be played again: a recorded game
        ({"kind": "playback"}, its .inp in the MAME inp folder) or an automatic tour ({"kind": "tour", "choice",
        "players"}); None and the reason otherwise."""
        profile = self._effective_profile(self.selected_game)
        if not stretch_available(profile):
            return None, ""
        source = stretch_origin(session)
        recording = Path(self.mame_path.text().strip()) / "inp" / f"{source.name}.inp"
        if recording.is_file():
            return {"kind": "playback", "source": source}, ""
        if "_tour_" in source.name:
            settings = tour_settings(source, profile)
            if settings is None:
                return None, tr("This automatic tour cannot be played again: its weapon or character is not known.")
            return {"kind": "tour", "source": source, **settings}, ""
        if "_capture_" in source.name:                 # demo: no inputs, the same frames when started again
            return {"kind": "demo", "source": source, "clean_nvram": demo_clean_nvram(source)}, ""
        return None, tr("Only for recorded games, automatic tours and demos: this session has no recording (.inp) to "
                        "play again.")

    def _stretch_source(self, session: Path) -> Path | None:
        plan, _ = self._stretch_plan(session)
        return plan["source"] if plan else None

    def capture_stretch(self) -> None:
        """Dense capture (sprites of every frame) of a stretch of the selected recorded game or automatic tour (played
        again: a tour must give the same frames, checked on the video RAM the tour saved), then the animations found
        in it (Animations tab)."""
        selected = self._selected_session_paths()
        game = self.selected_game
        profile = self._effective_profile(game)
        if len(selected) != 1 or not game or self.worker is not None:
            return
        plan, _ = self._stretch_plan(selected[0])
        if plan is None:
            return
        source = plan["source"]                         # a stretch selected: its recorded game or tour
        try:
            mame = self._mame_directory()
            output = self._output_directory()
        except ValueError as exc:
            QMessageBox.warning(self, tr("Extract animations"), str(exc))
            return
        from .stretch_view import StretchDialog

        per_frame = disk_space.capture_bytes(profile, 1000, share_every=1, shot_every=0) // 1000
        dialog = StretchDialog(source, session_frame_count(source), per_frame, self,
                               available_memory=disk_space.available_memory())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        first, last = dialog.stretch()
        if not self._confirm_disk_space(tr("Extract animations"), (last - first + 1) * per_frame):
            return
        if not self._confirm_power(tr("Extract animations")):
            return
        name = f"{source.name}_stretch_{first}-{last}"
        command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(APP_DIR / "capture.ps1"),
                   "-Game", game, "-Mame", str(mame), "-Name", name, "-Force",
                   "-ShareEvery", "1", "-SharePhase", str(first), "-Until", str(last),
                   "-ShotEvery", "30", "-ShotFrom", str(first)]
        env = None
        if plan["kind"] == "tour":
            try:
                env = tour_environment(profile, plan["choice"], players=plan["players"])
            except ValueError as exc:
                QMessageBox.warning(self, tr("Extract animations"), str(exc))
                return
            command += ["-Frames", "0", "-Script", str(APP_DIR / "mame_probe" / "shmup_tour.lua")]
        elif plan["kind"] == "demo":
            if plan["clean_nvram"]:
                command += ["-CleanNvram"]
        else:
            command += ["-Playback", source.name]
        command += self._launch_args(game)
        session = ROOT / "sessions" / name

        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> str:
            progress(0, 0, tr("Replay of the game up to frame {frame}").format(frame=last))
            run_process(command, ROOT, log, process_tree_changed=process_tree_changed, env=env,
                        disk_path=ROOT / "sessions")
            if not (session / "manifest.json").is_file():
                raise RuntimeError(tr("The capture did not complete: {path}").format(path=session))
            if plan["kind"] in ("tour", "demo"):
                from .animation_studio import replay_differences, same_game

                tour = plan["kind"] == "tour"
                progress(0, 0, tr("Comparing with the automatic tour") if tour else tr("Comparing with the demo"))
                compared, differing, last_compared = replay_differences(source, session)
                if not same_game(compared, differing, last_compared):
                    if tour:
                        message = tr(
                            "The automatic tour played again differs from {source} from frame {frame}: the stretch "
                            "is not the one chosen (cheats or profile changed since the tour?). The capture is in "
                            "{path}: you can delete it.")
                    elif plan["clean_nvram"]:
                        message = tr(
                            "The demo played again differs from {source} from frame {frame}: the stretch is not the "
                            "one chosen (MAME version or ROMs changed since the capture?). The capture is in {path}: "
                            "you can delete it.")
                    else:
                        message = tr(
                            "The demo played again differs from {source} from frame {frame}: the game's saved state "
                            "(NVRAM: high scores, counters) changed since the capture. Capture the demo again: new "
                            "demo captures start from an empty NVRAM and can always be played again. The capture is "
                            "in {path}: you can delete it.")
                    raise RuntimeError(message.format(source=source.name, frame=differing[0] + 1, path=session))
                log((tr("Same game as the automatic tour: {count} frames compared") if tour
                     else tr("Same demo as the capture: {count} frames compared")).format(count=compared))
                if differing:
                    log(tr("{count} of them differ by a few bytes (first frame {frame}): transient, the game is "
                           "the same").format(count=len(differing), frame=differing[0] + 1))
            self._pack_session(session, log, progress, process_tree_changed)
            self._run_pysg(["animations", str(session), "--output-root", str(output)], log, progress,
                           process_tree_changed)
            return name

        self.pending_session = name
        self.active_animation_source, self.active_animation_stretch = source, (first, last)
        self.active_animation_progress = ""
        animations = Path(output) / game / "animations" / name

        def cleanup() -> None:              # cancelled: nothing half made stays behind
            remove_partial(ROOT / "sessions", session, self._log)
            remove_partial(Path(output), animations, self._log)

        self._start_job(tr("Animations from {session}").format(session=source.name), operation, result_view="animations",
                        on_cancel=cleanup)

    def new_animation(self, session_name: str) -> None:
        """Guided animation: a click on an object of the stretch, its poses followed in the child process
        (pysg animation-track), then the dialog to choose the steps (opened when the job completes)."""
        if self.worker is not None:
            return
        session = ROOT / "sessions" / session_name
        if not (session / "manifest.json").is_file():
            QMessageBox.warning(self, tr("Identify animation"),
                                tr("The session {name} is not in the sessions folder.").format(name=session_name))
            return
        try:
            output = self._output_directory()
        except ValueError as exc:
            QMessageBox.warning(self, tr("Identify animation"), str(exc))
            return
        from .animation_view import PickObjectDialog

        dialog = PickObjectDialog(session, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.selection() is None:
            return
        frame, x, y = dialog.selection()
        setname = json.loads((session / "manifest.json").read_text(encoding="utf-8")).get("setname", "")
        track = output / str(setname) / "animations" / session_name / "tracks" / f"{frame}_{x}_{y}" / "track.json"

        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> dict:
            progress(0, 0, tr("Following the object"))
            self._run_pysg(["animation-track", str(session), "--frame", str(frame), "--x", str(x), "--y", str(y),
                            "--output-root", str(output)], log, progress, process_tree_changed)
            return {"kind": "animation_track", "track": str(track)}

        self._start_job(tr("Identify animation in {session}").format(session=session_name), operation,
                        result_view="animations")

    def _open_track_dialog(self, track: Path) -> None:
        from .animation_view import TrackDialog

        if not track.is_file():
            QMessageBox.warning(self, tr("Identify animation"), tr("No poses found: {path}").format(path=track))
            return
        dialog = TrackDialog(track, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.written:
            self._log(tr("Animation saved: {path}").format(path=dialog.written[0]))
            self._animation_to_select = dialog.written[0]
            self._refresh_results(force=True)

    def extract_audio(self) -> None:
        game = self.selected_game
        profile = self._effective_profile(game)
        if not profile_has_audio(profile):
            return
        from .cps2_audio import audio_config_exists

        # the game folder that holds the sound test configuration (local/<set> or games/<set>); new: local/<set>
        sound_config = (game_data.find_game_file(game, game_data.SOUND_PS1_FILE)
                        or game_data.find_game_file(game, game_data.SOUND_JSON_FILE))
        game_dir = sound_config.parent if sound_config else game_data.local_game_dir(game, ROOT)
        setup = AUDIO_SETUP.get(str(profile.get("audio_auto")))
        auto_setup = setup is not None and not audio_config_exists(game_dir)
        try:
            mame = self._mame_directory()
            output = self._output_directory() / game / "audio"
            m1_root = Path(self.m1_path.text().strip())
            if auto_setup and not (m1_root / "lists" / "en").is_dir():
                raise ValueError(
                    tr("Configuring the {family} audio needs the BridgeM1 folder (with m1.xml and lists\\en):").format(
                        family=setup[1]) + f"\n{m1_root}"
                )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Configuration"), str(exc))
            return
        draft = self.profile_drafts.get(game) or {}
        machine = (draft.get("hardware_analysis") or {}).get("machine") or {}
        parent = machine.get("cloneof") if isinstance(machine, dict) else None
        audio_status, _, audio_report = self._audio_report_status(game)
        if audio_report.is_file():
            answer = QMessageBox.question(
                self,
                tr("Audio already extracted"),
                tr("An audio report already exists ({status}).\n"
                   "A new extraction will update the existing WAVs. Do you want to continue?").format(status=audio_status),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        needed = (disk_space.audio_bytes(disk_space.track_seconds(game_dir / game_data.TRACKS_FILE))
                  if (game_dir / game_data.TRACKS_FILE).is_file() else disk_space.AUDIO_DEFAULT_BYTES)
        if not self._confirm_disk_space(tr("Audio extraction"), needed):
            return
        if not self._confirm_power(tr("Audio extraction")):
            return
        raw_name = f"{game}_audio_{datetime.now():%Y%m%d_%H%M%S}"
        command = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(APP_DIR / "soundtest.ps1"),
            "-Game",
            game,
            "-Name",
            raw_name,
            "-Mame",
            str(mame),
            *self._launch_args(game),
        ]
        raw_dir = ROOT / "sessions" / raw_name
        track_file = game_dir / game_data.TRACKS_FILE

        def count_tracks() -> int:
            total = sum(
                1 for line in track_file.read_text(encoding="utf-8").splitlines()
                if line.strip() and line.count("|") >= 2
            )
            if not total:
                raise ValueError(tr("No valid track in: {path}").format(path=track_file))
            return total

        if not auto_setup:
            try:
                count_tracks()
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, tr("Track list"), str(exc))
                return

        def operation(
            log: Callable[[str], None],
            progress: ProgressCallback,
            process_tree_changed: ProcessTreeCallback,
        ) -> None:
            if auto_setup:
                progress(0, 0, tr("{family} audio configuration (M1 track list)").format(family=setup[1]))
                arguments = [setup[0], game, "--m1", str(m1_root), "--dir", str(game_dir)]
                if parent:
                    arguments += ["--parent", str(parent)]
                self._run_pysg(arguments, log, progress, process_tree_changed)
            track_total = count_tracks()
            progress(0, track_total, tr("Starting MAME"))
            run_process(
                command,
                ROOT,
                log,
                audio_log=raw_dir / "soundtest_log.txt",
                audio_total=track_total,
                progress=progress,
                process_tree_changed=process_tree_changed,
                disk_path=ROOT / "sessions",
            )
            progress(0, 0, tr("Processing the WAVs"))
            self._run_pysg(["audio", str(raw_dir), str(output)], log, progress, process_tree_changed)
            if has_scanned_effects(track_file):
                progress(0, 0, tr("Grouping the sound effects"))
                self._run_pysg(["sfx-groups", str(output), "--tracks", str(track_file)], log, progress,
                               process_tree_changed)
            return None

        self._start_job(tr("Audio extraction of {setname}").format(setname=game), operation, result_view="audio")

    def _confirm_disk_space(self, title: str, needed: int) -> bool:
        """True if the job fits on the sessions drive, or the user chooses to start it anyway."""
        try:
            message = disk_space.shortage(ROOT / "sessions", needed)
        except OSError:
            return True
        if message is None:
            return True
        answer = QMessageBox.question(
            self,
            title,
            message + "\n" + tr("If the space runs out the capture stops by itself and keeps what it saved. "
                                 "Start anyway?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _confirm_power(self, title: str) -> bool:
        """Before a long job on a laptop running on battery (or with battery saver on): Windows slows the processor
        down and MAME can run ten times slower. A warning the user can turn off ("Do not show again"); the log always
        notes it, and the status bar says it while the job runs."""
        state = power.power_state()
        if not power.slowed(state):
            return True
        message = power_message(state)
        self._log(message)
        if self.settings.value("power_warning_hidden", False, type=bool):
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(message + "\n\n" + tr("Plug in the charger for full speed: the job speeds up by itself, even "
                                            "after it has started."))
        hide = QCheckBox(tr("Do not show again"))
        box.setCheckBox(hide)
        start = box.addButton(tr("Continue"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(start)
        box.exec()
        if hide.isChecked():
            self.settings.setValue("power_warning_hidden", True)
        return box.clickedButton() is start

    @classmethod
    def _pack_session(
        cls,
        session_path: Path,
        log: Callable[[str], None],
        progress: ProgressCallback | None,
        process_tree_changed: ProcessTreeCallback | None,
    ) -> None:
        """Compress a new capture (session format v2: a few % of the raw size), in the pysg child process."""
        cls._run_pysg(["pack-session", str(session_path)], log, progress, process_tree_changed)

    @staticmethod
    def _run_pysg(
        arguments: list[str],
        log: Callable[[str], None],
        progress: ProgressCallback | None = None,
        process_tree_changed: ProcessTreeCallback | None = None,
    ) -> None:
        """Run `python -m pysg <arguments>` in a separate process.

        In-process (a QThread) the CPU-bound extraction held Python's GIL and the window froze for seconds when
        the user clicked around during a long run; a child process keeps the interface responsive and can be
        cancelled (its process tree is closed)."""
        from .progress import parse_progress

        def emit(line: str) -> None:
            # "@progress done total label" lines drive the progress bar instead of the log
            parsed = parse_progress(line)
            if parsed is None:
                log(line)
            elif progress is not None:
                progress(*parsed)

        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        output: list[str] = []
        try:
            run_process(pysg_command(arguments), ROOT, emit, process_tree_changed=process_tree_changed,
                        output_lines=output, env=env)
        except RuntimeError as exc:
            # the child's own message (SystemExit text or the last traceback line) is more useful than the code
            details = [line for line in output if line.strip() and parse_progress(line) is None]
            raise RuntimeError(details[-1] if details else str(exc)) from exc

    def _start_job(
        self,
        title: str,
        operation: Operation,
        cancellable: bool = True,
        result_view: str | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        """result_view: the result tab shown when the job completes (e.g. "sprites" after the sheets); on_cancel: run
        after a cancelled job has stopped (its processes closed), to remove what it left half made."""
        if self.worker is not None:
            return
        self._job_cleanup = on_cancel
        self._job_result_view = result_view
        self._save_settings()
        self._job_title = title
        self._job_cancellable = cancellable
        self._job_started = time.monotonic()
        self._job_label = ""
        self._job_phase = None
        self._power_checked = None
        self._job_was_slowed = self._power_slowed(self._job_started)
        self._log(tr("Start: {title}").format(title=title))
        set_status_state(self.statusBar(), "busy")
        self.statusBar().showMessage(title)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        worker = JobThread(operation)
        self.worker = worker
        self._job_clock.start()
        self._set_actions_enabled(False)
        worker.log_line.connect(self._log)
        worker.progress.connect(self._job_progress)
        worker.completed.connect(self._job_completed)
        worker.failed.connect(self._job_failed)
        worker.finished.connect(self._job_finished)
        worker.start()
        self.taskbar.update(0, 0)

    def _job_progress(self, completed: int, total: int, label: str) -> None:
        """Progress of the running job: a phase is (label, total); the estimated end uses the rate of the
        current phase (a long command reports several phases, e.g. scenery layers then sprite analysis)."""
        now = time.monotonic()
        self._job_label = label
        if total <= 0:
            self._job_phase = None
            self.progress.setRange(0, 0)
        else:
            completed = min(max(completed, 0), total)
            phase = (label.split(" · ")[0], total)     # "Audio tracks · <track>": one phase for all tracks
            if phase != self._job_phase:
                self._job_phase = phase
                self._phase_started = now
                self._phase_start_done = completed
            self._phase_done = completed
            self.progress.setRange(0, total)
            self.progress.setValue(completed)
        if self.active_animation_source is not None:
            shown = f"{100 * completed // total}%" if total > 0 else ""
            if shown != self.active_animation_progress:
                self.active_animation_progress = shown
                self._update_animation_row()
        self._update_job_status()

    def _update_animation_row(self) -> None:
        """The row of the session animations are being taken from: "In progress · NN%" in the Animations column."""
        for item in self._session_items():
            if Path(item.data(0, Qt.ItemDataRole.UserRole)) == self.active_animation_source:
                self._update_session_item(item, self.active_animation_source)

    @staticmethod
    def _format_duration(seconds: float) -> str:
        seconds = max(0, int(round(seconds)))
        hours, rest = divmod(seconds, 3600)
        minutes, seconds = divmod(rest, 60)
        return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"

    def job_status_text(self, now: float | None = None) -> str:
        """'<label> · done/total (p%) · elapsed m:ss · phase ends in m:ss' for the status bar."""
        now = time.monotonic() if now is None else now
        parts = [self._job_label or getattr(self, "_job_title", "")]
        if self._job_phase is not None:
            total = self._job_phase[1]
            done = self._phase_done
            parts.append(f"{done}/{total} ({done * 100 // total}%)")
        parts.append(tr("elapsed {time}").format(time=self._format_duration(now - self._job_started)))
        if self._power_slowed(now):
            parts.append(tr("on battery: slower"))
        if self._job_phase is not None:
            advanced = self._phase_done - self._phase_start_done
            phase_elapsed = now - self._phase_started
            if advanced > 0 and phase_elapsed >= 2:
                remaining = (self._job_phase[1] - self._phase_done) * phase_elapsed / advanced
                parts.append(tr("phase ends in {time}").format(time=self._format_duration(remaining)))
        return " · ".join(part for part in parts if part)

    def _power_slowed(self, now: float) -> bool:
        """Whether the PC runs on battery (or battery saver), asked of Windows at most every POWER_CHECK_SECONDS."""
        checked = getattr(self, "_power_checked", None)
        if checked is None or now - checked >= POWER_CHECK_SECONDS:
            self._power_checked = now
            self._power_is_slowed = power.slowed(power.power_state())
        return bool(getattr(self, "_power_is_slowed", False))

    def _update_job_status(self) -> None:
        if self.worker is None:
            return
        # the text goes only in the status bar message: the Windows 11 style draws a progress bar's own text beside
        # the bar, so the same line appeared twice
        self.statusBar().showMessage(self.job_status_text())
        now = time.monotonic()
        self.notices.job_running(self._job_title, now - self._job_started)
        slowed = self._power_slowed(now)
        if slowed and not self._job_was_slowed:
            self.notices.notify(tr("The job has slowed down"), power_message(power.power_state()), warning=True)
        self._job_was_slowed = slowed
        self.taskbar.update(self.progress.value(), self.progress.maximum(), slowed)

    def _notify_job_end(self, heading: str, text: str, failed: bool = False) -> None:
        """For a long job, a Windows notification when the app is in the background. Windows 11 paints a taskbar
        button that asks for attention red: that is for failures, and for successes only where the notification that
        should tell about them is turned off or not available."""
        seconds = time.monotonic() - self._job_started
        notified = self.notices.job_ended(heading, text, seconds, failed)
        expected = seconds >= desktop_notices.LONG_JOB_SECONDS \
            or not desktop_notices.notifications_enabled(self.settings)
        if failed or (expected and not notified):
            QApplication.alert(self)

    def _job_completed(self, result: object) -> None:
        self._log(tr("Task completed."))
        set_status_state(self.statusBar(), "")
        self.statusBar().showMessage(tr("Completed: {title}").format(title=getattr(self, '_job_title', '')))
        elapsed = self._format_duration(time.monotonic() - self._job_started)
        self._notify_job_end(tr("Task completed"), f"{self._job_title} · {elapsed}")
        self._results_loaded_for.clear()   # new audio or sheets may exist: reload the tabs when shown
        view = getattr(self, "_job_result_view", None)
        if view in self._view_widgets:
            self.result_tabs.setCurrentWidget(self._view_widgets[view])   # its tab loads the new results
        self._refresh_results()
        if isinstance(result, dict) and result.get("kind") == "hardware_analysis":
            game = result.get("setname")
            analysis = result.get("analysis")
            if not isinstance(game, str) or not isinstance(analysis, dict):
                QMessageBox.critical(
                    self,
                    tr("Hardware analysis"),
                    tr("The result of the hardware analysis is not valid."),
                )
            elif game not in self.profile_drafts:
                QMessageBox.critical(
                    self,
                    tr("Hardware analysis"),
                    tr("No draft found for the set {setname}.").format(setname=game),
                )
            else:
                updated_drafts = {
                    **self.profile_drafts,
                    game: {**self.profile_drafts[game], "hardware_analysis": analysis},
                }
                try:
                    save_profile_drafts(PROFILE_DRAFTS_FILE, updated_drafts)
                except OSError as exc:
                    QMessageBox.critical(self, tr("Saving the analysis"), str(exc))
                else:
                    self.profile_drafts = updated_drafts
                    self._log(tr("Hardware analysis saved for {setname}.").format(setname=game))
        self.active_graphics_sessions.clear()
        if isinstance(result, dict) and result.get("kind") == "animation_track":
            self._open_track_dialog(Path(result["track"]))
        if isinstance(result, str):
            self._populate_sessions(select_name=result)
        elif self.pending_session:
            self._populate_sessions(select_name=self.pending_session)
        self.pending_session = None
        self._refresh_session_items()
        self._update_game_controls()

    def _job_failed(self, message: str) -> None:
        self._log(tr("ERROR: {message}").format(message=message))
        set_status_state(self.statusBar(), "error")
        self.statusBar().showMessage(tr("Task failed"))
        self.pending_session = None
        self.active_graphics_sessions.clear()
        self._refresh_session_items()
        self.taskbar.fail()
        self._notify_job_end(tr("Task failed"), f"{self._job_title}\n{message}", failed=True)
        self.set_bottom_panel_visible(True)
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        QMessageBox.critical(self, tr("Task failed"), message)

    def _job_finished(self) -> None:
        self.stop_preview()
        if self.active_animation_source is not None:
            source, self.active_animation_source = self.active_animation_source, None
            self.active_animation_stretch, self.active_animation_progress = None, ""
            for item in self._session_items():
                if Path(item.data(0, Qt.ItemDataRole.UserRole)) == source:
                    self._update_session_item(item, source)
        worker = self.worker
        cleanup, self._job_cleanup = getattr(self, "_job_cleanup", None), None
        if worker is not None and worker.cancel_requested.is_set() and cleanup is not None:
            cleanup()
        if worker is not None and worker.cancel_requested.is_set() and not self._close_requested:
            self._log(tr("Task cancelled."))
            set_status_state(self.statusBar(), "")
            self.statusBar().showMessage(tr("Task cancelled"))
            self.pending_session = None
            self.active_graphics_sessions.clear()
            self._populate_sessions()
        self.cancel_button.setEnabled(True)
        self._job_clock.stop()
        elapsed = time.monotonic() - getattr(self, "_job_started", time.monotonic())
        self._log(tr("Duration: {time}").format(time=self._format_duration(elapsed)))
        self.worker = None
        self.notices.job_closed()
        self.taskbar.job_closed()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        self._set_actions_enabled(True)
        if self._close_requested:
            self._close_requested = False
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event: QCloseEvent) -> None:
        worker = self.worker
        if worker is not None and worker.isRunning():
            event.ignore()
            if not self._close_requested:
                self._close_requested = True
                self.statusBar().showMessage(tr("Stopping the running task…"))
                try:
                    worker.cancel()
                except OSError as exc:
                    self._close_requested = False
                    self._log(tr("Cannot stop the MAME processes: {error}").format(error=exc))
                    QMessageBox.critical(self, tr("Closing failed"), str(exc))
            return
        self.notices.hide()
        event.accept()

    def _log(self, message: str) -> None:
        self.log.append(message)

    def open_output(self) -> None:
        try:
            path = self._output_directory()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Output folder"), str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


# From the sources: the registry key used so far. Portable build: settings.ini in the data folder, so the settings
# travel with the data and survive an update (the program folder is replaced).
SETTINGS_SCOPE = ((str(paths.SETTINGS_FILE), QSettings.Format.IniFormat) if paths.FROZEN
                  else ("MameSpriteExtractor", "MameSpriteExtractor"))


def install_language(app: QApplication) -> str:
    """Language from the settings ("" = the Windows display language) for our texts (gettext) and for Qt's own
    (standard buttons and dialogs: qtbase_<lang>.qm shipped with PySide6)."""
    from PySide6.QtCore import QLibraryInfo, QTranslator

    from . import i18n

    chosen = str(QSettings(*SETTINGS_SCOPE).value("language", "") or "")
    language = i18n.setup(chosen or None)
    translator = QTranslator(app)
    if translator.load(f"qtbase_{language}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app._sg_translator = translator           # kept alive with the application
    return language


def main() -> None:
    if paths.FROZEN:
        paths.ensure_data_dir()
    if sys.platform == "win32":
        # own taskbar identity: from the sources Windows would group the window under Python and show its icon;
        # the notifications show this identity as the name of the app
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())               # every window and dialog, title bar and taskbar
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    install_language(app)
    apply_theme(app, QSettings(*SETTINGS_SCOPE).value("theme", ""))
    if not notice.ensure_notice_accepted(QSettings(*SETTINGS_SCOPE)):
        return                                  # the user did not accept the license notice
    try:
        window = MainWindow()
    except (OSError, ValueError, KeyError) as exc:
        QMessageBox.critical(None, tr("Startup error"), str(exc))
        return
    window.show()
    window.start_update_check()
    sys.exit(app.exec())
