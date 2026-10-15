# Design review pages

A single self-contained HTML page that shows a design and takes located comments back. No
server, no build step, no dependencies; it works from `file://` and survives being emailed.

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
  views:    [minX, minY, width, height],     // SVG viewBox, computed from the geometry
  variants: {name: {lines, vias, parts}},    // geometry to draw; one shape for all variants
  opens:    [{pad, net, layer, x, y, nearest_mm, maze:{result, step, nodes}}],
  controls: {note, verdict, rows:[{instrument, sound, detail}]},
  checks:   {stats, note, required:[]},
  options:  [{pad, net, fix, blocker}]
}
```

- `checks` must come from a separate verification step, never from the renderer. The page is a
  view of evidence, never a source of it.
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
