# Vendored fonts

The ProcureAI 2.0 design system uses three typefaces that this folder hosts locally so the frontend has **no runtime dependency on Google Fonts**:

- **Fraunces** (variable; weights 400 / 500 / 600; `opsz` 9–144) — [github.com/undercasetype/Fraunces](https://github.com/undercasetype/Fraunces)
- **IBM Plex Sans** (weights 400 / 500 / 600) — [github.com/IBM/plex](https://github.com/IBM/plex)
- **IBM Plex Mono** (weights 400 / 500) — [github.com/IBM/plex](https://github.com/IBM/plex)

All three are published under the **SIL Open Font License v1.1** (OFL), which permits redistribution with attribution. The full licence text is in each upstream repository; this project redistributes the font files unmodified.

## How these files get here

Run the one-off downloader from `frontend/`:

```powershell
npm run fetch-fonts
```

The script ([`frontend/scripts/fetch-fonts.mjs`](../../scripts/fetch-fonts.mjs)) fetches the Google Fonts API's woff2 bundle for exactly the weights and axes above, writes each woff2 into this directory, and generates `fonts.css` with the `@font-face` declarations rewritten to point at the local files.

After that, [`frontend/index.html`](../../index.html) loads only `/fonts/fonts.css`, which in turn loads only `/fonts/<hash>.woff2`. No request leaves the host at runtime.

**Commit the generated `fonts.css` and `.woff2` files** so a clone works offline without having to re-fetch. The only time you need to re-run `fetch-fonts` is if you change the weights / axes listed in the script or in `index.html`.

## If this folder is empty

The app still renders — the browser falls back to each `font-family`'s system stack. Fetch the fonts once (step above) to get the designed typography.
