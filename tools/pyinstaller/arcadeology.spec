# PyInstaller recipe of the portable build. Run by tools/build_release.py --exe, never by hand:
#   SG_STAGE  = the checked source package (dist/Arcadeology-<v>), the only source of data files
#   SG_ICON   = the .ico of the executables
#
# Result (dist/pyinstaller/Arcadeology):
#   Arcadeology.exe       the app (no console)
#   arcadeology-cli.exe   the pysg engine (console; the app runs it hidden as a child process)
#   app/                  Python, Qt and our program files (pysg/paths.py: APP_DIR)
import os
from pathlib import Path

stage = Path(os.environ["SG_STAGE"])
icon = os.environ.get("SG_ICON") or None
here = Path(SPECPATH)

# Program files next to the code: the PowerShell scripts find mame_probe/, mame_plugin/ and games/ beside them.
datas = []
for name in ("families", "games", "locale", "mame_probe", "mame_plugin"):
    for path in (stage / name).rglob("*"):
        if path.is_file():
            datas.append((str(path), str(Path(name) / path.relative_to(stage / name).parent)))
for name in ("capture.ps1", "soundtest.ps1"):
    datas.append((str(stage / name), "."))
for folder in ("icons", "texts"):           # icons of the interface, first-start notice
    for path in (stage / "pysg" / folder).glob("*"):
        datas.append((str(path), f"pysg/{folder}"))

# Qt modules the app never imports (PySide6_Addons is installed whole): kept out of the package.
excludes = ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtPdf",
            "PySide6.QtPdfWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuick3D",
            "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtLocation",
            "PySide6.QtPositioning", "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtSensors",
            "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp",
            "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
            "PySide6.QtTextToSpeech", "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtHttpServer",
            "tkinter", "unittest", "pydoc"]

common = dict(pathex=[str(stage)], excludes=excludes, noarchive=False)
gui = Analysis([str(stage / "app.py")], datas=datas, hiddenimports=["pysg.i18n_tools"], **common)
cli = Analysis([str(here / "cli_main.py")], hiddenimports=["pysg.i18n_tools"], **common)

gui_exe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name="Arcadeology", console=False,
              icon=icon, contents_directory="app", upx=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="arcadeology-cli", console=True,
              icon=icon, contents_directory="app", upx=False)

COLLECT(gui_exe, gui.binaries, gui.datas, cli_exe, cli.binaries, cli.datas, name="Arcadeology", upx=False)
