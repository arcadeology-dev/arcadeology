r"""Writes the section "The app" of the website (docs/index.html, docs/it/index.html): vignettes of the real windows
of the app, made only of HTML and CSS (classes .v-* in docs/assets/style.css), with the app's own labels in English and
Italian and its own activity bar icons (pysg/icons). Numbers come from real runs or are sample data; no material
taken from games. Run it after visible changes to the interface:

    .venv\Scripts\python.exe tools\make_site_vignettes.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pysg import __version__  # noqa: E402
DOCS = ROOT / "docs"

SEARCH_ICON = ('<svg viewBox="0 0 16 16" fill="none" stroke="#6b655e" stroke-width="1.6" aria-hidden="true">'
               '<circle cx="7" cy="7" r="5"/><path d="m11 11 3.5 3.5"/></svg>')

T = {
    "en": dict(
        tag="At a glance", h2="The app",
        intro="The real windows of Arcadeology, redrawn. Numbers come from real runs or are marked as sample data; "
              "extracted game material belongs to its owners and is never published here.",
        search="Search by name or set…", only="Only supported games and drafts", games="ROM sets",
        system="All systems (8)",
        settings_btn="Settings…",
        audio_chip="Audio: 21 tracks", supported="Supported", tour_ready="Automatic tour",
        capture="Capture", demo="Demo", game="Game", tour="Automatic tour", extract="Extract",
        gen="Generate sprite sheets", audio_btn="Extract audio",
        maps_btn="Rebuild the maps", fonts_btn="Extract the fonts",
        tabs=["Sessions", "Sprites", "Audio"], log="Log", frames="12000 frames", side_title="GAMES",
        activity=["Games (Ctrl+B)", "Sessions", "Sprites", "Audio", "Animations", "Maps", "Log (Ctrl+J)",
                  "Settings"],
        log_lines=[r"Scan completed: 17 ROM sets in C:\Games\MAME\roms", "Task completed.", "Duration: 23:14"],
        cols=["Session", "Type", "Frames", "Levels", "Graphics"],
        kind_tour="Automatic tour", kind_demo="Demo", done="Done · 99.94%", notdone="Not processed",
        del_btn="Delete selected sessions…", open_btn="Open session folder",
        status_idle="17 ROM sets found", version=f"Arcadeology {__version__}",
        cap_main="The main window, laid out like VS Code: activity bar, your ROM sets with their status, the game "
                 "card with capture and extraction, the sessions to process and the log panel.",
        p_title="Generate sprite sheets · gigawing", p_phase="Analysis gigawing_tour_isha: frames",
        p_done="15,412 / 24,860 frames (61%)", p_elapsed="Elapsed", p_end="Phase ends in",
        p_sessions="Sessions in this batch", p_cancel="Cancel",
        p_status="Analysis gigawing_tour_isha: frames · 15,412/24,860 (61%) · elapsed 20:54",
        cap_progress="Long jobs run in the background: phase, elapsed time, estimated end, and Cancel at any moment.",
        s_title="Settings", s_folders="Folders", s_mame="MAME", s_rom="ROMs", s_out="Output", s_m1="BridgeM1",
        s_browse="Browse…", s_lang="Language", s_lang_val="English ▾", s_look="Appearance", s_theme="Theme",
        s_dark="Dark", s_light="Light",
        cap_settings="Settings: where MAME, the ROM sets and the output live, interface language and theme.",
        n_title="Sprite sheets ready", n_text="arcadeology_demo: 48 objects and 2 background layers. Scene 100% "
                                             "identical to MAME on 40 screenshots.", n_btn="Open folder",
        sp_zoom="Zoom", sp_grid="Grid", sp_open="Open in the Windows viewer",
        sp_alt="Crop of the real sprite sheet of the demo cartridge: poses of the blue twin and of the traveller "
               "in a grid with hexadecimal row headers",
        cap_sprites="The Sprites tab: the published sheets (one folder per level when the game profile reads the "
                    "level), zoom, grid on or off. The sheet is the real one of our demo cartridge (CC0 art): "
                    "sheets of commercial games are never shown here.",
        d_title="The King of Fighters '98", d_sub="kof98 · neogeo/neogeo.cpp", d_draft="Draft",
        d_family="SNK Neo Geo",
        d_steps=[("ROMs verified", "MAME runs the set with the default BIOS"),
                 ("Hardware analysed", "Driver, memory regions and shares read from MAME"),
                 ("Family recognised", "The Neo Geo family profile applies")],
        d_buttons=["Analyse hardware", "Demo", "Game"],
        cap_draft="Any set MAME knows becomes a draft profile: when its machine family is supported, "
                  "the extraction works too.",
        a_folder="audio · 19xx", a_rename="Rename…",
        a_tracks=[("music_001.wav", "Loop", "1:52", False), ("music_002.wav", "Loop", "2:31", True),
                  ("music_003.wav", "Ends", "0:07", False), ("sfx_160.wav", "Effect", "0:02", False)],
        a_output="Audio output: Speakers ▾", a_note="Sample names",
        cap_audio="The Audio tab: music with its loop found and cut, sound effects, a player and the output device.",
        r_title="Sessions · gigawing", r_cols=["Session", "Size", "Animations"],
        r_rows=[("gigawing_tour_ruby", "Automatic tour", "65 MB", "amber", "In progress · 42%"),
                ("gigawing_tour_isha", "Automatic tour", "64 MB", "grey", "Not analysed"),
                ("gigawing_tour_ruby_stretch_14000-15200", "Animations", "125 MB", "", "Extracted")],
        cap_rows="The session row shows the extraction in progress. Sessions are stored compressed: a complete "
                 "automatic tour of Giga Wing takes about 65 MB instead of 2.4 GB.",
        x_title="Extract animations", x_from="From:", x_to="To:", x_ok="Extract", x_cancel="Cancel",
        x_summary="Length 1:00 (3,600 frames) · about 250 MB · wait about 1 min 45 s: capture 1 min 10 s (the game "
                  "is played again up to the end of the stretch), animations 35 s",
        cap_stretch="Extract animations: pick a stretch of a recorded game or of an automatic tour on its timeline. "
                    "The app tells the expected wait and how long a stretch the free memory allows.",
        an_tabs=["Sessions", "Sprites", "Audio", "Animations", "Maps"], an_only="Only reliable",
        an_session="mslug_play_stretch_5000-8600",
        an_kinds=[("Cycles", [("cycle_001 · 4 poses", True), ("cycle_002 · 6 poses", True),
                              ("cycle_003 · 3 poses", False)]),
                  ("Actions", [("jump · 5 poses", True)]), ("Part cycles", []), ("One-shot animations", []),
                  ("My animations", [])],
        an_reliable="Reliable", an_check="To check", an_buttons=["Identify animation…", "Export GIF…", "Rename…",
                                                                  "Delete"],
        an_pose="Pose 2/4 · 6 frames (100 ms)", an_pause="Pause", an_speed="Speed",
        an_reason="Reliable: no reason for doubt found.",
        an_alt="Original pixel-art robot walking in four poses (not taken from a game)",
        cap_animations="The Animations tab: cycles, actions and one-shot animations found in the stretch, each marked "
                       "reliable or to check, played with the game's own timing. Identify animation follows an object "
                       "you click; GIF export, rename and delete. The robot is original art.",
        m_layers="Layers", m_boxes=["Main layer (scroll 3)", "Background (scroll 2)", "Background (scroll 1)"],
        m_tree=[("root", "▾ attract"), ("kind", "▾ Zone 1 · 2288x224"), ("leaf sel", "All layers (mosaic)"),
                ("leaf", "Main layer (scroll 3)"), ("leaf", "Background (scroll 2)"),
                ("leaf", "Background (scroll 1)")],
        m_alt="Part of the real map of the demo cartridge: sky with clouds, mountains, grass and a tree",
        cap_maps="The Maps tab: one zone for every stretch that scrolls, an overview whose layers can be switched on "
                 "and off, and one picture per layer. The map is the real one of our demo cartridge (CC0 art).",
    ),
    "it": dict(
        tag="In breve", h2="L'applicazione",
        intro="Le vere finestre di Arcadeology, ridisegnate. I numeri vengono da esecuzioni reali o sono indicati "
              "come dati di esempio; il materiale estratto dai giochi appartiene ai rispettivi titolari e qui non "
              "viene mai pubblicato.",
        search="Cerca per nome o set…", only="Solo giochi supportati e bozze", games="Set ROM",
        system="Tutti i sistemi (8)",
        settings_btn="Impostazioni…",
        audio_chip="Audio: 21 brani", supported="Supportato", tour_ready="Giro automatico",
        capture="Cattura", demo="Demo", game="Partita", tour="Giro automatico", extract="Estrai",
        gen="Genera sprite sheet", audio_btn="Estrai audio",
        maps_btn="Ricostruisci le mappe", fonts_btn="Estrai i font",
        tabs=["Sessioni", "Sprite", "Audio"], log="Registro", frames="12000 frame", side_title="GIOCHI",
        activity=["Giochi (Ctrl+B)", "Sessioni", "Sprite", "Audio", "Animazioni", "Mappe", "Registro (Ctrl+J)",
                  "Impostazioni"],
        log_lines=[r"Scansione completata: 17 set ROM in C:\Games\MAME\roms", "Attività completata.", "Durata: 23:14"],
        cols=["Sessione", "Tipo", "Frame", "Livelli", "Grafica"],
        kind_tour="Giro automatico", kind_demo="Demo", done="Fatto · 99,94%", notdone="Non elaborata",
        del_btn="Elimina sessioni selezionate…", open_btn="Apri cartella sessione",
        status_idle="17 set ROM trovati", version=f"Arcadeology {__version__}",
        cap_main="La finestra principale, disposta come VS Code: barra delle attività, i tuoi set ROM con il loro "
                 "stato, la scheda del gioco con cattura ed estrazione, le sessioni da elaborare e il pannello del "
                 "registro.",
        p_title="Genera sprite sheet · gigawing", p_phase="Analisi gigawing_tour_isha: frame",
        p_done="15.412 / 24.860 frame (61%)", p_elapsed="Trascorso", p_end="Fine fase tra",
        p_sessions="Sessioni di questo lotto", p_cancel="Annulla",
        p_status="Analisi gigawing_tour_isha: frame · 15.412/24.860 (61%) · trascorso 20:54",
        cap_progress="I lavori lunghi girano in background: fase, tempo trascorso, fine stimata e Annulla in "
                     "qualsiasi momento.",
        s_title="Impostazioni", s_folders="Cartelle", s_mame="MAME", s_rom="ROM", s_out="Output", s_m1="BridgeM1",
        s_browse="Sfoglia…", s_lang="Lingua", s_lang_val="Italiano ▾", s_look="Aspetto", s_theme="Tema",
        s_dark="Scuro", s_light="Chiaro",
        cap_settings="Impostazioni: dove stanno MAME, i set ROM e l'output, lingua dell'interfaccia e tema.",
        n_title="Sprite sheet pronti", n_text="arcadeology_demo: 48 oggetti e 2 strati di fondale. Scena identica "
                                             "a MAME al 100% su 40 schermate.", n_btn="Apri cartella",
        sp_zoom="Zoom", sp_grid="Griglia", sp_open="Apri nel visualizzatore di Windows",
        sp_alt="Ritaglio dello sprite sheet vero della cartuccia dimostrativa: pose del gemello blu e del "
               "viaggiatore in una griglia con le intestazioni esadecimali delle righe",
        cap_sprites="La scheda Sprite: gli sheet pubblicati (una cartella per livello quando il profilo del gioco "
                    "legge il livello), zoom, griglia accesa o spenta. Lo sheet è quello vero della nostra cartuccia "
                    "dimostrativa (grafica CC0): qui non si mostrano mai sheet di giochi commerciali.",
        d_title="The King of Fighters '98", d_sub="kof98 · neogeo/neogeo.cpp", d_draft="Bozza",
        d_family="SNK Neo Geo",
        d_steps=[("ROM verificate", "MAME avvia il set con il BIOS predefinito"),
                 ("Hardware analizzato", "Driver, regioni di memoria e share letti da MAME"),
                 ("Famiglia riconosciuta", "Si applica il profilo della famiglia Neo Geo")],
        d_buttons=["Analizza hardware", "Demo", "Partita"],
        cap_draft="Ogni set che MAME conosce diventa un profilo bozza: se la sua famiglia hardware è supportata, "
                  "funziona anche l'estrazione.",
        a_folder="audio · 19xx", a_rename="Rinomina…",
        a_tracks=[("music_001.wav", "Giro", "1:52", False), ("music_002.wav", "Giro", "2:31", True),
                  ("music_003.wav", "Finisce", "0:07", False), ("sfx_160.wav", "Effetto", "0:02", False)],
        a_output="Uscita audio: Altoparlanti ▾", a_note="Nomi di esempio",
        cap_audio="La scheda Audio: musiche con il giro trovato e tagliato, effetti sonori, un lettore e il "
                  "dispositivo di uscita.",
        r_title="Sessioni · gigawing", r_cols=["Sessione", "Dimensione", "Animazioni"],
        r_rows=[("gigawing_tour_ruby", "Giro automatico", "65 MB", "amber", "In corso · 42%"),
                ("gigawing_tour_isha", "Giro automatico", "64 MB", "grey", "Non analizzato"),
                ("gigawing_tour_ruby_stretch_14000-15200", "Animazioni", "125 MB", "", "Estratte")],
        cap_rows="La riga della sessione mostra l'estrazione in corso. Le sessioni sono salvate compresse: un giro "
                 "automatico completo di Giga Wing occupa circa 65 MB invece di 2,4 GB.",
        x_title="Estrai animazioni", x_from="Da:", x_to="A:", x_ok="Estrai", x_cancel="Annulla",
        x_summary="Durata 1:00 (3.600 frame) · circa 250 MB · attesa circa 1 min 45 s: cattura 1 min 10 s (il gioco "
                  "viene rigiocato fino alla fine del tratto), animazioni 35 s",
        cap_stretch="Estrai animazioni: scegli un tratto di una partita registrata o di un giro automatico sulla sua "
                    "linea del tempo. L'app indica l'attesa prevista e quanto può essere lungo il tratto con la "
                    "memoria libera.",
        an_tabs=["Sessioni", "Sprite", "Audio", "Animazioni", "Mappe"], an_only="Solo affidabili",
        an_session="mslug_play_stretch_5000-8600",
        an_kinds=[("Cicli", [("cycle_001 · 4 fotogrammi", True), ("cycle_002 · 6 fotogrammi", True),
                             ("cycle_003 · 3 fotogrammi", False)]),
                  ("Azioni", [("jump · 5 fotogrammi", True)]), ("Cicli delle parti", []),
                  ("Animazioni singole", []), ("Le mie animazioni", [])],
        an_reliable="Affidabile", an_check="Da verificare",
        an_buttons=["Identifica animazione…", "Esporta GIF…", "Rinomina…", "Elimina"],
        an_pose="Fotogramma 2/4 · 6 frame (100 ms)", an_pause="Pausa", an_speed="Velocità",
        an_reason="Affidabile: nessun motivo di dubbio trovato.",
        an_alt="Robot originale in pixel art che cammina in quattro pose (non preso da un gioco)",
        cap_animations="La scheda Animazioni: cicli, azioni e animazioni singole trovati nel tratto, ognuno segnato "
                       "come affidabile o da verificare, riprodotti con i tempi del gioco. Identifica animazione segue "
                       "un oggetto su cui fai clic; esportazione GIF, rinomina ed eliminazione. Il robot è un disegno "
                       "originale.",
        m_layers="Strati", m_boxes=["Strato principale (scroll 3)", "Sfondo (scroll 2)", "Sfondo (scroll 1)"],
        m_tree=[("root", "▾ attract"), ("kind", "▾ Zona 1 · 2288x224"), ("leaf sel", "Tutti gli strati (mosaico)"),
                ("leaf", "Strato principale (scroll 3)"), ("leaf", "Sfondo (scroll 2)"),
                ("leaf", "Sfondo (scroll 1)")],
        m_alt="Parte della vera mappa della cartuccia dimostrativa: cielo con nuvole, montagne, erba e un albero",
        cap_maps="La scheda Mappe: una zona per ogni tratto che scorre, un'immagine d'insieme con gli strati da "
                 "accendere e spegnere e una per ogni strato. La mappa è quella vera della nostra cartuccia "
                 "dimostrativa (grafica CC0).",
    ),
}

GAMES = [("19XX: The War Against Destiny", "ok", False), ("Giga Wing", "ok", True),
         ("Gunstar Heroes (Europe)", "ok", False), ("Metal Slug", "ok", False),
         ("Metal Slug 2", "draft", False), ("The King of Fighters '98", "draft", False), ("Galaga", "none", False),
         ("Pac-Man", "none", False)]
SESSIONS = [("gigawing_tour_sinnosuke", 121840), ("gigawing_tour_ruby", 124310), ("gigawing_tour_isha", 124860),
            ("gigawing_tour_stuck", 123640)]
# sheets of the demo cartridge as the Sprites tab lists them (tools/make_site_demo.py makes the picture)
DEMO_SHEETS = ["sheet_sprites_small", "sheet_scenery_layer1", "sheet_scenery_layer2"]


# Original pixel art for the Animations vignette: a small robot walking in four poses (drawn for this site).
ROBOT_COLORS = {"k": "#1d1b19", "o": "#ff5a1f", "w": "#f6f1ea", "g": "#8b847b", "t": "#2fb39a"}
ROBOT_TOP = ["....kkkk....", "...kooook...", "...kowwok...", "...kowtok...", "...kooook...", "....kkkk....",
             "..kkggggkk..", ".kgoggggogk.", ".kgoggggogk.", "..kkggggkk..", "...kggggk..."]
ROBOT_LEGS = [["...kk..kk...", "...kk..kk...", "..kkk..kkk.."],
              ["...kk...kk..", "..kk....kk..", "..kkk...kkk."],
              ["....kkkk....", "....kkkk....", "...kkkkkk..."],
              ["..kk...kk...", "..kk....kk..", ".kkk....kkk."]]


def robot_svg(pose, size, label=""):
    rows = ROBOT_TOP + ROBOT_LEGS[pose]
    rects = "".join(f'<rect x="{x}" y="{y}" width="1" height="1" fill="{ROBOT_COLORS[c]}"/>'
                    for y, row in enumerate(rows) for x, c in enumerate(row) if c != ".")
    aria = f'role="img" aria-label="{label}"' if label else 'aria-hidden="true"'
    return (f'<svg viewBox="0 0 12 14" width="{size}" height="{size * 14 // 12}" shape-rendering="crispEdges" '
            f'{aria}>{rects}</svg>')


ICONS = ROOT / "pysg" / "icons"


def icon(name):
    svg = (ICONS / f"{name}.svg").read_text(encoding="utf-8").strip()
    return svg.replace("<svg ", '<svg aria-hidden="true" ', 1)


def activity_bar(t, on, toggles):
    keys = ["games", "sessions", "sprites", "audio", "animations", "maps", "log", "settings"]
    items = []
    for key, label in zip(keys, t["activity"]):
        cls = " on" if key == on else (" lit" if key in toggles else "")
        if key == "settings":
            items.append('<i class="v-gap"></i>')
        items.append(f'<span class="v-act{cls}" title="{label}">{icon("activity_" + key)}</span>')
    return '<div class="v-activity">' + "".join(items) + "</div>"


def num(value, lang):
    text = f"{value:,}"
    return text.replace(",", ".") if lang == "it" else text


def section(lang, prefix):
    t = T[lang]
    games = "".join(
        f'<li{" class=\"sel\"" if sel else ""}><span class="v-dot {dot}"></span>{name}</li>'
        for name, dot, sel in GAMES)
    rows = "".join(
        f'<tr><td><span class="v-check on"></span>{name}</td><td class="opt">{t["kind_tour"]}</td>'
        f'<td class="num">{num(frames, lang)}</td><td class="num opt">7</td><td><span class="v-pill">{t["done"]}</span></td></tr>'
        for name, frames in SESSIONS)
    rows += (f'<tr><td><span class="v-check"></span>gigawing_capture_20261130</td><td class="opt">{t["kind_demo"]}</td>'
             f'<td class="num">{num(12000, lang)}</td><td class="num opt">–</td>'
             f'<td><span class="v-pill grey">{t["notdone"]}</span></td></tr>')
    tabs = "".join(f'<span{" class=\"on\"" if i == 0 else ""}>{tab}</span>' for i, tab in enumerate(t["an_tabs"]))
    cols = t["cols"]
    progress_sessions = "".join(
        f'<li><span class="grow"><b>{name}</b></span><span class="v-pill {pill}">{label}</span></li>'
        for name, pill, label in [
            ("gigawing_tour_sinnosuke", "", "✓"), ("gigawing_tour_ruby", "", "✓"),
            ("gigawing_tour_isha", "amber", "61%"), ("gigawing_tour_stuck", "grey", "…")])
    folders = "".join(f'<span{" class=\"on\"" if i == 0 else ""}>{name}</span>' for i, name in enumerate(DEMO_SHEETS))
    steps = "".join(f"<li><b>{head}</b>{body}</li>" for head, body in t["d_steps"])
    d_buttons = "".join(
        f'<span class="v-btn sm{" dark" if i == 0 else ""}">{label}</span>' for i, label in enumerate(t["d_buttons"]))
    tracks = "".join(
        f'<li{" class=\"playing\"" if playing else ""}><span class="grow"><b>{"▶ " if playing else ""}{name}</b>'
        f'<small>{kind}</small></span><span class="side">{length}</span></li>'
        for name, kind, length, playing in t["a_tracks"])
    an_tabs = "".join(f'<span{" class=\"on\"" if i == 3 else ""}>{tab}</span>' for i, tab in enumerate(t["an_tabs"]))
    an_tree = f'<li class="root">▾ {t["an_session"]}</li>'
    for kind, entries in t["an_kinds"]:
        an_tree += f'<li class="kind">{"▾" if entries else "▸"} {kind}</li>'
        for i, (name, good) in enumerate(entries):
            pill = (f'<span class="v-pill">{t["an_reliable"]}</span>' if good
                    else f'<span class="v-pill amber">{t["an_check"]}</span>')
            sel = " sel" if kind == t["an_kinds"][0][0] and i == 0 else ""
            an_tree += f'<li class="leaf{sel}"><span class="grow">{name}</span>{pill}</li>'
    session_rows = "".join(
        f'<li><span class="grow"><b>{name}</b><small>{kind} · {size}</small></span>'
        f'<span class="v-pill {pill}">{status}</span></li>' for name, kind, size, pill, status in t["r_rows"])
    an_buttons = "".join(f'<span class="v-btn sm">{label}</span>' for label in t["an_buttons"])
    map_tabs = "".join(f'<span{" class=\"on\"" if i == 4 else ""}>{tab}</span>' for i, tab in enumerate(t["an_tabs"]))
    map_tree = "".join(f'<li class="{kind}"><span class="grow">{name}</span></li>' for kind, name in t["m_tree"])
    map_boxes = "".join(f'<span><span class="v-check on"></span>{name}</span>' for name in t["m_boxes"])
    path = lambda folder: f"C:\\Games\\{folder}"
    form = "".join(
        f'<span>{label}</span><span class="v-field">{value}</span><span class="v-btn sm">{t["s_browse"]}</span>'
        for label, value in [(t["s_mame"], path("MAME")), (t["s_rom"], path("MAME\\roms")),
                             (t["s_out"], path("Arcadeology\\output")), (t["s_m1"], path("BridgeM1"))])
    return f'''<section id="screenshots">
  <div class="wrap">
    <h2><span class="tag">{t["tag"]}</span>{t["h2"]}</h2>
    <p class="section-intro">{t["intro"]}</p>
    <div class="vignettes">
      <figure class="wide">
        <div class="scene sky">
          <div class="v-app">
            <div class="v-win">
              {activity_bar(t, "sessions", ("games", "log"))}
              <div class="v-side">
                <div class="v-side-head"><small>{t["side_title"]}</small>{icon("refresh")}</div>
                <div class="v-search">{SEARCH_ICON}{t["search"]}</div>
                <div class="v-select">{t["system"]}</div>
                <ul class="v-games">{games}</ul>
              </div>
              <div class="v-main">
                <h4>Giga Wing (USA 990222) <span class="v-set">gigawing</span></h4>
                <div class="v-chips"><span class="v-chip peach">CPS-2</span><span class="v-chip teal">{t["supported"]}</span><span class="v-chip sand">{t["tour_ready"]}</span><span class="v-chip teal">{t["audio_chip"]}</span></div>
                <div class="v-groups">
                  <div class="v-group"><span>{t["capture"]}</span><span class="v-btn">{t["demo"]}</span><span class="v-btn v-spin">{t["frames"]}</span><span class="v-btn">{t["game"]}</span><span class="v-btn">{t["tour"]}</span></div>
                  <div class="v-group"><span>{t["extract"]}</span><span class="v-btn dark">{t["gen"]}</span><span class="v-btn">{t["audio_btn"]}</span><span class="v-btn">{t["maps_btn"]}</span><span class="v-btn">{t["fonts_btn"]}</span></div>
                </div>
                <div class="v-tabs">{tabs}</div>
                <div class="v-scroll">
                  <table class="v-table">
                    <thead><tr><th>{cols[0]}</th><th class="opt">{cols[1]}</th><th class="num">{cols[2]}</th><th class="num opt">{cols[3]}</th><th>{cols[4]}</th></tr></thead>
                    <tbody>{rows}</tbody>
                  </table>
                </div>
                <div class="v-actions"><span class="v-btn sm">{t["del_btn"]}</span><span class="v-btn sm">{t["open_btn"]}</span></div>
                <div class="v-logpanel">
                  <div class="v-side-head"><small>{t["log"].upper()}</small><span>{icon("clear")}{icon("close")}</span></div>
                  <pre>{"<br>".join(t["log_lines"])}</pre>
                </div>
              </div>
            </div>
            <div class="v-statusbar"><span>{t["status_idle"]}</span><b>{t["version"]}</b></div>
          </div>
        </div>
        <figcaption>{t["cap_main"]}</figcaption>
      </figure>
      <figure>
        <div class="scene sunset">
          <div class="v-app narrow-app">
            <div class="v-main">
              <div class="v-row"><h4>{t["p_title"]}</h4><span class="v-btn sm">{t["p_cancel"]}</span></div>
              <div class="v-sub">{t["p_phase"]}</div>
              <div class="v-progress" style="--w:61%"></div>
              <div class="v-sub">{t["p_done"]}</div>
              <div class="v-stats"><div>{t["p_elapsed"]}<b>20:54</b></div><div>{t["p_end"]}<b>4:16</b></div></div>
              <div class="v-label">{t["p_sessions"]}</div>
              <ul class="v-list v-compact">{progress_sessions}</ul>
            </div>
            <div class="v-statusbar busy"><span>{t["p_status"]}</span></div>
          </div>
        </div>
        <figcaption>{t["cap_progress"]}</figcaption>
      </figure>
      <figure>
        <div class="scene lagoon">
          <div class="v-app narrow-app">
            <div class="v-main">
              <h4>{t["s_title"]}</h4>
              <div class="v-label">{t["s_folders"]}</div>
              <div class="v-form">{form}</div>
              <div class="v-label">{t["s_lang"]}</div>
              <div class="v-form"><span></span><span class="v-field">{t["s_lang_val"]}</span><span></span></div>
              <div class="v-label">{t["s_look"]}</div>
              <div class="v-form"><span>{t["s_theme"]}</span><span><span class="v-seg"><span class="on">{t["s_dark"]}</span><span>{t["s_light"]}</span></span></span><span></span></div>
            </div>
          </div>
        </div>
        <figcaption>{t["cap_settings"]}</figcaption>
      </figure>
      <figure class="wide">
        <div class="scene dusk">
          <div class="v-split">
            <div class="left">
              <div class="v-pop">
                <div class="v-title"><span class="v-ok">✓</span>{t["n_title"]}</div>
                <p>{t["n_text"]}</p>
                <span class="v-btn dark">{t["n_btn"]}</span>
              </div>
            </div>
            <div class="right">
              <div class="v-tabs"><span>{t["tabs"][0]}</span><span class="on">{t["tabs"][1]}</span><span>{t["tabs"][2]}</span></div>
              <div class="v-tools"><span>{t["sp_zoom"]}</span><span class="v-seg"><span>50%</span><span class="on">100%</span><span>200%</span></span><span class="v-mini-toggle">{t["sp_grid"]}</span></div>
              <div class="v-folders">{folders}</div>
              <div class="v-sheet"><img src="{prefix}img/demo/tab-sheet.png" alt="{t["sp_alt"]}" width="455" height="277"></div>
              <div class="v-actions"><span class="v-btn sm">{t["sp_open"]}</span></div>
            </div>
          </div>
        </div>
        <figcaption>{t["cap_sprites"]}</figcaption>
      </figure>
      <figure>
        <div class="scene rose">
          <div class="v-card narrow">
            <div class="v-row"><span class="v-title">{t["d_title"]}</span><span class="v-chip amber">{t["d_draft"]}</span></div>
            <div class="v-sub">{t["d_sub"]}</div>
            <div class="v-chips"><span class="v-chip sand">{t["d_family"]}</span></div>
            <ul class="v-steps v-steps-col">{steps}</ul>
            <div class="v-actions">{d_buttons}</div>
          </div>
        </div>
        <figcaption>{t["cap_draft"]}</figcaption>
      </figure>
      <figure>
        <div class="scene meadow">
          <div class="v-card narrow">
            <div class="v-row"><span class="v-title">{t["a_folder"]}</span><span class="v-btn sm">{t["a_rename"]}</span></div>
            <ul class="v-list v-tracks">{tracks}</ul>
            <div class="v-player"><span class="v-go" aria-hidden="true">❚❚</span><span>0:48</span><div class="v-progress" style="--w:32%"></div><span>2:31</span></div>
            <div class="v-foot v-row"><span>{t["a_output"]}</span><span>{t["a_note"]}</span></div>
          </div>
        </div>
        <figcaption>{t["cap_audio"]}</figcaption>
      </figure>
      <figure>
        <div class="scene lagoon">
          <div class="v-card narrow">
            <div class="v-row"><span class="v-title">{t["x_title"]}</span></div>
            <div class="v-range" style="--a:58%;--b:74%"><span class="ticks"></span></div>
            <div class="v-row v-ends"><span>{t["x_from"]} <span class="v-field">1:23.33</span></span><span>{t["x_to"]} <span class="v-field">2:23.33</span></span></div>
            <div class="v-previews"><span>{robot_svg(0, 36)}</span><span>{robot_svg(2, 36)}</span></div>
            <p class="v-sub">{t["x_summary"]}</p>
            <div class="v-actions"><span class="v-btn sm dark">{t["x_ok"]}</span><span class="v-btn sm">{t["x_cancel"]}</span></div>
          </div>
        </div>
        <figcaption>{t["cap_stretch"]}</figcaption>
      </figure>
      <figure>
        <div class="scene sunset">
          <div class="v-card narrow">
            <div class="v-row"><span class="v-title">{t["r_title"]}</span></div>
            <ul class="v-list v-tracks">{session_rows}</ul>
          </div>
        </div>
        <figcaption>{t["cap_rows"]}</figcaption>
      </figure>
      <figure class="wide">
        <div class="scene dusk">
          <div class="v-split">
            <div class="left">
              <div class="v-pop v-anim">
                <div class="v-stage">{robot_svg(1, 120, t["an_alt"])}</div>
                <div class="v-strip">{"".join(f'<span{" class=\"on\"" if i == 1 else ""}>{robot_svg(i, 30)}</span>' for i in range(4))}</div>
                <div class="v-sub">{t["an_pose"]}</div>
                <div class="v-tools"><span class="v-btn sm">{t["an_pause"]}</span><span class="v-btn sm">◀</span><span class="v-btn sm">▶</span><span>{t["an_speed"]}</span><span class="v-seg"><span class="on">100%</span><span>50%</span><span>25%</span></span></div>
                <p class="v-ok-line">{t["an_reason"]}</p>
              </div>
            </div>
            <div class="right">
              <div class="v-tabs">{an_tabs}</div>
              <div class="v-tools"><span class="v-mini-toggle">{t["an_only"]}</span></div>
              <ul class="v-tree">{an_tree}</ul>
              <div class="v-actions">{an_buttons}</div>
            </div>
          </div>
        </div>
        <figcaption>{t["cap_animations"]}</figcaption>
      </figure>
      <figure class="wide">
        <div class="scene meadow">
          <div class="v-card v-maps">
            <div class="v-tabs">{map_tabs}</div>
            <div class="v-maps-body">
              <ul class="v-tree">{map_tree}</ul>
              <div>
                <div class="v-tools"><span>{t["sp_zoom"]}</span><span class="v-seg"><span>100%</span><span class="on">200%</span><span>400%</span></span></div>
                <div class="v-tools v-layers"><span>{t["m_layers"]}</span>{map_boxes}</div>
                <div class="v-sheet"><img src="{prefix}img/demo/tab-map.png" alt="{t["m_alt"]}" width="373" height="208"></div>
              </div>
            </div>
          </div>
        </div>
        <figcaption>{t["cap_maps"]}</figcaption>
      </figure>
    </div>
  </div>
</section>'''


for lang, page, prefix in [("en", DOCS / "index.html", ""), ("it", DOCS / "it" / "index.html", "../")]:
    html = page.read_text(encoding="utf-8")
    new, count = re.subn(r'<section id="screenshots">.*?</section>', lambda m: section(lang, prefix), html,
                         count=1, flags=re.S)
    assert count == 1, page
    page.write_text(new, encoding="utf-8", newline="\n")
    print("written", page)
