# Liquid Glass material — technique, sources, and status

## What this is

An optical-refraction glass material for the Aegis Vector marketing site,
replacing the earlier CSS-only "glassmorphism" treatment (flat translucent
background + blur + a fake diagonal sheen gradient) with an actual
feDisplacementMap-based lens: the glass visibly bends its own rendered
pixels at the rim, adds a directional specular highlight, and a subtle
chromatic fringe — closer to how Apple's real Liquid Glass material behaves,
without claiming to be a pixel-identical reimplementation of it.

**Status: proof of concept.** Applied only to the floating main nav
(`.glass-nav`) and the segmented tab controls (`.segmented-control`,
currently Platform/Pricing on the homepage). Everything else keeps the
plain frosted-glass CSS. Stage 2 (buttons, map overlays, Aegis Command
controls, mobile nav, tooltips) is pending sign-off on this POC.

## Why this technique, and not another

Research covered three real implementations before choosing one:

- **gentpan/liquidglass** (`liquidglass.dev`) — SVG `feDisplacementMap`
  referenced via CSS `filter: url(#…)` (not `backdrop-filter`), bending the
  element's own already-painted pixels (its background, its existing
  `backdrop-filter` blur output, its border). MIT licensed, zero
  dependencies, no build step, ships a `createGlass()` / `createSpring()`
  API in one ~25KB ES module. **This is what we vendored.**
- **nordify/css-liquid-glass** — same displacement-map idea, but chained
  *inside* `backdrop-filter: url(#…)`, which only Chromium renders. Safari
  and Firefox get plain frosted blur with this approach, same as ours — so
  it offered no compatibility advantage, and its self-contained `createGlass`
  API was less complete than gentpan's. Not used.
- **Aave Labs' "Building Glass for the Web"** article — the original
  description of the technique gentpan's library implements (quarter-map
  computation for performance, specular + chromatic-fringe passes, a WebGL
  path for canvas/video). Used as background reading, not as a code source.

## The actual browser-support nuance (corrected from initial research)

gentpan's own documentation distinguishes two cases, and it matters which
one we're in:

| Case | Chrome/Edge | Safari/iOS | Firefox |
|---|---|---|---|
| Glass over *known/marked* image content | refraction | refraction | refraction |
| Glass over *arbitrary page content* (our nav, floating over whatever scrolls beneath it) | refraction | **frosted blur fallback** | **frosted blur fallback** |

Our nav and segmented controls fall in the second row. The library's
default `mode: 'content'` bends the element's *own* rendered pixels — which,
combined with the existing `backdrop-filter` blur already on `.glass-nav`
and `.segmented-control`, means Chrome/Edge get a real bent-and-lensed
frosted surface, while Safari/Firefox still get the (now saturate-boosted)
frosted blur plus the specular/chroma passes applied to that flat blur —
a genuine visual upgrade over plain CSS blur everywhere, but *not* identical
across engines. This is stated plainly rather than oversold.

## How it's wired in

- `public/js/liquid-glass.js` — the vendored engine, **unmodified**. Don't
  hand-edit it; change `glass-init.js` instead.
- `public/js/glass-init.js` — our integration: feature-detects
  `SVGFEDisplacementMapElement` support and `prefers-reduced-transparency`;
  if either fails the gate, `createGlass()` is never called and the page is
  left with its existing CSS frosted-glass look (that's the entire fallback
  — no separate fallback code path to maintain). Also respects
  `prefers-reduced-motion` by zeroing the chromatic-fringe pass (`chroma: 0`)
  on top of the library's own built-in motion-reduction (its `createSpring`
  jumps straight to target instead of animating). Applies `fit: true` so
  the lens always matches the element's current box — no manual geometry
  per breakpoint.
- `public/css/liquid-glass.css` — the one CSS change this POC makes:
  `.glass-nav` and `.segmented-control` get `saturate(160%)` added to their
  existing `backdrop-filter` blur. This alone is universally supported and
  is what makes the frosted base read as "glass" rather than "fogged
  plastic," independent of whether the SVG refraction layer is active.
- Each glass instance is wrapped in an `IntersectionObserver` that hides
  the filter (`glass.update({ hidden: true })`) when the element scrolls
  out of view, per the performance plan (no continuous off-screen work).

## Explicitly not glassed in this pass

Platform/Pricing/Commercial/Department *content cards* (`.glass-panel`)
keep today's plain CSS treatment — per direct instruction not to make every
card transparent. Buttons, map overlays, Aegis Command, mobile nav, and
tooltips are Stage 2, pending sign-off on this POC.

## Sources and licences

| Source | Used for | Licence |
|---|---|---|
| [gentpan/liquidglass](https://github.com/gentpan/liquidglass) | Vendored engine (`liquid-glass.js`) | MIT, © 2026 gentpan |
| [Aave Labs — Building Glass for the Web](https://aave.com/design/building-glass-for-the-web) | Technique background reading, not code | — |
| [nordify/css-liquid-glass](https://github.com/nordify/css-liquid-glass) | Evaluated, not used | MIT (code), SIL OFL (bundled fonts, not used) |
| Apple WWDC25 sessions 219/356 + "Adopting Liquid Glass" docs | Conceptual grounding (refraction, specular response, adaptive translucency) | Apple's own material; no code taken from these |

## Performance notes

- Displacement maps are generated once per lens shape and cached by the
  library (`MAP_CACHE_SIZE = 48`); moving or resizing within a cached shape
  is a cheap attribute update, not a map regenerate.
- Verified in this sandbox with Chromium only (headless, via Playwright) —
  screenshots and a rough interaction timing pass, see the PR/commit for
  results. **Safari and Firefox need a manual spot-check from the team** —
  this environment has no access to those engines.
- No WebGL is used anywhere in this integration (no video/canvas on this
  site needs the library's WebGL fallback path).
