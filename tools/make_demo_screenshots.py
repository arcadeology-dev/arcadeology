"""Screenshots of the real Arcadeology window for the website, with demo data only.

The app is opened with a throw-away environment: empty ROM zips (only their names are read), the game profiles of
tests/fixtures, demo sessions (manifest + tour log, no captured data), a separate settings key (the user's settings
are never read or written) and invented sizes/results. Nothing extracted from a game appears: the Sprites and Audio
tabs are never shown.

    .venv\\Scripts\\python.exe tools\\make_demo_screenshots.py --lang en --out docs\\img
    .venv\\Scripts\\python.exe tools\\make_demo_screenshots.py --lang it --out docs\\img\\it
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEMO_SCOPE = ("ArcadeologyDemo", "ArcadeologyDemo")
SELECTED = "gigawing"
# ROM sets in the demo folder: three with a profile (tests/fixtures), drafts, and sets without a profile
ROM_SETS = ["19xx", "gigawing", "mslug", "ddtod", "kof98", "mslug2", "progear", "1942", "bublbobl", "dkong",
            "galaga", "gng", "outrun", "pacman", "sf2", "spf2t", "twinbee"]
DRAFTS = [
    {"setname": "ddtod", "title": "Dungeons & Dragons: Tower of Doom (Europe 940412)", "rom_status": "verified",
     "hardware_analysis": {"status": "completed", "machine": {"sourcefile": "capcom/cps2.cpp"},
                           "candidates": [{"id": "capcom_cps2", "name": "Capcom CPS-2"}],
                           "inventory": {"regions": 6, "shares": 9, "devices": 10}}},
    {"setname": "kof98", "title": "The King of Fighters '98 - The Slugfest", "rom_status": "verified"},
    {"setname": "mslug2", "title": "Metal Slug 2 - Super Vehicle-001/II", "rom_status": "verified"},
    {"setname": "progear", "title": "Progear (USA 010117)", "rom_status": "verified"},
]
# demo sessions of the selected game: (name, kind of capture, frames, size in bytes, levels reached)
SESSIONS = [
    ("gigawing_tour_sinnosuke", 121_600, 1_180_000_000, [8, 1, 2, 3, 4, 5, 6, 7]),
    ("gigawing_tour_ruby", 118_900, 1_150_000_000, [8, 1, 2, 3, 4, 5, 6, 7]),
    ("gigawing_tour_isha", 124_300, 1_210_000_000, [8, 1, 2, 3, 4, 5, 6, 7]),
    ("gigawing_tour_stuck", 129_850, 1_260_000_000, [8, 1, 2, 3, 4, 5, 6, 7]),
    ("gigawing_capture_20261130_211355", 12_000, 196_000_000, []),
]


def make_environment(work: Path) -> Path:
    demo = work / "demo"
    if demo.exists():
        shutil.rmtree(demo)
    roms = demo / "MAME" / "roms"
    roms.mkdir(parents=True)
    (demo / "MAME" / "mame.exe").write_bytes(b"")
    for setname in ROM_SETS:
        zipfile.ZipFile(roms / f"{setname}.zip", "w").close()
    (demo / "output").mkdir()
    (demo / "profile_drafts.json").write_text(json.dumps(DRAFTS, indent=2), encoding="utf-8")
    now = time.time()
    for order, (name, frames, _size, levels) in enumerate(SESSIONS):
        session = demo / "sessions" / name
        session.mkdir(parents=True)
        manifest = session / "manifest.json"
        manifest.write_text(json.dumps({"schema": 1, "setname": SELECTED, "frames": frames}), encoding="utf-8")
        stamp = now - 86400 * 2 - order * 5400
        os.utime(manifest, (stamp, stamp))
        if levels:
            (session / "tour_log.txt").write_text(
                "".join(f"level value {level - 1} (level {level}) at frame {1000 + 9000 * i}\n"
                        for i, level in enumerate(levels)), encoding="utf-8")
    return demo


def delete_demo_settings() -> None:
    try:
        import winreg
    except ImportError:
        return
    for key in ("Software\\ArcadeologyDemo\\ArcadeologyDemo", "Software\\ArcadeologyDemo"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except OSError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lang", default="en", help="interface language (en, it)")
    parser.add_argument("--out", type=Path, required=True, help="folder for the PNG files")
    parser.add_argument("--scale", type=float, default=1.25, help="Qt scale factor (1.25: 1600 px wide images)")
    parser.add_argument("--theme", default="dark", help="app theme (dark, light)")
    args = parser.parse_args()
    os.environ["QT_SCALE_FACTOR"] = str(args.scale)

    from pysg import game_data, i18n

    i18n.setup(args.lang)
    game_data.ROOT = ROOT / "tests" / "fixtures"       # shareable demo profiles of 19xx, gigawing, mslug
    game_data.DATA_ROOT = game_data.ROOT

    from PySide6.QtCore import QRect, QSettings, Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication

    from pysg import app as appmod
    from pysg.i18n import tr

    work = Path(tempfile.mkdtemp(prefix="arcadeology_demo_"))
    demo = make_environment(work)
    appmod.ROOT = demo                                   # sessions\ of the demo
    appmod.PROFILE_DRAFTS_FILE = demo / "profile_drafts.json"
    appmod.SETTINGS_SCOPE = DEMO_SCOPE                   # never the user's settings
    sizes = {name: size for name, _frames, size, _levels in SESSIONS}
    appmod.directory_size = lambda path: sizes.get(path.name, 0)
    summary = "; ".join([
        tr("Sprites: {patterns} patterns ({variants} with variants)").format(patterns="7,109", variants="2,735")
        + ", " + tr("ROM tiles seen {observed}/{nonempty} ({percent}%)").format(
            observed="38,958", nonempty="105,930", percent="36.8")
        + ", " + tr("sheets per level {first}-{last}").format(first=1, last=8),
        tr("Scene: {percent}% over {shots} screenshots").format(percent="99.94", shots="1,676"),
    ])

    def demo_graphics_status(path, _graphics, _output):
        return {"status": "completed", "summary": summary} if "_tour_" in path.name else {"status": "never"}

    appmod.load_graphics_status = demo_graphics_status

    settings = QSettings(*DEMO_SCOPE)
    settings.setValue("mame_path", str(demo / "MAME"))
    settings.setValue("rom_path", str(demo / "MAME" / "roms"))
    settings.setValue("output_path", str(demo / "output"))
    settings.setValue("m1_path", str(demo / "BridgeM1"))
    settings.setValue("language", args.lang)
    settings.setValue("theme", args.theme)
    settings.sync()

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(appmod.APP_NAME)
    appmod.install_language(qt_app)                    # also Qt's own buttons (qtbase_<lang>.qm), as the app
    appmod.apply_theme(qt_app, args.theme)
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        window = appmod.MainWindow()
        window.show()

        def settle() -> None:
            if not window.settings_dialog.isVisible():
                window.games.setFocus()
            for _ in range(5):
                qt_app.processEvents()
                time.sleep(0.05)

        def select_game(setname: str) -> None:
            for index in range(window.games.count()):
                item = window.games.item(index)
                if item.data(Qt.ItemDataRole.UserRole) == setname:
                    window.games.setCurrentItem(item)
                    break
            settle()

        def tick_tours() -> None:
            for item in window._session_items():
                tour = "_tour_" in item.text(0)
                item.setCheckState(0, Qt.CheckState.Checked if tour else Qt.CheckState.Unchecked)
            settle()

        # 1. main window, 16:9
        window.resize(1280, 720)
        window.set_side_panel_visible(True)
        window.splitter.setSizes([330, 950])
        select_game(SELECTED)
        window.result_tabs.setCurrentIndex(0)
        tick_tours()
        window.statusBar().showMessage(ntr_found(appmod, len(ROM_SETS)))
        # the log panel open, with made-up lines (the real ones would show the temporary folders of this run)
        window.log.clear()
        window._log(appmod.ntr("Scan completed: {n} ROM set in {folder}", "Scan completed: {n} ROM sets in {folder}",
                               len(ROM_SETS)).format(n=len(ROM_SETS), folder=r"C:\Games\MAME\roms"))
        window._log(tr("Task completed."))
        window._log(tr("Duration: {time}").format(time="23:14"))
        window.set_bottom_panel_visible(True)
        window.vertical_splitter.setSizes([1000, 120])
        settle()
        window.grab().save(str(args.out / "app-main.png"))
        window.set_bottom_panel_visible(False)

        # 2. a sprite sheet generation in progress: compact window without the game list, so that the table and the
        #    whole status bar (phase, elapsed time, estimated end, Cancel) stay readable at half the page width
        window.resize(1180, 520)
        window.set_side_panel_visible(False)                # as with Ctrl+B
        settle()
        tours = [Path(item.data(0, Qt.ItemDataRole.UserRole)) for item in window._session_items()
                 if "_tour_" in item.text(0)]
        window.active_graphics_sessions = set(tours)
        window._refresh_session_items()
        window.worker = object()                       # "busy": actions disabled, Cancel shown
        window._set_actions_enabled(False)
        now = time.monotonic()
        window._job_title = tr("Graphics generation of {setname}").format(setname=SELECTED)
        window._job_label = tr("Analysis {session}: frames").format(session="gigawing_tour_isha")
        window._job_phase = (window._job_label, 24_860)
        window._phase_done, window._phase_start_done = 15_412, 0
        window._phase_started, window._job_started = now - 418, now - 1_254
        window.progress.setRange(0, 24_860)
        window.progress.setValue(15_412)
        window.progress.setVisible(True)
        window.cancel_button.setVisible(True)
        appmod.set_status_state(window.statusBar(), "busy")
        window.statusBar().showMessage(window.job_status_text(now))
        settle()
        window.grab().save(str(args.out / "app-progress.png"))
        window.worker = None
        window.active_graphics_sessions = set()
        window._refresh_session_items()
        window.progress.setVisible(False)
        window.cancel_button.setVisible(False)
        appmod.set_status_state(window.statusBar(), "")
        window._set_actions_enabled(True)
        window.resize(1280, 800)
        window.set_side_panel_visible(True)
        window.splitter.setSizes([330, 950])
        window.statusBar().showMessage(tr("Ready"))
        settle()

        # 3. Settings over the dimmed main window, 16:10 (paths shown as a typical installation)
        background = window.grab()
        for edit, text in ((window.mame_path, r"C:\Games\MAME"), (window.rom_path, r"C:\Games\MAME\roms"),
                           (window.output_path, r"C:\Games\Arcadeology\output"),
                           (window.m1_path, r"C:\Games\BridgeM1")):
            edit.blockSignals(True)
            edit.setText(text)
            edit.blockSignals(False)
        dialog = window.settings_dialog
        dialog.finished.disconnect()                    # closing it must not save or rescan
        dialog.show()
        dialog.findChild(appmod.QDialogButtonBox).setFocus()
        settle()
        panel = dialog.grab()
        dialog.hide()
        canvas = QPixmap(background.size())
        canvas.setDevicePixelRatio(background.devicePixelRatio())
        painter = QPainter(canvas)
        painter.drawPixmap(0, 0, background)
        painter.fillRect(canvas.rect(), QColor(0, 0, 0, 120))
        ratio = background.devicePixelRatio()
        width, height = panel.width() / ratio, panel.height() / ratio
        logical_w, logical_h = background.width() / ratio, background.height() / ratio
        title_h = 32
        x, y = (logical_w - width) / 2, (logical_h - height - title_h) / 2
        frame = QRect(int(x) - 1, int(y) - 1, int(width) + 2, int(height + title_h) + 2)
        painter.fillRect(frame.adjusted(6, 8, 6, 8), QColor(0, 0, 0, 90))          # soft shadow
        painter.fillRect(frame, QColor("#8a8a8a"))
        base = panel.toImage().pixelColor(4, 4)
        painter.fillRect(QRect(int(x), int(y), int(width), title_h), base)
        painter.setPen(QColor("#ffffff") if base.lightness() < 128 else QColor("#1b1b1b"))
        font = QFont("Segoe UI", 9)
        painter.setFont(font)
        painter.drawText(QRect(int(x) + 12, int(y), int(width) - 24, title_h),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, tr("Settings"))
        painter.drawText(QRect(int(x) + 12, int(y), int(width) - 24, title_h),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "✕")
        painter.drawPixmap(int(x), int(y) + title_h, panel)
        painter.end()
        margin = 40
        area = frame.adjusted(-margin, -margin, margin, margin)
        canvas.copy(QRect(*(int(v * ratio) for v in (area.x(), area.y(), area.width(), area.height())))).save(
            str(args.out / "app-settings.png"))
        window.close()
    finally:
        QSettings(*DEMO_SCOPE).clear()
        QSettings(*DEMO_SCOPE).sync()
        delete_demo_settings()
        shutil.rmtree(work, ignore_errors=True)
    for name in ("app-main.png", "app-progress.png", "app-settings.png"):
        print(args.out / name)


def ntr_found(appmod, count: int) -> str:
    from pysg.i18n import ntr

    return ntr("{n} ROM set found", "{n} ROM sets found", count).format(n=count)


if __name__ == "__main__":
    main()
