# Design review pages

A single self-contained HTML page that shows a design and takes located comments back. No
server, no build step, no dependencies; it works from `file://` and survives being emailed.

This file is the **review-page instrument**. `../SKILL.md` says which instrument to hand over at
all — the live editor, a page, or nothing that is merely a picture of the board — and this one is
right when the reviewer has to *point at* something and send a note back.

Proven pattern — and the pitfalls below are the ones that actually cost time.

## Architecture: template + renderer + data blob

Three parts, and only two of them are code. The template is the big one.

| Part | Size | Role |
| --- | --- | --- |
| `*_template.html` | ~15 KB | Hand-written template: CSS, SVG renderer, review UI, one model marker |
| `render_*.py` | ~10 KB | Renderer: read source data, build the model, substitute into the template |
| `*_review.html` | grows with geometry | The generated page |

```python
template = Path(".../<board>_review_template.html").read_text(encoding="utf-8")
model = {...}                                   # geometry + checks + review state
blob = json.dumps(model, separators=(",", ":")).replace("</", "<\\/")
marker = "/*__MODEL_LINE__*/"                   # sits on its OWN LINE in the template
if marker not in template:
    raise SystemExit("template lost its model marker")
out.write_text(template.replace(marker, "D = " + blob + ";"), encoding="utf-8")
```

The template pairs the marker with a default, so the file still loads if it is opened before
being rendered:

```js
let D={recipe:{},variants:{},opens:[],controls:{},checks:{},options:[]};
/*__MODEL_LINE__*/
```

Regenerating swaps the data only; the template never changes. That is what makes the page cheap
to re-issue when a proposal moves.

## The data contract

Everything the page claims must come from a file on disk with a hash. Nothing is computed in
the browser, and no number is typed into the template.

```js
D = {
  recipe:   {source, source_sha256, fixture, fixture_sha256, options_source, options_sha256},
  views:    [minX, minY, width, height],     // SVG viewBox: frame the *content*, not the outline
  variants: {name: {lines, vias, parts}},    // geometry to draw; one shape for all variants
  opens:    [{pad, net, layer, x, y, nearest_mm, maze:{result, step, nodes}}],
  controls: {note, verdict, rows:[{instrument, sound, detail}]},
  checks:   {stats, note, required:[]},
  options:  [{pad, net, fix, blocker}]
}
```

- `checks` must come from a separate verification step, never from the renderer. The page is a
  view of evidence, never a source of it.
- An approval reaches the page through a **separate decision file**, drawn as an approval line
  with its date. Record it *separately from* and *without implying* completion.
- Anything transcribed by hand (an option list, a class column) must name its source file **and
  its hash**, and be labelled as transcribed on the page itself.
- Keep the geometry variants in one shape so a single draw function handles all of them.

## The comment channel

This is the part that makes it a conversation rather than a report.

- The reviewer ticks a "mark a comment location" mode; the board click handler converts client
  coordinates to model coordinates with `svg.getScreenCTM().inverse()`.
- Notes live in `localStorage` under a **version-stamped key**, so a new revision never
  inherits the old revision's notes.
- "Download notes" emits JSON **carrying the source sha256**, so the agent can prove which
  revision the comments were made against.
- Annotate note positions on the drawing (numbered dots) and re-render on every change.

## Honesty rules — in the layout, not in prose

- A status badge stating what the artifact is **not** (`Diagnosis · no copper changed`).
- A completion badge driven by `checks`, never assumed — and an alarm badge when an instrument
  is suspect, because that changes whether the page's own numbers may be believed.
- A **"still required"** list.
- The source and fixture hashes in the footer, short form.
- An explicit scope line: *no fabrication, thermal, signal-integrity or 3D qualification is
  implied*.
- Surface what aggregates hide. A "0 overlaps" body check can still conceal an obstruction to
  retained routing — draw it, because a visually clear region is not an empty one.

## Draw the board, not just the parts

A board preview is judged on its copper, so draw the copper per layer:

- One toggle and one legend entry **per copper layer**, named (`Top`, `Inner 1`, … not bare `1`),
  each redrawing exactly that layer's geometry. Assert that switching one layer off moves the count
  by *that layer's own* count — a toggle that does nothing must not be able to pass.
- Pours translucent and underneath, tracks and vias over them, parts on top and translucent
  (opacity near .3). **Opaque part bodies hide the routing, which is the thing under review.**
- A face control that maps the stack honestly. With non-consecutive layer numbers the top copper is
  not simply layer `1`, so derive the faces from the board's own layer setup rather than assuming.
- **Frame the content, not the board outline.** A variant whose parts are parked off-board — a tray
  awaiting placement — must still be visible. Clamping the viewport to the outline crops exactly the
  material the reviewer needs, which is the same failure as showing a subset.

Every piece of it comes from the board file: wires, vias and pours, each with its own layer and
width. If the page draws a track it did not read, the page is inventing.

## Test the page; do not eyeball it

Assert exact counts in a headless browser and fail on **any** page exception:

- use a **throwaway browser profile** (`mkdtemp` under a scratch dir, passed as
  `--user-data-dir`) so the user's own browser is never touched;
- `--headless=new --disable-background-networking --no-first-run`, then read
  `DevToolsActivePort` for the real debugging port;
- poll for readiness on a **content** condition (an expected element count), never a timer;
- collect `Runtime.exceptionThrown` and fail on it — note that a syntax error can arrive with
  an *empty message*, so treat "an exception happened" as failure, not "an exception with text";
- assert control *behaviour* too: toggle a checkbox, re-query, assert the count changed;
- assert the drawn content's bounding box lies **inside** the viewBox, for every variant — a viewport
  that clips the board is a one-line check here and an invisible bug anywhere else;
- write the result to a JSON artifact so the check is auditable later.

## Pitfalls

- **The model marker trap.** The marker must be a whole line replaced by a complete statement.
  Injecting into an expression position — `const D=<marker>{...default...}` — produces two
  adjacent objects, a syntax error, and **every panel renders empty** while the DOM still looks
  structurally correct. This is the single most expensive mistake in this file: the page loads,
  reports a title, and shows nothing.
- **Keep the marker out of HTML comments.** A blanket `str.replace` hits *every* occurrence, so
  a comment mentioning the marker gets the whole blob injected into it — it duplicates
  megabytes and can end the comment early on a `-->` inside the data.
- **Escape every interpolated value** (`& < > " '`). Net names and part values come from
  user-supplied CAD files.
- **Escape `</` in the injected JSON** (as `<\/`) or a `</script>` inside the data terminates
  the tag early and the page dies silently. Use `separators=(",", ":")` as well: the default
  adds about 30% whitespace to a payload measured in megabytes.
- **Payload size.** Geometry dominates: a 594-part board is already ~4 MB. Past roughly that,
  externalise the data as a sibling `.json` and `fetch()` it (which then needs a server, or
  `--allow-file-access-from-files`) — or accept the size and keep `file://` working. Decide
  deliberately.
- **Zoom/pan must not fight the comment click.** Gate the drag handler on the comment mode
  being off, or marking a location starts a pan instead.
- **Two faces, one coordinate system.** Bottom-side parts are drawn in top-view coordinates
  (negate y); say so in the UI ("Bottom · top-view coordinates") or the mirrored layout gets
  misread.
- **Don't let the page become the spec.** It renders a proposal; the source CAD file and the
  verifier remain authoritative.
- **A geometry field is not always one shape.** A per-part field such as `pads` is a *list* of
  polygons. Feeding the list to a single-shape renderer does not throw — it builds a malformed path
  that draws somewhere arbitrary, which reads as a layout problem rather than a code one. Render each
  item, and let the bounding-box assertion above catch what that misses.
- **Chrome will not start with a relative `--user-data-dir`.** Pass an absolute path (a temp dir
  under a resolved directory); given a relative one it never writes `DevToolsActivePort` and the test
  waits out its timeout for no stated reason.
- **Drain the browser's stderr.** Piping it and never reading fills the pipe and deadlocks Chrome
  before it opens the debugging port — the same hang, a different cause. Attach a reader, or ignore
  the stream.
- **Clean up the browsers you spawn.** A killed test can leave its headless instances behind; kill by
  matching the command line, never by process name, or the reviewer's own open browser goes with them.
- **A regenerable page is usually better gitignored.** Commit it only when the rendered page *is* the
  reviewable artifact of record.

A working harness and a starting template live in the sibling skill
`../../design-review-page/` (`scripts/review_browser_check.mjs`, `templates/review_page.html`).
Copy them rather than re-deriving the CDP plumbing; the traps above are what they already encode.
