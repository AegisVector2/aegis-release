# Aegis Vector — Site Audit & Fix

## Objective

Audit the existing Aegis Vector site for quality, consistency, accessibility,
and correctness issues, and fix what's found. This is **not** a rewrite —
every currently-working feature (Aegis Command's mock-data service layer,
the pricing/tabs UI, the light/dark theme system, the MapLibre 3D globe
projection, and every prior bug fix in this project's history) must survive
unchanged in behavior.

## Context

- Repo: `AegisVector2/aegis` (also mirrored to `Pisica-ui/aegis`)
- Branch: `feat/liquid-glass-authentic` (clean, up to date with both remotes
  as of plan creation)
- Stack: plain HTML/CSS/vanilla JS, Cloudflare Workers + Static Assets, no
  framework, no build step, no bundler
- Hosting: Worker `aegis`, GitHub-integrated Workers Builds (preview
  deployments auto-build on push to any branch via the `previews: {}`
  block; production branch is a separate dashboard setting)
- Surfaces in scope: `public/index.html` (marketing site: hero,
  scroll-snapped sections, Platform/Pricing tabs, theme toggle, About page
  at `public/about/`) and `public/demo/` (Aegis Command: Watch/Trust/Recover
  views, MapLibre globe-projection map, mock-data services under
  `public/js/services/`)
- **MapLibre 5.24.1 is loaded by both pages** — `public/index.html` (driving
  `public/js/map-preview.js`, the homepage map preview) and `public/demo/`
  (driving `public/js/demo.js`). Any MapLibre-related check applies to both,
  not just the dashboard.
- Known open issue going in: the hero Earth image (`public/css/main.css`,
  `.hero-media` / `.hero-media img` / `.hero-media::after`) has a visible
  hard edge where it meets the next section instead of blending in.
- **No test infrastructure exists in the repo.** All verification this
  session was done with ad hoc `playwright-core` scripts run from the
  scratchpad, never committed. Any step below that says "verify via
  Playwright" must specify the exact DOM contract (selectors, expected
  attribute/class values) in its own brief — there is nothing from "earlier
  in the session" for a fresh agent to re-run.

## Workflow note — direct mode, not branch-per-step

Blueprint defaults to a branch/PR/CI workflow when git+gh are available.
This project has been worked the whole session as direct commits on one
shared feature branch, pushed straight to both remotes, with no PRs opened
at any point — that's the established convention here, and the user's own
framing for this task ("audit and fix, keep the work") matches a single
continuous session, not a multi-agent/multi-PR effort. Deviating from
Blueprint's default deliberately: **every step below commits its own fixes
directly to `feat/liquid-glass-authentic` as it goes** — Step 6 does not
re-commit anything, it only pushes and does final verification.

## Steps

### Step 1 — Fix the hero image hard-edge blend

**Depends on**: nothing. **Model tier**: default.

**Files touched**: `public/css/main.css` (`.hero`, `.hero-media`,
`.hero-media img`, `.hero-media::after` rules only), possibly
`public/js/hero-globe.js` (constants only, not structure).

**Context brief**: `.hero` is `min-height: 92vh; overflow: hidden`. Inside
it, `.hero-media img` is a nearly-square (1599×1600) WebP, `object-fit:
cover`, `object-position: center 35%`, base `transform: scale(1.12)` (the
scale is overscan room for the scroll-linked pan/zoom in
`public/js/hero-globe.js` — do not remove it, adjust around it).
`.hero-media::after` is a `linear-gradient(180deg, rgba(5,7,12,0.55) 0%,
rgba(5,7,12,0.35) 35%, rgba(5,7,12,0.92) 100%)` sitting over the image.
`--bg-deep` (the page/body background right below the hero, dark theme) is
`#05070c` — exactly `rgb(5,7,12)`. The gradient's last stop is only 92%
opaque, so a sliver of image is still blended into otherwise-identical RGB
values at the boundary — enough of a mismatch to read as a hard cut against
the fully opaque solid background immediately after.

**Tasks**:
1. Change the gradient's final stop to full opacity (`rgba(5, 7, 12, 1)` —
   bit-for-bit `--bg-deep`) so the boundary is truly seamless.
2. Widen/soften the transition (add an intermediate stop) so the fade reads
   as a gradual dissolve rather than a late, steep ramp.
3. Re-examine whether `object-position: center 35%` + the 1.12 scale crop
   the Earth too aggressively — the user also floated "at least show the
   full planet photo" as a fallback ask. Evaluate `object-fit: contain`
   with a matching dark radial-gradient background on `.hero-media` (so the
   image's own black-space margins blend into a dark backdrop filling the
   full-bleed hero) as an alternative that satisfies both asks at once.
   Screenshot both candidates before picking one — don't commit to a
   direction blind.
4. Confirm `hero-globe.js`'s pan/scale transform still has enough overscan
   room under whichever approach is chosen (no edges revealed at
   `progress = 1`).
5. The hero is dark/cinematic in both site themes today (not re-themed when
   the light theme was added) — keep that; don't add a light-theme variant
   of the overlay unless a light-theme screenshot shows it actually broken.

**Verification** (exact script, not a reference to prior session state):
`wrangler dev`, headless Chrome:
- Screenshot the hero/next-section boundary (crop to the bottom ~150px of
  `.hero` and top ~50px of the next section) in dark theme (default) —
  confirm no visible seam by eye.
- `window.scrollTo` to push `.hero`'s scroll `progress` (per
  `hero-globe.js`'s own calc: `-rect.top / rect.height`) to ~1.0, screenshot
  `.hero-media img`, confirm no edge/gap visible.
- Toggle to light theme via `[data-theme-toggle]`, re-screenshot the hero —
  confirm it still reads as intentional (cinematic dark hero against a
  lighter page below is an acceptable, common pattern; a visible seam is
  not).

**Exit criteria**: no perceptible color-mismatch line at the hero's bottom
edge in dark theme; hero-globe.js's animation still looks correct across
its full scroll range; existing hero copy/CTAs unaffected; light theme
checked and not obviously broken.

**Rollback**: single-file CSS change (plus `hero-globe.js` constants only
if needed) — `git revert` this step's commit if it looks worse.

---

### Step 2 — Homepage verification and fixes

**Depends on**: Step 1 (so screenshots here show the corrected hero).
**Model tier**: default.

**Files touched**: `public/js/theme.js`, `public/js/sections.js`,
`public/js/tabs.js`, `public/js/map-preview.js`, `public/index.html`,
`public/css/main.css`. **Do not edit `public/css/components.css` or
`public/css/tokens.css` in this step** — those are shared with `/demo/`
and `/about/`; any fix needed there is Step 5's job (serial after this
step), so Step 2 and Step 3 (below) stay safely parallel.

**Context brief**: Theme system, snap-scroll sections, Platform/Pricing
tabs, demo-access consolidation, and editorial-image mask-blending were all
built this session, each tested individually at the time but never
confirmed together after the most recent scroll-architecture rewrite and
Liquid Glass revert. **The homepage map preview (`#map-preview`, driven by
`map-preview.js`) also needs checking here** — it loads the same MapLibre
version as the dashboard and was not covered by prior testing rounds.

**Verify, then fix what's broken** (two passes, not interleaved — finish
finding issues before fixing, so a fix doesn't mask a different bug):

*Pass A — find issues:*
1. Theme toggle: click `[data-theme-toggle]`, confirm
   `document.documentElement.getAttribute('data-theme')` flips, reload,
   confirm it persisted (`localStorage.getItem('aegis-theme')`). In both
   themes, screenshot every section — flag any text failing to read against
   its background.
2. Scroll: confirm `getComputedStyle(document.documentElement).scrollSnapType`
   includes `proximity`; scroll the full page height in 10 steps, confirm
   nav links (`.nav-links a`, `.nav-mobile-panel a`) gain `.is-active`
   matching the section in view; press `PageDown`/`PageUp` with focus on
   `body`, confirm it jumps approximately one section.
3. Tabs: for both `[data-tabs]` blocks (Platform, Pricing), confirm exactly
   one `[data-tab-panel]` lacks the `hidden` attribute at load, clicking
   each `[data-tab-trigger]` shows its matching panel and hides the others,
   and `aria-selected` tracks the active trigger.
4. Demo-access audit: `.glass-nav a`, `.nav-mobile-panel a`,
   `.site-footer a`, `.final-cta a` — none should contain `/demo/` as an
   `href` except via the Hero (`.hero a[href="/demo/"]`) and Map Preview
   (`#map-preview a[href="/demo/"]`) sections specifically.
5. Map preview: confirm `#map-preview-frame .map-canvas canvas` renders
   (non-zero `getBoundingClientRect` dimensions), mode-switch buttons
   (`[data-mode]`) change the legend text, no console errors referencing
   `maplibregl`.
6. Mobile nav: click `.nav-toggle` at a 375px viewport, confirm
   `.nav-mobile-panel` gains `.is-open`; screenshot layout at 375/768/1440px
   in both themes.
7. Editorial images (`#problem .editorial-media img`,
   `#case-study .editorial-media img`): confirm `mask-image` is set and
   non-`none` (should already be true from an earlier fix — this is a
   regression check, not new work).

*Pass B — fix whatever Pass A found*, re-running only the specific checks
that failed (not the whole suite) to confirm each fix.

**Exit criteria**: every item in Pass A passes, either originally or after
a Pass-B fix, with before/after evidence for anything that needed fixing.

**Rollback**: each Pass-B fix is an independent small patch against a
single file; revert per-file if one introduces a regression.

---

### Step 3 — Aegis Command verification and fixes

**Depends on**: nothing from Steps 1–2 (different HTML entry point, and
per Step 2's constraint, no shared `components.css`/`tokens.css` edits from
either side). **Runs in parallel with Step 2.** **Model tier**: default.

**Files touched**: `public/js/demo.js`, `public/css/demo.css`,
`public/demo/index.html`. **Do not edit `public/css/components.css` or
`public/css/tokens.css`** — same constraint as Step 2, deferred to Step 5.

**Context brief**: The crew-count control went slider → stepper buttons →
back to slider this session; the restoration-timeline feature was built
then fully removed; MapLibre was bumped 4.7.1 → 5.24.1 (shared with the
homepage, see Context above) specifically to get `setProjection`/
`GlobeControl` working; the Liquid Glass POC (nav + segmented controls) was
built then reverted. Confirm the net result is fully consistent, not an
accumulation of half-applied changes.

**Verify, then fix what's broken:**
1. Crew control: confirm there is exactly one `#crew-count` element and it
   is `<input type="range">` (not buttons). Drag-test it with real mouse
   events (`mouse.down` → `mouse.move` with multiple intermediate steps →
   `mouse.up`), not a programmatic `.value` set — confirm it reaches both
   `min` and `max`, and that `document.querySelector('#crew-count')`
   returns the *same node reference* before and after the drag (proves the
   "input" handler isn't re-rendering and destroying it mid-drag).
2. Timeline cleanup: confirm `#timeline-play`, `#timeline-list`, and
   `.timeline-controls` do not exist anywhere in `public/demo/index.html`,
   `public/js/demo.js`, or `public/css/demo.css`.
3. Globe projection: confirm `typeof maplibregl.Map.prototype.setProjection
   === 'function'` and `typeof maplibregl.GlobeControl === 'function'` (both
   true as of MapLibre 5.24.1); confirm no console error fires from the
   `style.load` handler that calls `setProjection`; confirm the globe
   control button renders in the map's bottom-right controls.
4. View switching: click each `.view-switch button[data-view]`, confirm the
   matching view renders in `#right-panel` and the button gains
   `.is-active`; confirm the buttons are `disabled` until the first
   scenario load completes (race-condition guard from earlier in this
   project) and re-enabled after.
5. Asset selection, hazard-layer toggle (`#hazard-toggle`), and scenario
   reset (`#reset-btn`) each produce their documented effect (selecting an
   asset updates the detail panel; toggling hazard layer changes
   `map.getLayoutProperty('command-hazards-fill', 'visibility')`; reset
   reloads the scenario and restores `crewCount` to 3).

**Exit criteria**: every item above confirmed working with script evidence,
or fixed and re-verified if broken.

**Rollback**: per-file revert against this step's own commit(s); this step
is read-mostly (mostly confirms things already work) so expected blast
radius is small.

---

### Step 4 — Dead-code sweep via diff, not guessed greps

**Depends on**: Steps 1–3 commit their own work first, so this step's diffs
against revert points aren't polluted by in-flight changes. **Model tier**:
default.

**Context brief**: A plain `grep -rn` for `liquid-glass|glass-init|
glass-sheen|timeline-controls|is-active-step|data-crew-count|snap-container`
across `public/` and `src/` **already returns zero hits as of this plan's
creation** — the reverts earlier this session were thorough. Don't repeat
that grep as if it's new work. Instead, do a sharper check: string-matching
can't catch dead CSS hiding behind a composed class name or a
media-query-only rule, and `glass-*` naming legitimately persists on
purpose (`.glass-nav`, `.glass-panel`, `--surface-glass-*` are real,
still-used tokens from commit `22ca2a2` — don't delete those).

**Tasks**:
1. `git diff 89dfcd2^..HEAD` (the Liquid Glass POC's introduction through
   now) — confirm every file it touched is either back to its pre-POC state
   or has a deliberate, still-needed change on top. Flag anything that
   looks like a forgotten leftover.
2. `git diff 06c838a^..HEAD -- public/css/demo.css public/js/demo.js` (the
   stepper-button experiment's introduction through now) — same check,
   scoped to the two files it touched.
3. Check `public/CREDITS.md` for any remaining reference to
   `gentpan/liquidglass` (should be none — it was removed when the feature
   was reverted).
4. Check `wrangler.jsonc` and `package.json` — confirm no stray dependency
   was added for the Liquid Glass experiment (it was vendored as a static
   file, never an npm package, so this should already be clean; confirm,
   don't assume).

**If anything is found to delete**: record the current commit SHA first,
delete it in its own dedicated commit (not mixed with other Step 4
findings), then **re-run Step 2's and/or Step 3's verification scripts**
(whichever page the deleted code belonged to) to prove nothing broke.
Grepping for a string's absence is not proof a CSS rule was unused —
re-running the actual interaction checks is.

**Exit criteria**: both diffs reviewed with an explicit note of what was
found (even if "nothing"); any deletions verified via Step 2/3's scripts,
not just by the deletion itself going unnoticed.

**Rollback**: `git revert` this step's deletion commit if a re-run of
Step 2/3 verification turns up a regression.

---

### Step 5 — Shared-token fixes, accessibility, and CDN resilience

**Depends on**: Steps 1–4 (touches `components.css`/`tokens.css`, shared by
every page — must be serial after the pages that read them have otherwise
settled). **Model tier**: default.

**Files touched**: `public/css/components.css`, `public/css/tokens.css`,
and any `public/*/index.html` file needing an `alt`/`aria-*` attribute fix.

**Context brief**: No dedicated accessibility pass has happened yet this
session beyond incidental attributes added as features were built.
**`public/demo/index.html` has no `theme.js` and no FOUC-prevention inline
script** (unlike `public/index.html:15` and `public/about/index.html:15`)
— this is intentional, not a bug: Aegis Command was deliberately kept
dark-only this session (an explicit earlier decision — it's a focused
operational dashboard, not a themed marketing surface). Don't "fix" this by
adding theme support to `/demo/`; do exclude `/demo/` from any dual-theme
check below and note why in the report.

**Tasks**:
1. All `<img>` across `public/index.html`, `public/about/index.html`, and
   `public/demo/index.html` have meaningful `alt` text, or `alt=""` /
   `aria-hidden="true"` if purely decorative.
2. Interactive controls (tabs, theme toggle, map mode switches, crew
   slider, view switches, hazard toggle) are keyboard-operable: Tab to
   focus, Enter/Space activates, and a visible focus outline appears
   (check `:focus-visible` isn't suppressed anywhere in `components.css`).
3. Spot-check text contrast for the lowest-contrast combinations in each
   theme: `--text-tertiary` on `--bg-deep` and on `--bg-midnight` (dark
   theme), and their light-theme equivalents — compute actual contrast
   ratios, don't eyeball it. **Skip `/demo/` for this check** (dark-only by
   design, see context brief).
4. `prefers-reduced-motion` is honored for every animation added this
   session: hero-globe parallax (`hero-globe.js` returns early), reveal-on-
   scroll (`main.js`), and the smooth-scroll behavior (`html { scroll-
   behavior }` media query). Confirm via `page.emulateMedia({
   reducedMotion: 'reduce' })`, not by reading the code and trusting it.
5. Confirm the skip-link (`.skip-link`, target `#main`) still receives
   focus-first and functions after the scroll-architecture changes.
6. **CDN resilience check**: both MapLibre `<script>`/`<link>` tags load
   from `unpkg.com` with no Subresource Integrity (`integrity=`) attribute
   and no fallback if the CDN is unreachable — on an infrastructure-
   *resilience* product, that's a notable gap. At minimum, add `integrity`
   + `crossorigin="anonymous"` attributes (get the correct hash for
   5.24.1); a full self-hosted fallback is out of scope for this pass, but
   say so explicitly in the report rather than silently skipping it.
7. Confirm `public/js/demo.js`'s `<script type="module">` tag has some
   visible failure surface if the module fails to load/parse (e.g. does
   the page show anything, or silently stay on "Loading…" forever?) — note
   the actual behavior found; fixing it is optional for this pass if it's
   merely "stays on a loading state" rather than something misleading.

**Exit criteria**: no missing alt text, no keyboard-dead controls, no
sub-AA body-text contrast found outside `/demo/`, reduced-motion confirmed
effective for all three animations, skip-link confirmed working, SRI
attributes added to both MapLibre tags, module-failure behavior documented.

**Rollback**: accessibility/SRI fixes are additive — low risk; revert
per-file if a focus-ring or contrast change looks visually wrong.

---

### Step 6 — Final verification, push, and report

**Depends on**: Steps 1–5 (each already committed its own fixes — this
step does not create new fix commits). **Model tier**: default.

**Tasks**:
1. Full `wrangler dev` smoke test of every route: `/`, `/about/`, `/demo/`,
   `/api/health`, `/CREDITS.md`, **and a deliberately-unmatched path to
   confirm `not_found_handling: "404-page"` serves `public/404.html`**,
   **and `/api/anything-else` to confirm the 501 branch in
   `src/index.js`** — both of these were missing from informal testing so
   far.
2. Re-run Step 2's and Step 3's verification scripts back to back, fresh,
   to catch any cross-step interference between the homepage and dashboard
   fixes (e.g. a shared-token change from Step 5 breaking something Step 2
   or 3 already confirmed working).
3. **Before pushing**: check the Cloudflare dashboard's production-branch
   setting is still *not* `feat/liquid-glass-authentic` — don't assume;
   confirm. (Pushing itself is safe either way — it only triggers a
   preview build per the `previews: {}` config added earlier — but a
   production-branch change could have happened out-of-band since.)
4. Push `feat/liquid-glass-authentic` to both `aegisvector2` and `origin`
   remotes.
5. Report back: what was found in each step, what was fixed (with
   before/after evidence), what was checked and already fine, and the two
   explicitly-deferred items from Step 5 (full CDN fallback, `/demo/`
   module-failure UX) as known remaining gaps — not a blanket "all good."

**Exit criteria**: all routes return their expected status, both pages'
scripts pass cleanly in the same run, dashboard production-branch setting
confirmed unchanged, push succeeds, report delivered with evidence.

**Rollback**: nothing new to roll back — this step verifies and ships what
Steps 1–5 already committed and individually verified.

## Parallelism summary

Step 1 blocks Step 2 (hero screenshots should show the corrected version).
Steps 2 and 3 run concurrently — they're now explicitly scoped to disjoint
files (`main.css`/homepage JS vs. `demo.css`/`demo.js`), with shared-token
edits deliberately deferred to Step 5. Step 4 needs 1–3 committed first so
its diffs are clean. Step 5 must be serial after 1–4 since it's the only
step touching the shared `components.css`/`tokens.css`. Step 6 is the
integration point.

## Anti-patterns avoided

- Not proposing a framework migration or rewrite (explicitly out of scope).
- Not inventing a branch-per-step/PR-per-step workflow that doesn't match
  how this project has actually been run.
- Not treating "audit" as a rubber stamp — each step has concrete,
  DOM-level fail conditions, not just a checklist to tick.
- Not claiming false parallelism between steps that actually share files.
- Not asking a fresh agent to "re-run" tests that were never committed
  anywhere — every verification step now specifies its own exact DOM
  contract.
