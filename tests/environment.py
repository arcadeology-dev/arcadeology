"""Imported first by every test module: a fixed, self-contained environment for the tests.

- Interface language: Italian (the tests check the Italian texts, whatever the Windows language).
- Game profiles: tests/fixtures/games/<set>/ (shareable format, data only) instead of the user's local/ folder, so
  the suite gives the same result on a fresh clone of the repository and on the author's machine.
"""
from pathlib import Path

from pysg import game_data, i18n

FIXTURES = Path(__file__).resolve().parent / "fixtures"

i18n.setup("it")
game_data.ROOT = FIXTURES          # game_layers(): FIXTURES/games (community), FIXTURES/local (absent)
