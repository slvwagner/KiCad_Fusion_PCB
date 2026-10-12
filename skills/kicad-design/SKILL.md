---
name: kicad-design
description: Present a design for human review - self-contained review pages, grouped placement cells, and the review loop that returns located comments bound to a revision. Use when a design decision needs a human to look at geometry rather than a netlist.
---

# Presenting a design for review

A netlist can be perfectly clean while the drawing is unreadable, and a placement can be
legal while it is unroutable. Neither is visible in a text report: someone has to **look**.
This skill is how that looking happens.

Use it when a placement, routing plan or layout change needs a human decision — anything
spatial that a reviewer must *point at*.

## The review page

One self-contained HTML file, generated from real data by a small script, holding a comment
channel back to the agent. No server, no build step, no dependencies; it works from `file://`
and survives being emailed. The reviewer zooms, toggles layers, clicks a location, writes a
note, downloads JSON.

The full method — architecture, the data contract, the comment channel, the honesty rules, the
headless test, and the pitfalls that silently blank a page — is in
[design review pages](references/design-review-pages.md). The two failures worth knowing before
you write a line of it:

- **The model marker must be a whole line replaced by a complete statement.** Injecting JSON
  into `const D=<marker>{...default...}` yields two adjacent objects; the script dies with a
  syntax error and **every panel on the page renders empty** while the console reports an
  exception with an empty message. It looks structurally perfect in the DOM and shows nothing.
- **Everything the page claims must come from a file with a hash.** Never compute a claim in
  the browser, and never type a number into the template.

## Honesty rules — enforce them in the layout, not in prose

A review page is the easiest place in a project to imply success by accident. Bake the limits
into the chrome:

- a status badge saying what the artifact is **not** (`Proposal · not applied`);
- a completion badge driven by the checks — amber "incomplete" vs green, never assumed;
- a **"still required"** list;
- the source hash in the footer, short form, so the page ties to a revision;
- an explicit scope line — *no 3D, thermal, signal-integrity or fabrication qualification is
  implied*;
- conflicts the aggregate numbers hide, surfaced and drawn. An empty body-overlap report can
  still hide an obstruction to retained routing: **a visually clear region is not an empty one.**

## The review loop

A comment channel is what makes this a conversation rather than a report:

1. the reviewer ticks a "mark a comment location" mode and clicks the drawing;
2. the click is converted to model coordinates (`getScreenCTM().inverse()`) and stored in
   `localStorage` under a **version-stamped key**, so a new revision never inherits the old
   revision's notes;
3. "download notes" emits JSON **carrying the source sha256**;
4. the agent ingests that file and knows exactly which revision the comments describe.

Annotate the note positions on the drawing so the reviewer sees their own comments in place.
Gate drag-and-pan on the comment mode being off, or marking a location starts a pan instead.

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

## Test the page; do not eyeball it

Assert exact counts through a headless browser and fail on any page exception. A rendering
regression is otherwise invisible until a human opens the file and finds a blank panel — which
is exactly how the syntax-error trap above was found. Record the result as an artifact so the
check is auditable later.
