---
name: design-review-page
description: "Use when rendering a design proposal for human review."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [html, svg, design-review, pcb, feedback-loop, headless-chrome]
    related_skills: [claude-design, architecture-diagram, sketch, external-tool-verification]
---

# Agent-produced interactive design review pages

Use when a design, layout, plan or proposal needs a human decision and prose plus
screenshots won't carry it: board placements, routing plans, panel layouts, schema
changes - anything spatial a reviewer has to *point at*.

The deliverable is one self-contained HTML file, generated from real data by a tiny
script, holding a comment channel back to the agent. The reviewer zooms, toggles
layers, clicks a location, writes a note, downloads JSON. No server, no build step,
no dependencies, renders from `file://`, survives being emailed.

Proven example: a placement preview of a six-layer board — a few MB rendered from
hundreds of parts, covering a multi-part routing trial, reviewed and annotated by the
user.

This is the **mirrored copy** of the review-page pattern. The maintained doctrine — including
*which* instrument to hand over at all, and why a rendered image is not one — is
`../kicad-design/SKILL.md`; this copy's own assets are `scripts/review_browser_check.mjs`, `scripts/review_finding_location_check.mjs` (selecting a located finding must move the view inside its bounds, draw its rings and markers, and throw nothing), `scripts/review_3d_screenshot.mjs` (3D view capture: switch mode, wait for real geometry, never a bare timer), `scripts/review_task_flow_check.mjs` (assignment must work on the SERVED page: assign to me / assign AI with instructions / ignore with message each survive a full reload through the page's own UI; needs the served `http://` URL, since a `file://` page has no task API to wire to; it restores every touched row at the end — the queue the reviewer opens is as it was found) and
`templates/review_page.html`, which that doctrine points back to. The same template/marker
contract also drives the packaged release-review page (`src/kicad_fusion/review/assets/`).

## Architecture: template + renderer + data blob

Three parts; only two are code, and the template is the large one.

| Part | Size | Role |
|---|---|---|
| `*_preview_<date>.html` | ~20 KB | Hand-written template: CSS, SVG renderer, review UI, one placeholder |
| `*_preview_<date>.py` | ~3 KB | Renderer: read source data → build model JSON → substitute into template |
| `test_*_preview_<date>.mjs` | ~6 KB | Headless-Chrome test asserting the generated page renders |

The template carries a placeholder; the renderer does a literal substitution:

```python
template = (Path(__file__).with_name('review_template.html')).read_text(encoding='utf-8')
data = {...}                                    # geometry + checks + review state
blob = json.dumps(data, separators=(',',':')).replace('</','<\\/')
marker = '/*__MODEL_LINE__*/'                   # sits on its OWN LINE in the template
assert marker in template, 'template lost its model marker'
out = ROOT / 'deliverable/review-page.html'
out.write_text(template.replace(marker, 'D = ' + blob + ';'), encoding='utf-8')
```

Three details that are easy to get wrong. All three fail silently, and the first blanks the
whole page:

- **The marker must occupy a whole line and be replaced by a complete statement.** The
  template pairs it with a default so the file still loads if opened unrendered:
  ```js
  let D={recipe:{},variants:{},checks:{},review:{}};
  /*__MODEL_LINE__*/
  ```
  Injecting into an *expression* position instead — `const D=/*__MODEL__*/{...default...}` —
  produces `const D=<blob>{...}`: two adjacent objects, a **syntax error**, and every panel
  on the page stays empty while the console reports an exception with an *empty message*.
  This was found the hard way; a page can look structurally perfect in the DOM and render
  nothing at all.
- `separators=(',',':')` — compact JSON; the default adds ~30% whitespace to a payload that
  is megabytes.
- `.replace('</','<\\/')` — without it, any `</script>` inside the data terminates the tag
  early and the page dies silently.

**Keep the marker out of the template's HTML comments.** A blanket `str.replace` hits *every*
occurrence, so a comment that mentions the marker gets the entire blob injected into it —
it looks harmless, but it duplicates megabytes and can end the comment early on a `-->`
inside the data.

Regenerating swaps the data only; the template never changes.
page cheap to re-issue whenever a proposal moves.

## The data contract

Everything the page claims must come from a file on disk with a hash. Nothing is
computed in the browser.

```js
D = {
  recipe: {source, source_sha256, schematic_sha256, anchors, maps},  // provenance
  before: {...}, after: {...}, trial: {...},   // geometry variants, one shape
  checks: {...},   // written by a VERIFIER - every number the page displays
  review: {...}    // written by a DECISION file - approvals, with a date
}
```

- `checks` is produced by a **separate verification script**, never by the renderer.
  The page is a view of evidence, not a source of it.
- `review` is how an approval reaches the page: `review.grouping_concept_approved`
  renders an approval line with its date. An approval is recorded *separately from*
  and *without implying* completion.
- Keep `before` / `after` / `trial` in one shape so a single render function draws
  all three.

## The comment channel

This is what makes it a conversation instead of a report.

- The reviewer ticks a "mark a comment location" mode; the click handler converts
  client coordinates to model coordinates with `svg.getScreenCTM().inverse()` and
  stores `{point: {x, y}, text, view}`.
- Notes live in `localStorage` under a **version-stamped key**
  (`'<project>-placement-notes-<date>'`) so a new revision does not inherit the
  previous revision's notes.
- "Download notes" emits JSON **carrying `source_sha256`**, so the agent can prove
  which revision the comments were made against.
- Annotate note positions on the drawing (numbered dots) and re-render on every
  change, so the reviewer sees their notes in place.

The hand-off is a manual download. If that friction matters, mirror the notes to a
file whenever the agent has a local server available.

## Honesty rules - enforce them in the layout, not in prose

A review page is the easiest place in a project to accidentally imply success. Bake
the limits into the chrome:

- A status badge saying what the artifact is **not**: `Proposal · not applied`.
- A completion badge driven by `checks` - amber "incomplete" versus green, never
  assumed. If a trial connects 40 of 49 nets, say `40 / 49` on the front page.
- A **"still required"** list of the steps that remain.
- The source hash in the footer (short form), tying the page to a revision.
- An explicit scope disclaimer: *"No 3D, thermal, signal-integrity or fabrication
  qualification is implied."*
- Surface the conflicts the aggregate numbers hide. A "0 overlaps" body check can
  hide obstructions to retained routing - overlay them and mark them, because a
  visually clear region is not an empty one.

## Test the page, do not eyeball it

Assert exact counts through CDP against headless Chrome. A rendering regression is
otherwise invisible until a human opens the file and finds it broken.

See `scripts/review_browser_check.mjs` for a working harness. The rules it encodes:

- **Use a throwaway profile** - `mkdtemp` under a scratch dir, passed as
  `--user-data-dir`. Never the user's profile: that respects their working browser
  and keeps runs reproducible.
- `--headless=new --disable-background-networking --disable-component-update
  --no-first-run`, and `--remote-debugging-port=0` then read `DevToolsActivePort`
  for the real port.
- Poll for readiness on a **content** condition
  (`querySelectorAll('.part').length === N`), never a fixed timer.
- Collect `Runtime.exceptionThrown` and fail on any.
- Assert control *behaviour*, not just initial render: toggle a checkbox, re-query,
  assert the count changed.
- Record the outcome to a JSON artifact
  (`{browser, parts, trial_parts, errors, passed}`) so the check stays auditable.

## Pitfalls

- **Escape every interpolated value.** All text reaching the DOM goes through an
  `esc()` helper covering `& < > " '`. Net names and part values come from
  user-supplied CAD files.
- **Payload size.** Geometry JSON dominates; a 594-part board is already ~4 MB. Past
  roughly that, externalise the data as a sibling `.json` and `fetch()` it (which
  then needs a server or `--allow-file-access-from-files`), or accept the size and
  keep `file://` working. Decide deliberately rather than discovering it.
- **Two faces, one coordinate system.** Bottom-side parts are drawn in top-view
  coordinates (negate y). Label it in the UI ("Bottom · top-view coordinates") or
  reviewers misread the mirrored layout.
- **Each 3D layer shows on its own face.** The engine's interactive GLB has no
  opaque slab: the translucent mask sheet is the board's visible surface and
  occludes nothing (`depthWrite: false`), so with no correction each face
  displays *both* silkscreen layers — the far face's legend readable mirrored
  through the board. The display-only fixes are mechanical: the mask sheet
  writes depth (it becomes the board's occluder), silk ink pins above it by
  `renderOrder` (three.js otherwise sorts transparents by view depth and the
  full-face mask composites over the legend), and body colour is calibrated
  against rendered pixels, not hex intent. A display pass may recolour or
  reorder in the viewer; the bound GLB bytes stay untouched — the served model
  and the hash-checked link must never diverge. Full mechanisms and re-check
  commands: `docs/findings.md` ("The glTF mask paints silkscreen out…").
  Body/layer *controls* ride the same merge: bucket per (component|board)
  group — the >=80%-of-board-extent test separates them (measured gap:
  biggest component 34%) — so a toggle is one `visible` flag; anything that
  must address a single instance runs against the unmerged tree.
- **Serve a hash-bound page only from the review server.** The page's download
  guard fetches `/health` and refuses downloads from a host that cannot answer
  it — but a plain file server does worse than an offline banner: its 200 at
  `/` carries no cache control, the browser treats it as fresh for hours, and
  from then on *every* recovery click resolves from cache and repeats the
  superseded claim. `review serve` alone is the correct host (`no-store`
  everywhere, `/` = 302 to the published pointer, saved preparations answer
  302/410); the guard's recovery click additionally busts its own cache by
  navigating a fresh `?open=` URL. And a running server is frozen code: it
  answers with the handler compiled into it at start, so server-side changes
  (a new endpoint, a changed contract) are invisible until the serve process
  is restarted — the reviewer's "I rotated and no API received it" symptom
  was exactly a live server predating its API (measured 2026-10-31).
- **Retire bound evidence loudly when the page stops displaying it.** A record
  nobody consumes anymore is not inert — it is stale evidence that a later
  session can mistake for current. When the rendered still views were retired
  in favour of the interactive GLB (a viewer nobody displays a still alongside;
  a hash-pinned PNG chain adds nothing to the model link), the preparation
  began *rejecting* any views3d record that still binds stills, forcing the
  producer to regenerate — instead of quietly skipping a field and letting the
  unused render ride along (measured, 2026-10-31: the silent alternative was
  the `views` field kept "supported" and dead at once).
- **Scene-build cost is O(n) or the load reads as a hang.** The engine's GLB
  carries ~50k one-node-per-body meshes; anything quadratic in that count
  (a per-mesh probe that re-walks the subtree, a per-geometry flatten where
  the bucket stays indexed) turned a 15 s load into 86 s, and a bare
  "Loading…" with no phase output read as a broken page. The display rules
  that held: classify per top-level node once and keep membership in a Set;
  merge indexed buckets in place (a per-geometry flatten triples vertex
  memory); report the real phases — download percent, building, loaded —
  and *assert the finished state* in the browser check, so a stalled load
  fails the gate instead of hiding behind a spinner. "Displayed" is
  pixel-level (colour diversity + edges in the canvas region); `readPixels`
  after the frame returns a cleared buffer and proves nothing.
- **Per-instance identity must survive the merge; viewer edits stay proposals.**
  A merge that buckets only by material welds same-material instances into
  one mesh and makes "which component did I click" unanswerable afterwards.
  Keep one group per instance (named by the exporter's node reference) with
  only its child meshes merged inside it; board sheets stay a single bucket --
  the draw-call delta of the finer grouping is noise once the pass is O(n)
  (measured 2026-10-31). A highlight must never tint a shared material; draw
  a bounding outline and name the reference instead. When a viewer gesture is
  meant to *fix design intent* (an orientation wrong by 90 or 180 degrees),
  it has to propagate to every instance of the same model -- carry the
  kinship in from the pipeline as a hash-bound `{ref: family}` sidecar, and
  pivot the preview at the pin-pair centre, NOT the model origin
  (reviewer-caught 2026-10-31: stock models carry origins off the pin pair
  -- a CP_Radial elco's origin sits on lead 1 -- so the engine-correct
  model-origin pivot, faithfully previewing the `rotate` triple, still
  walked the pins up to 5 mm off their copper; what "the rebuild does"
  and what "the user means" are different pivots, and the file edit must
  fold the pin-centred rotation into the offset to make them agree). The
  pivot points ride the sidecar in board millimetres and the viewer
  calibrates the board->GLB map by least squares over their correspondence
  with the node positions, so no axis convention is trusted that the bytes
  have not confirmed. The gesture posts its edit record to the page's own
  review server, bound to the hash of the model the page actually serves
  (a post made against a superseded model is refused -- stale preview must
  not read as fresh intent, and the applying round should never have to ask
  a reviewer to ferry files); the durable edit lands in the pipeline's
  input record and the rebuild proves it. A viewer-only edit is labelled
  preview, and the page never implies otherwise.
- **A renderer's rotation law must be KiCad's, not mathematics'.** File-frame
  point rotation follows `RotatePoint` (`libs/kimath/src/trigo.cpp`, blob
  b63e304 @10.0.6): `x' = x*cos + y*sin ; y' = -x*sin + y*cos` — positive
  angle reads counter-clockwise on the y-down board. The textbook CCW matrix
  is its inverse and draws every 90/270-degree footprint mirrored — on the
  live board this surfaced as "the connectors' silk is rotated" because
  terminal blocks sit at −90 along the edge; 0/180-degree parts look fine, so
  a fixture whose expectation you derived from your own helper never catches
  it (reviewer-caught 2026-10-31). Adjudicate any coordinate convention twice:
  the engine source AND one real landmark diffed against the design's
  original bytes (an Eagle-chain check of a rotated part's silk landed the
  verdict in one measurement).
- **Component bodies are closed outlines, never courtyards.** The body layer
  is the footprint's Fab (the import's mapping of the source tool's
  documentation drawings — 73/77 of the live board's packages carry them, as
  closed `fp_line` LOOPS, not polys: a surveyor that counts only `fp_poly`
  reports "no bodies" — a counter that cannot see the shape reports absence
  wrongly). Polygonize closed line loops; circles below 0.785 mm² are pin
  markers, not bodies; use closed silk loops as body only for named, reviewed
  fallback packages; a CrtYd rectangle is an assembly clearance zone and must
  never fill as a body. Render filled bodies under the silk, and make the
  part's hit region the body shape (a bbox hit covers the part's own pads).
- **Zoom/pan must not fight the comment click.** Gate the drag handler on comment
  mode being off, or marking a location starts a pan instead.
- **Do not let the page become the spec.** It renders a proposal; the source CAD file
  and the verifier stay authoritative.
- A large regenerable page is usually better gitignored; commit it only when the
  rendered page *is* the reviewable artifact of record.

- **The data blob's `schema_version` is a display gate; verify it without mutating
  the page.** The page shell unhides `#board-view` only when the embedded blob
  declares `schema_version: 1` at its TOP level — a cleanup that removes a
  stray-looking duplicate key can remove the gate's fuel, and the whole 2D
  section stays `hidden` while every count, test and census stays green
  (reviewer-caught 2026-10-31). Pin the key with a contract test, and *never*
  accept a browser probe that force-unhides elements before measuring: an
  instrument that mutates the page under test reports the page it created, not
  the one it was served. Verify display state on a fresh load, untouched
  (`tests/browser/probe_2d_visibility.mjs`).
- **Board-artwork fidelity beats convenience, and the CSS must know every shape.**
  Draw real geometry: closed Edge.Cuts loops (refuse an open outline rather
  than invent a bounding rectangle — the gate caught a real corner gap on the
  first live board), true mask apertures, native SVG primitives for round pads
  (circle/stadium/roundrect-rx so round stays round at any zoom), THT drills on
  both faces, via annuli restored, and a `verification` record disclosing
  sources and approximations. Never draw a bounding box as a component body:
  it covers the part's own pads and hides the artwork (612/612 were such
  rects on the live board). When a producer starts emitting a new shape, a
  stylesheet that only matched the old shapes silences it — every emitted
  element kind needs a matching rule.
- **Pad roundness has two laws that both fail quietly.** The engine's
  roundrect radius is `ratio × min(size)` (`PADSTACK::RoundRectRadius`,
  `pcbnew/padstack.cpp`, tag 10.0.6 — ratio 0.5 IS a full circle, reviewer-
  caught on the 196-ball BGA 2026-10-31 when its apertures drew as rounded
  squares); the halved form `(min/2) × ratio` under-rounds every roundrect
  pad by 2×. And a mask aperture grown by `solder_mask_margin` must grow its
  CORNER RADIUS by the margin (capped at `min(w',h')/2`): growing only the
  extents turns a round land into a rounded square — the offset of a fully-
  round pad is a bigger circle, which is what the fabricator etches. Verify
  footprint data against the design's original file with a name-paired pad
  audit (the live board measured 2051 pad pairs, zero real mismatches — the
  defect was always the render, and proving that FIRST kept a board defect
  from being invented into the board file).

- **Extracted 3D models must be written in the engine's compose law, measured
  by probe.** The 3D engine composes a model file as: top — file x identity
  into board x, file y *negated* into board-y, file z identity into up, model
  origin parked at the F.Cu face (up 1.595 on a thickness-1.6 stack); bottom —
  node rotation Rx(pi), file z *negated* into up, file y kept, origin at the
  B.Cu underside (−0.085). So `top def = (x_s−ax, y_s+ay, z_s−1.595)` (pure
  translation) and `bottom def = (x_s−ax, −y_s−ay, −z_s−0.085)` (Rx(pi) then
  translate). Measure it with a three-box probe STEP on one top and one bottom
  footprint (distinct coordinate ranges per axis), never derive it: three OCCT
  traps await — `Multiplied` composes `this ∘ T` (argument applies first),
  `SetMirror(gp_Ax1)` is a pi-rotation about the axis line (planes need
  `gp_Ax2`), and a wrong-axis mirror negates x while z looks perfect — which
  reads as "off-board, mirrored, contact tests still green". Model-origin up
  values and the board thickness they track are stack observables (a 1.6 vs
  1.5 mm mismatch was compensated by measurement and disclosed, not silently
  patched into the board).
- **A placement law verified only against your own placements proves nothing.
 ** Law and model producer written against each other can cancel each other's
  error and pass pins-in-holes with everything misplaced. The independent
  surface is the engine-rendered BOARD: the GLB's pad prims carry the engine's
  own footprint convention. Compare candidate laws against those prims (per
  asymmetric feature — a mounting tab, a pin-1 marker — symmetric pad sets
  cannot vote on mirror signs), and where the sign is unmeasured say so and
  refuse to guess rotations.
- **The Fusion STEP decides what a model can claim; classify before you
  cluster.** np_thru pads have no metal anywhere in the export (the holes live
  in the slab) — exclude them by name with the reason recorded, or mounting
  holes read as missing pins. Flat solids (dz ≤ 0.05 mm) at either slab face
  are the board's own copper/mask/silk films (one 26.6 × 6.3 × 0.035 island
  masqueraded as a component body spanning two connector sites) — never claim
  them into a family. And bodies sit far from their pads (measured: 11.4 mm
  centre offset on terminal blocks) — a pads-window-only claim silently
  yields pin-only families; claim in two stages (tight window, then real
  solids dz > 0.5 and ≥ 2 mm across by nearest origin within a measured-and-
  reported cap), and print absorptions in the run log so a steal is visible.

- **Decode the copper-scope dialect before modelling obstacles.** An
  Eagle-converted board writes THT pads `(layers "*.Cu" "*.Mask")`, and the
  engine compresses a both-faces zone scope to the literal `"F&B.Cu"`; both,
  kept verbatim, match no concrete layer -- the pad or keepout vanishes as an
  obstacle and routes cross it into shorts / keepout violations
  (items_not_allowed). Expand `*.Cu` from the board's declared copper table
  at parse time (pads), and expand `F&B.Cu`-form zone scopes; a footprint
  keepout zone's outline is ABSOLUTE board coordinates, never
  anchor-relative -- adding the footprint's anchor a second time teleports
  it off the board and the route crosses a live keepout. Gate behaviour is
  the referee here: violations whose classes are non-silk
  (shorting_items, solder_mask_bridge, items_not_allowed) reject a candidate
  even when the unconnected count falls; silk classes grow legitimately and
  stand outside the gate.

## The combined board + release page: one document, four contracts

The packaged page (`src/kicad_fusion/review/assets/`) is no longer just the
board artwork viewer. The current shape — adopted wholesale from the sibling
review platform, provenance in `vendor/PROVENANCE.md` — is one document with
four cooperating contracts, and every one of them was load-bearing in a probe:

- **The board artwork section** — `.note` scope block, artwork toolbar,
  `#layers` and `#pour-panel` fieldsets, `<main>` with a bare stage section
  first and `.review-sidebar` after, tooltip after `<main>`. The modules move
  these pieces: `findings_labels.js` relocates `#top`/`#bottom` into a
  `#board-face-controls` it creates itself, and `display_controls.js` then
  moves the toolbar in and lifts `#layers`/`#pour-panel` into the sidebar it
  builds. Consequence: a page-side element those moves require must exist in
  the markup, and the load order `... findfinding labels -> display controls`
  is part of the contract, not an implementation detail.
- **The release-checklist section** — a skeleton (`release_checklist.html`,
  ids prefixed `prep-`) rendered entirely by an adopted module
  (`preparation_renderer.js`) from its own blob at
  `<script type="application/json" id="preparation-data">`. Its data
  (`page.py::preparation_data`) is filled honestly from what the build
  actually measures: undeclared release aspects stay empty or `Not reviewed`,
  never faked; component assignments inert without the tasks API degrade to
  visible honest text, not silent no-ops.
- **The review header** — a sticky bar built by `review_header.js` from the
  `.page-heading` children (title, artwork-notes, navigation, theme toggle),
  height measured with a ResizeObserver into `--review-header-height` so the
  sidebars and scroll targets clear it. The module is verbatim; do not
  reimplement a header beside it.
- **The serving contract** — the download guard's `/health` check carries the
  platform's own service name; the page must be served by the review server
  (see the server-servicing law below), and the guard's service constant is a
  per-platform adaptation, recorded in provenance.

**Adoption fails one crash deep, and style is not exempt.** A single missing
DOM id in the first module of a script block throws and kills every later
module in that block: the workspace lost sidebar, grid and face controls with
nothing visible but a console exception. And a page can render with zero
exceptions and *no styling* when the adopted module's stylesheet is incomplete
(the sibling's release-card styles live in its builder's STYLE string, not
beside its modules — the release section drew as flat text until those were
adopted too). The acceptance test for an adoption is therefore both
instrumented and visual: CDP screenshot probes of top release and 3D regions
+ `Runtime.exceptionThrown` must be EMPTY, + the key cards assert present and
styled (`release_section: false` in a probe is a defect, not a cosmetic
report). Full mechanism in `docs/findings.md`.

**A whole-line marker never lives inside a `<script>` element.** A marker
whose replacement carries its own `</script>` (the preparation blob, anything
inlining JSON) must be placed on a markup line of its own: the injected block
terminates the enclosing script at its first terminator, and everything after
it escapes the script context. The resulting `Unexpected token '<'` is also
invisible to a per-script syntax check, whose own extraction splits at the
same wrong terminator. Always re-check the BUILT page's inline scripts as the
browser sees them (`application/json` blocks excluded).

**The workspace grid's `display:grid` is page CSS, not module CSS.** The
adopted display-controls stylesheet only sets `grid-template-columns` on
`main.board-review-layout`; without the page's own base `main{display:grid}`
rule the sidebar stacks full-width above the board. Keep the base rule
*weaker* than the module's selectors (element selector, never an id, which
would beat every adopted template) -- measured 2026-11-01 on the prepared
page.

## The 3D model's shape and orientation are evidence too

The interactive GLB is derived evidence and gets the same scrutiny as any
download: a wrong shape or a mirrored frame is a wrong review.  Three
measured laws (2026-11-01, cartridge trial):

1. **Duplicate Edge.Cuts shapes kill the board silhouette.**  A cutout
   drawn both board-level and inside its footprint makes `pcb export glb`
   fall back to the outline's bounding rectangle, silently ("Board outline
   is malformed").  The derived board drops the board-level duplicate
   -- the footprint-carried ring is the design intent (`review/derived3d.
   py::dedupe_edge_cuts`).
1a. The whole chain is automated: `kfr review board3d --root <project>` --
   bound board by contract sha, derive + dedupe, engine export,
   features/optimize/mirror, sidecar + honest rows, record + input
   re-pin.  Run it instead of re-assembling the steps per hand;
   `prepare` threads the record's rows and the page serves them.
2. **The export frame is mirrored vs the page.**  glb z = +pcb y, the 2D
   svg draws y flipped: no camera rotation undoes a mirror, so z is negated
   in the vertex data (`mirror_gl_z`) -- baking, because the page's viewer
   flattens the model's vertex data and a root-node scale never reaches the
   render.
3. **Camera presets are measured, not assumed.**  With the mirror baked:
   top presets at azimuth +pi/2, bottom at -pi/2; verified by projecting
   board +x/+y to screen per preset against the 2D page's landmarks.

And the rows the rotation card rotates with: when the views3d record
carries `rows` (a producer that measured glb-space pivots), the page serves
them verbatim; absent rows are synthesized honestly empty (statuses kept,
pivots never guessed).

## Working example

The shape of it, in three steps — none of them date-stamped, because a one-off script
named for the day it was written is not a pipeline:

```bash
python verify_<proposal>.py            # -> checks JSON
python <preview>.py <trial.brd>        # -> the page
node   test_<preview>.mjs              # -> proves it renders
```

The proposal record carries the measured scope, the unfinished nets and the
retained-route conflicts; the page *displays* those numbers rather than re-deriving
them.

## The model map speaks `path` or `stock`

`kfr review board3d` refuses any `model-map.json` entry that carries neither
`path` (project-relative or absolute) nor `stock` (under the KiCad install's
`3dmodels` tree): a model the GLB cannot load must fail loudly, not drop the
placement silently.  Platform copies of the map may speak an extra vocabulary
(`trail`): translate to `project-relative path` in the data file, never teach
the loader the extra field name.  Re-run the 3D chain whenever the bound board
changes — the views bind by board sha.
