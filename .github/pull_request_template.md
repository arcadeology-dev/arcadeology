## What this changes

<!-- A short description. Italian is welcome too. -->

## Checklist

- [ ] Tests pass: `.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"`
- [ ] New interface texts are in English in the code, with the Italian translation (`python -m pysg.i18n_tools check`)
- [ ] No ROMs, no material extracted from games (sprites, sheets, screenshots, audio) and no personal paths
- [ ] Game profiles are data only (no `cheats.lua` / `sound.ps1`): `pysg check-game <set> --community` passes

The first time you contribute, the CLA bot asks you to accept the [Contributor License Agreement](https://github.com/arcadeology-dev/arcadeology/blob/main/CLA.md) with a
comment.
