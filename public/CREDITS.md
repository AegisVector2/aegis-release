# Media and data credits

## Imagery

### `img/hero-earth.webp`

- **Source**: Wikimedia Commons — [File:The Earth seen from Apollo 17.jpg](https://commons.wikimedia.org/wiki/File:The_Earth_seen_from_Apollo_17.jpg)
- **Creator**: NASA (Apollo 17 crew, December 1972)
- **Licence**: Public domain (NASA-produced work)
- **Edits**: Resized to 1600px, converted to WebP (quality 72), metadata stripped.

### `img/problem-europe-night.webp`

- **Source**: Wikimedia Commons — [File:Northwestern Europe at night by VIIRS.jpg](https://commons.wikimedia.org/wiki/File:Northwestern_Europe_at_night_by_VIIRS.jpg)
- **Creator**: NASA Earth Observatory, Suomi NPP satellite / VIIRS instrument
- **Licence**: Public domain (NASA-produced work)
- **Edits**: Resized to 1200px, converted to WebP (quality 75), metadata stripped.

### `img/case-study-danube.webp`

- **Source**: Wikimedia Commons — [File:Danube Delta ESA23450088.jpeg](https://commons.wikimedia.org/wiki/File:Danube_Delta_ESA23450088.jpeg)
- **Creator**: Contains modified Copernicus Sentinel data, processed by the European Space Agency (ESA)
- **Licence**: CC BY-SA 3.0 IGO
- **Attribution**: Copernicus Sentinel data, processed by ESA, CC BY-SA 3.0 IGO
- **Edits**: Resized to 1200px, converted to WebP (quality 75), metadata stripped.
- **Usage note**: This is a general Sentinel-2 view of the Danube Delta region used for
  visual context only. It is **not** a verified observation of the September 2024
  floods. The flood case-study section is explicitly labelled as a simulated product
  demonstration until R&D supplies and validates real event-specific Copernicus
  Emergency Management Service data.

## Map data

### `data/mocks/map-preview.geojson`

Entirely synthetic. Fictional telecommunications asset names, coordinates placed near
Galați, Romania for scenario relevance, and illustrative risk/status/recovery values.
Not derived from any real operator, satellite observation, or disaster record. Labelled
in the file's own `metadata.label` field and surfaced in the UI via the
"Simulated data" badge.

## Map tiles and library

- **MapLibre GL JS** — BSD-3-Clause, loaded from unpkg CDN.
- **Map style and tiles** — [OpenFreeMap](https://openfreemap.org/) "Liberty" style, built
  from OpenStreetMap data (© OpenStreetMap contributors, ODbL). No API key required.

## Liquid Glass material

- **[gentpan/liquidglass](https://github.com/gentpan/liquidglass)** — MIT License,
  Copyright (c) 2026 gentpan. `lib/liquid-glass.js` vendored unmodified as
  `public/js/liquid-glass.js`. See `docs/LIQUID_GLASS.md` for how it's used and why.

## Fonts

System font stack only (`-apple-system`, `SF Pro`, `Segoe UI`, system-ui) — no third-party
font files bundled, no licensing obligations.
