# Contributing to Arcadeology

*Versione italiana più sotto.*

Contributions are welcome: code, game profiles, translations, documentation and bug reports.

## Before your first contribution: the CLA

Every code, profile or translation contribution needs the **Contributor License Agreement** ([CLA.md](CLA.md)):
you keep the ownership of your work and allow the maintainer to distribute it under the project license and under
other licenses, commercial ones included. Accept it once, by writing in a comment of your first pull request:

    I have read the CLA Document and I hereby sign the CLA

Bug reports and ideas (issues) do not need the CLA.

## What you can contribute

- **Game profiles**: a folder `games/<set>/` with data only (profile, cheats.txt, notes). Guide:
  [games/README.en.md](games/README.en.md). Check it with `python -m pysg check-game games/<set>` before sending it.
- **Translations**: a `.po` file per language. Guide: [locale/README.md](locale/README.md).
- **Code**: new machine families, decoders, fixes. Keep the rules of the project:
  - texts shown to the user go through `tr()` (see `pysg/i18n.py`) and get their Italian translation
    (`python -m pysg.i18n_tools update`);
  - code adapted from MAME: say which file, and add a line to `THIRD_PARTY_NOTICES.md` after checking that the
    MAME file's license allows it;
  - run the tests: `python -m unittest discover -s tests`.

## What must never be submitted

ROMs, anything extracted from the games (sprites, sheets, audio), capture sessions, track names copied from
third-party lists, or any material you do not have the right to share.

## License of contributions

The project is distributed under the PolyForm Noncommercial License 1.0.0 ([LICENSE](LICENSE)): free for personal,
study, hobby and non-profit use; commercial use needs a separate license ([COMMERCIAL.md](COMMERCIAL.md)).

---

# Contribuire ad Arcadeology

I contributi sono benvenuti: codice, profili di gioco, traduzioni, documentazione e segnalazioni di errori.

- **Prima del primo contributo** accetta il CLA ([CLA.md](CLA.md), riassunto in italiano in fondo) scrivendo nel
  commento della tua prima proposta di modifica: `I have read the CLA Document and I hereby sign the CLA`.
  Le semplici segnalazioni (issue) non lo richiedono.
- **Profili di gioco**: una cartella `games/<set>/` con soli dati; guida in [games/README.md](games/README.md);
  controllo con `python -m pysg check-game games/<set>`.
- **Traduzioni**: un file `.po` per lingua; guida in [locale/README.md](locale/README.md).
- **Codice**: testi per l'utente con `tr()` e traduzione italiana; codice preso da MAME dichiarato in
  `THIRD_PARTY_NOTICES.md`; test con `python -m unittest discover -s tests`.
- **Mai inviare** ROM, materiale estratto dai giochi, sessioni di cattura, nomi di brani copiati da liste di terzi.
