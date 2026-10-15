---
name: kicad-design
description: Hand a design to a human to look at - the live editor with the project loaded, or a self-contained review page that takes located comments back bound to a revision. Use when a design decision needs a human to look at geometry rather than a netlist.
---

# Handing a design over to be looked at

A netlist can be perfectly clean while the drawing is unreadable, and a placement can be
legal while it is unroutable. Neither is visible in a text report: someone has to **look**.
This skill is how that looking happens.

Use it when a placement, routing plan or layout change needs a human decision — anything
spatial that a reviewer must *point at*.

## Choose the instrument, and say which one you chose

Three ways to show a design. They are not interchangeable, and **the tool comes before the
picture of the tool.**

| Instrument | What it is | Reach for it when | What it cannot do |
| --- | --- | --- | --- |
| **The live editor** | the pinned CAD tool started with the project loaded | the reviewer wants to *inspect and measure* | leaves no record of what was asked or answered |
| **The review page** | one self-contained HTML file, built from hashed data | the reviewer must *point at* a place and send a note back | a view, not an instrument — no measuring, no real DRC |
| **A rendered image** | a 3D render, a screenshot, a PDF | *mechanical questions only* — does it fit, do these bodies collide, is this oriented right | shows components and mask, **never the copper** |

That last row is not a lesser instrument, it is the wrong question for state. A render makes an
unfinished board look finished: a dense populated board with hundreds of open nets renders as a
plausible green rectangle, and nothing in the image says otherwise. Routing completeness cannot
be read from it at all, because the copper sits under the mask. **It is the classic artifact that
misrepresents its own state** — and a board with no 3D models has no 3D to render in the first
place.

Starting the editor is one command, so there is no reason to reach for an image instead:

```powershell
& "<kicad>/bin/pcbnew.exe" <board>.kicad_pcb      # .kicad_pro and .kicad_dru load with it
```

Whichever instrument you hand over, name it exactly: **which file, which engine version, and
whether it is the native design or a converted analysis copy** — every number attached to it
belongs to that file and that version, and a reviewer who does not know which one they are
looking at cannot judge it.

## The review page

One self-contained HTML file, generated from real data by a small script, holding a comment
channel back to the agent. No server, no build step, no dependencies; it works from `file://`
and survives being emailed. The reviewer zooms, toggles layers, clicks a location, writes a
note, downloads JSON.

The full method — architecture, the data contract, the comment channel, the honesty rules, the
headless test, and the pitfalls that silently blank a page — is in
[design review pages](references/design-review-pages.md). Two failures worth knowing before you
write a line of it:

- **The model marker must be a whole line replaced by a complete statement.** Injecting JSON
  into `const D=<marker>{...default...}` yields two adjacent objects; the script dies with a
  syntax error and **every panel on the page renders empty** while the console reports an
  exception with an empty message. It looks structurally perfect in the DOM and shows nothing.
- **Everything the page claims must come from a file with a hash.** Never compute a claim in
  the browser, and never type a number into the template.

### Honesty rules — enforce them in the layout, not in prose

A review page is the easiest place in a project to imply success by accident. Bake the limits
into the chrome:

- a status badge saying what the artifact is **not** (`Proposal · not applied`);
- a completion badge driven by the checks — amber "incomplete" vs green, never assumed;
- a **"still required"** list;
- the source hash in the footer, short form, so the page ties to a revision;
- an explicit scope line — *no fabrication, thermal, signal-integrity or 3D qualification is
  implied*;
- conflicts the aggregate numbers hide, surfaced and drawn. An empty body-overlap report can
  still hide an obstruction to retained routing: **a visually clear region is not an empty one.**

### The review loop

A comment channel is what makes this a conversation rather than a report:

1. the reviewer ticks a "mark a comment location" mode and clicks the drawing;
2. the click is converted to model coordinates (`getScreenCTM().inverse()`) and stored in
   `localStorage` under a **version-stamped key**, so a new revision never inherits the old
   revision's notes;
3. "download notes" emits JSON **carrying the source sha256**;
4. the agent ingests that file and knows exactly which revision the comments describe.

Annotate the note positions on the drawing so the reviewer sees their own comments in place.
Gate drag-and-pan on the comment mode being off, or marking a location starts a pan instead.
The hand-off is a manual download; if that friction matters, mirror the notes to a file whenever
a local server is available.

### Test the page; do not eyeball it

Assert exact counts through CDP against headless Chrome, and fail on **any** page exception. A
rendering regression is otherwise invisible until a human opens the file and finds a blank
panel — which is exactly how the syntax-error trap above was found. Record the result as an
artifact so the check is auditable later. `references/design-review-pages.md` carries the
harness rules, including the two that present as the same silent hang.

## Grouped placement, if the design is repeated

Repeated channels or banks must share one arrangement. The governing doctrine is
[repeated circuit placement](../kicad-pcb/references/repeated-circuit-placement.md): build
groups from schematic sheets and pad-to-net roles — reference numbers and nearby coordinates
are not membership tests — anchor one template at each retained connector, and check every
proposed relative position against fixed obstacles **and neighbouring groups at every
location**, because the tightest location sets the shared envelope.

Never make one bank different to bypass an obstacle, and never move a part *between* groups to
make routing close: that changes the arrangement the user approved. If a fix would change it,
quantify the fix and **ask** — that is a decision, not an edit.
