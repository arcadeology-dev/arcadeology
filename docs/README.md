# arcadeology.dev website

Static site served by GitHub Pages from the `docs/` folder of the `main` branch
(Settings → Pages → Source: "Deploy from a branch", branch `main`, folder `/docs`). No build step, no external fonts,
no scripts, no trackers.

| File | Purpose |
| --- | --- |
| `index.html` | English page (`/`) |
| `it/index.html` | Italian page (`/it/`) |
| `404.html` | Not found page (absolute paths: it is served at any URL) |
| `assets/style.css` | The only stylesheet |
| `assets/logo.svg`, `assets/sheet.svg` | Logo/favicon (original pixel art); `sheet.svg` = old mock-up sheet, no longer used by the pages (kept, written by `tools/make_site_art.py`) |
| `img/demo/hero.png` | Hero picture: the real sprite sheet of the demo cartridge with the walk cycles playing (`tools/make_site_demo.py`); `hero-still.png` = first frame, used by the social previews |
| `assets/social-preview.png` | Link preview (og:image) and GitHub social preview, written by `tools/make_social_preview.py` |
| `img/` | Screenshots of the app (see below) |
| `CNAME` | Custom domain `arcadeology.dev` |
| `robots.txt`, `sitemap.xml` | Search engines |

The two pages use relative paths, so they can be previewed by opening `docs/index.html` in a browser.
Keep both languages in step: every change to one page goes to the other.

## "The app" section: vignettes

The pages do not show screenshots: the section "The app" / "L'app" has ten **vignettes**, the real windows of the
app redrawn in HTML and CSS only (`.vignettes`, `.scene`, `.v-*` in `assets/style.css`), white cards on a soft
landscape (`sky`, `sunset`, `lagoon`, `dusk`, `rose`, `meadow`): main window (activity bar, game list, game card,
sessions table, log panel, status bar), progress of a job, Settings, Sprites tab, draft profile, Audio tab, Extract animations dialog, session rows, Animations tab (with an original pixel-art robot drawn by the tool), Maps tab. Labels are the app's own texts
(English source / Italian translation) and the activity bar uses the app's icons (`pysg/icons`). Both pages are
written by `tools/make_site_vignettes.py` (texts of both languages in one place): after visible changes to the
interface, edit it and run `.venv\Scripts\python.exe tools\make_site_vignettes.py`. Numbers come from real runs or are
marked "sample"; the sheet in the Sprites tab and the map in the Maps tab (`img/demo/tab-sheet.png`,
`tab-map.png`) are crops of the real ones of the demo cartridge (see below, CC0 art): apart from them they **never show sprites, sheets,
backgrounds or other material extracted from games**. Do not edit the pages by hand: run the tool.

## "Real output" section: the demo cartridge

The section "Real output" / "Risultati veri" (`#demo`, `.demo` in `assets/style.css`) shows real Arcadeology output:
animated cycles (APNG, the game's own timing), the cycles sheet, the sprite sheet, a scenery layer and the map of
`arcadeology_demo`, our own Neo Geo homebrew built with ngdevkit (CC0 art by the Open Pixel Project and ansimuz;
sources outside this repository, the ROM is not distributed). It is the only place where the site shows extracted
material, and only because the demo contains no material from commercial games: never put sheets of real games here.
The images are in `img/demo/` (also `hero.png`, the animated picture at the top of both pages, and `tab-sheet.png`, the sheet of the Sprites tab
vignette), copied by

    .venv\Scripts\python.exe tools\make_site_demo.py --sprites output\arcadeology_demo\sprites
        --animations output\arcadeology_demo\animations\<stretch session>\proposals

(and `--maps output\arcadeology_demo\maps\attract` for the maps of "Rebuild the maps", also on its own)
from a Demo capture of the cartridge ("Generate sprite sheets") and a stretch of it ("Extract animations"). The
section text is written by hand in both pages: if the numbers change (objects, tiles, times the walk was seen), update
both captions. Then run `tools\make_social_preview.py` (link preview, `assets/social-preview.png`) and
`tools\make_social_images.py` (Facebook/Instagram pictures in `dist\social`): both draw `img/demo/hero-still.png`.

## Screenshots

PNG files of the real app window, English in `img/`, Italian in `img/it/`. The site no longer uses them;
`img/app-main.png` and `img/it/app-main.png` are shown in `README.md` / `LEGGIMI.md` on GitHub. They are generated
with demo data (empty ROM zips, the profiles of `tests/fixtures`, demo sessions, a separate settings key: the user's
settings are never touched):

    .venv\Scripts\python.exe tools\make_demo_screenshots.py --lang en --out docs\img
    .venv\Scripts\python.exe tools\make_demo_screenshots.py --lang it --out docs\img\it

- `app-main.png`: main window, game list + game card + sessions table.
- `app-progress.png`: compact window during a sprite sheet generation (phase, elapsed time, estimated end, Cancel).
- `app-settings.png`: the Settings window over the dimmed main window.

Regenerate them after visible changes to the interface. A missing file shows its name in a placeholder frame.

## Contacts

- `info@arcadeology.dev`: general contact (site footer).
- `licensing@arcadeology.dev`: licenses and CLA (`LICENSE`, `COMMERCIAL.md`, commercial license card on the site).

Both are forwards to the same mailbox at the registrar.

## Before going live

The repository is `github.com/arcadeology-dev/arcadeology` (organisation `arcadeology-dev`: the account name
`arcadeology` belongs to someone else).

Done on 2026-12-04: the DNS records below are set at the registrar and the domain is verified for the
organisation; the repository is public, Pages serves `main` / `docs` and "Enforce HTTPS" is on: the site is live.

- DNS for GitHub Pages at the registrar: `A` records for `arcadeology.dev` → 185.199.108.153, 185.199.109.153,
  185.199.110.153, 185.199.111.153 (and `AAAA` 2606:50c0:8000::153, 2606:50c0:8001::153, 2606:50c0:8002::153,
  2606:50c0:8003::153); `CNAME` `www` → `arcadeology-dev.github.io`. Then enable "Enforce HTTPS" (`.dev` only
  works over HTTPS).
- Verify the domain for the organisation (organisation Settings → Pages → Add a domain, TXT record) so that no one
  else can use it on GitHub Pages.
