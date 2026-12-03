# Translations

The texts of the application are written in English in the code and translated with gettext:
`locale/<language>/LC_MESSAGES/arcadeology.po` (Italian: `it`). `locale/arcadeology.pot` is the template with every
text to translate.

## Adding a language

1. Copy `arcadeology.pot` to `locale/<code>/LC_MESSAGES/arcadeology.po` (e.g. `es` for Spanish) and set
   `Language: <code>` and the right `Plural-Forms` in the header.
2. Translate it with any .po editor (Poedit, Weblate, Crowdin...) or a text editor. Keep the placeholders in braces
   unchanged: `{setname}`, `{n}`, `{path}`...
3. Add the code and its name to `LANGUAGES` in `pysg/i18n.py` (e.g. `"es": "Español"`).
4. `python -m pysg.i18n_tools compile`, then choose the language in Settings → Language and restart the app.

The app also compiles a `.po` by itself when it is newer than its `.mo`.

## After changing texts in the code

    python -m pysg.i18n_tools update     # new texts into the .pot and every .po (empty translations)
    python -m pysg.i18n_tools check      # lists what is still untranslated
    python -m pysg.i18n_tools compile

The test suite fails while a text of the code has no Italian translation (`tests/test_i18n.py`).
