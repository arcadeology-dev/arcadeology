"""Imported first by every test module: a fixed, self-contained environment for the tests.

- Interface language: Italian (the tests check the Italian texts, whatever the Windows language).
- Game profiles: tests/fixtures/games/<set>/ (shareable format, data only) instead of the user's local/ folder, so
  the suite gives the same result on a fresh clone of the repository and on the author's machine.
- Settings: a separate QSettings key (TEST_SCOPE), cleared at the end: the tests never touch the user's settings.
"""
import atexit
from pathlib import Path

from pysg import game_data, i18n

FIXTURES = Path(__file__).resolve().parent / "fixtures"

i18n.setup("it")
game_data.ROOT = FIXTURES          # game_layers(): FIXTURES/games (community), FIXTURES/local (absent)
game_data.DATA_ROOT = FIXTURES

from PySide6.QtCore import QSettings  # noqa: E402

from pysg import app, orientation, power  # noqa: E402

# no MAME to ask how the monitor of a game is mounted: only what the captures say
orientation.mame_folder = lambda: FIXTURES / "no_mame"

# the tests never depend on the real power supply: on battery the app asks before every long job (a modal dialog)
power.real_power_state = power.power_state
power.power_state = lambda: power.PowerState(on_battery=False, saver=False)

TEST_SCOPE = ("ArcadeologyTests", "ArcadeologyTests")
app.SETTINGS_SCOPE = TEST_SCOPE
QSettings(*TEST_SCOPE).clear()
atexit.register(lambda: QSettings(*TEST_SCOPE).clear())
