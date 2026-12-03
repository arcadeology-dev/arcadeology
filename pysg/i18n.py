"""Interface language (gettext). Texts in the code are English; translations live in
locale/<lang>/LC_MESSAGES/arcadeology.po (compiled to .mo by `python -m pysg.i18n_tools compile`, or automatically
when the .po is newer).

Use `tr("text {name}").format(name=...)` for messages, `ntr("1 track", "{n} tracks", n).format(n=n)` for plurals,
and `N_("text")` to mark texts defined before the language is chosen (module constants): translate them where
they are shown, with `tr(CONSTANT)`. `tr` and not `_`: `_` is a throwaway variable name all over this code.

Language: setup(language) in the app (setting "Lingua" / "Language", default: the Windows display language); child
processes (pysg, PowerShell scripts) inherit it through the SG_LANG environment variable.
"""
from __future__ import annotations

import gettext
import locale
import os
from pathlib import Path

DOMAIN = "arcadeology"
LOCALE_DIR = Path(__file__).resolve().parent.parent / "locale"
SOURCE_LANGUAGE = "en"
LANGUAGES = {"en": "English", "it": "Italiano"}      # code -> name shown in the settings (in its own language)
ENV = "SG_LANG"

_translation: gettext.NullTranslations = gettext.NullTranslations()
_language = SOURCE_LANGUAGE


def system_language() -> str:
    """The Windows display language if a translation exists for it, else English."""
    code = ""
    try:
        import ctypes

        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        code = locale.windows_locale.get(lcid, "")
    except (AttributeError, OSError):
        code = (locale.getlocale()[0] or "")
    code = code.split("_")[0].lower()
    return code if code in LANGUAGES else SOURCE_LANGUAGE


def available_languages() -> dict[str, str]:
    """Languages with a translation file (plus English, the language of the code)."""
    found = {SOURCE_LANGUAGE: LANGUAGES[SOURCE_LANGUAGE]}
    for code, name in LANGUAGES.items():
        if (LOCALE_DIR / code / "LC_MESSAGES" / f"{DOMAIN}.po").is_file():
            found[code] = name
    return found


def _compiled(language: str) -> None:
    """Compile the .po when its .mo is missing or older (a translator edited it)."""
    folder = LOCALE_DIR / language / "LC_MESSAGES"
    po, mo = folder / f"{DOMAIN}.po", folder / f"{DOMAIN}.mo"
    if po.is_file() and (not mo.is_file() or mo.stat().st_mtime < po.stat().st_mtime):
        from .i18n_tools import compile_po

        try:
            compile_po(po, mo)
        except OSError:
            pass                     # read-only installation: use the shipped .mo


def setup(language: str | None = None) -> str:
    """Choose the language (None: SG_LANG, else the system language); returns the code in use."""
    global _translation, _language
    language = (language or os.environ.get(ENV) or system_language()).lower()
    if language not in LANGUAGES:
        language = SOURCE_LANGUAGE
    if language != SOURCE_LANGUAGE:
        _compiled(language)
    _translation = gettext.translation(DOMAIN, LOCALE_DIR, languages=[language], fallback=True)
    _language = language
    os.environ[ENV] = language       # child processes speak the same language
    return language


def current_language() -> str:
    return _language


def tr(message: str) -> str:
    return _translation.gettext(message)


def ntr(singular: str, plural: str, count: int) -> str:
    return _translation.ngettext(singular, plural, count)


def N_(message: str) -> str:
    """Marks a text for translation without translating it now (see the module docstring)."""
    return message


setup()      # CLI and tests: SG_LANG or the system language; the app calls setup() again with its setting
