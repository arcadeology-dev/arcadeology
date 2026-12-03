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
| `assets/logo.svg`, `assets/sheet.svg` | Logo/favicon and hero illustration (original pixel art) |
| `img/` | Screenshots of the app (see below) |
| `CNAME` | Custom domain `arcadeology.dev` |
| `robots.txt`, `sitemap.xml` | Search engines |

The two pages use relative paths, so they can be previewed by opening `docs/index.html` in a browser.
Keep both languages in step: every change to one page goes to the other.

## Screenshots

PNG files in `img/`, about 1600 px wide, **showing the app only: no sprites, sheets, backgrounds or other material
extracted from games**. Until a file exists, its frame shows the file name as a placeholder.

- `app-main.png`: main window, wide (16:9), game list + game card + sessions table.
- `app-progress.png` (16:10): status bar during a sprite sheet generation (phase, elapsed time, estimated end).
- `app-settings.png` (16:10): the Settings window.

## Contacts

- `info@arcadeology.dev`: general contact (site footer).
- `licensing@arcadeology.dev`: licenses and CLA (`LICENSE`, `COMMERCIAL.md`, commercial license card on the site).

Both are forwards to the same mailbox at the registrar.

## Before going live

The repository is `github.com/arcadeology-dev/arcadeology` (organisation `arcadeology-dev`: the account name
`arcadeology` belongs to someone else).

- DNS for GitHub Pages at the registrar: `A` records for `arcadeology.dev` → 185.199.108.153, 185.199.109.153,
  185.199.110.153, 185.199.111.153 (and `AAAA` 2606:50c0:8000::153, 2606:50c0:8001::153, 2606:50c0:8002::153,
  2606:50c0:8003::153); `CNAME` `www` → `arcadeology-dev.github.io`. Then enable "Enforce HTTPS" (`.dev` only
  works over HTTPS).
- Verify the domain for the organisation (organisation Settings → Pages → Add a domain, TXT record) so that no one
  else can use it on GitHub Pages.
