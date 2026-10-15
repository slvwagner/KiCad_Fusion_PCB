---
name: review-artifact-verification
description: "Use when machine-made work goes to a human to decide."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [review, verification, fidelity, agent-output, human-decision, evidence]
    related_skills: [design-review-page, external-tool-verification, agent-commit-hygiene, learnings-recorder]
---

# Keeping a review artifact honest

Use when something a machine produced is about to go to a human for a decision — a generated page, a
report, a status summary, an export or fabrication package — and again **before you relay anyone's
claim about it**, including a subagent's or a CLI agent's own summary.

The failure mode is not a broken artifact. It is an artifact that **misrepresents its own state**,
and a reader who is being entirely reasonable when they conclude the work was not done.

Sibling, not duplicate: `design-review-page` covers *how to build* an interactive review page
(template + renderer + comment channel + headless test). This covers *whether what it shows and
claims is true*, which applies to any artifact, interactive or not.

## Ten failures, all observed in a single session

### 1. It lands on the wrong state

If the artifact's default view comes from `Object.keys(data)` or the first row of a table, it lands
on whichever key the generator wrote first — and when that is the *before* state, the reviewer's
first impression is of an empty artifact.

Measured case: a placement page whose default variant held **0 of 289 parts on the board** while the
completed placement held **588/588 inside the outline**. The verdict was *"most of the IO components
are not placed inside the PCB, nothing has been done … this is not accepted"* — a finished
deliverable rejected over its own landing state. A second page, same session, opened on `old
(grouped)` instead of the spread:

- **Declare the default explicitly** by name (`default_variant`), never positionally.
- **Assert the landing state in the automated test.** A test that counts drawn elements passes
  identically on both states, so counting cannot catch this.
- **Label the landing choice** in the UI, so the reader knows a comparison exists.

### 2. It measures presence, not the property under judgement

"The parts are on the board" and "the groups are arranged" are different claims. A check for the
first passes while the second fails, and an artifact can hold every element, at the right
coordinates, and still be *"placed all over"* — a correct reading that a presence check called green.

Name the property the human is actually judging and measure it. Example that worked: **own-share** —
of the parts inside a group's own bounding box, the fraction belonging to that group
(`own / (own + other groups' parts in that box)`). Scattered groups get enormous boxes and tiny
shares, so the number tracks what the eye sees: 18 groups, average **59.2%**, **seven below 50%**,
worst **6.3%** over 4,541 mm² for 24 parts.

Then **draw the metric on the artifact** — each group's box labelled with its share — so the reader
judges from the artifact instead of cross-referencing a table. And give any rework instruction a
numeric bar: "arrange the groups" is not checkable, "≥80% own-share for every group" is.

**Convert a vague reviewer instruction into a measured target.** *"We could move some more components
to the left to -X, we still have uncrowded space there, so use it"* became checkable by splitting the
marked region down its middle and measuring occupancy: **west half 24.5 % occupied / 209 mm² free**
against **70.2 % / 83 mm² east** — **2.9× emptier west** — with the agent's median part at x 34.4 and
only 23 of 68 placed roles west of the midline. The brief then carried a number ("shift roles west
until the two halves' occupancy is within ~10-15 %") rather than a nudge. Measure the space before
asking for it to be used; the reviewer's impression and the arithmetic should agree, and when they do
the instruction stops being arguable.

### 3. It publishes a claim nobody re-derived

A generated page stated *"32 vs 28 nets close and **none regress**"*. Re-reading the two route-test
files per net: baseline 28/50 closed, spread 32/50 closed — the **+4 was real** — but it was **8
newly closed against 4 regressions**. A net delta hid four losses, and the page called it
regression-free.

- **Compare sets, not totals.** Aggregate deltas are the natural place for a swap to hide.
- **Carry a `regressions` field** in the evidence, so a delta can never mask one again.
- Re-derive **every** number before shipping or relaying it, including numbers that flatter the work
  you wanted to succeed. A number that good is a bug until you have reproduced it.

### 4. It cannot hand over the files

A review artifact that cannot give the reader the artifacts it is about is half a deliverable. See
`references/downloads-and-file-links.md`.

### 5. The reviewer's reply is an input to decode, not to guess at

The loop runs both ways: you hand over an artifact, and the human answers with a *mark*. When they
freehand a region over a screenshot, that region has to come back as millimetres — and four things go
wrong doing it (recipe and pitfalls: `references/decoding-reviewer-marks.md`).

- **Calibrate from a feature your own artifact drew**, never from eyeballed landmarks — the first
  attempt read two text labels and came out **10 % off**, enough to move a boundary several
  millimetres and send an agent to rearrange parts in the wrong place.
- **But fit the LONGEST drawn feature you have, not the most convenient one.** This bullet used to
  recommend the 2.9 mm hole ring; on re-measurement that was the wrong advice. The ring is a ~28 px
  feature and its fitted scale was *not reproducible*: **14.77 px/mm** on one crop and **16.75** on
  another of the same board, and the readback it produced was drawn about a bank's width off target.
  The group-box edges gave a **273 px baseline for a known 13.5 mm pitch → 20.2 px/mm**, stable
  across images, and the outline landed where it belonged. Relative error tracks feature size: a 1 px
  edge error is 3.5 % on a 28 px ring, 0.4 % on a 273 px baseline. Fit the long baseline for scale,
  and use a short feature only to sanity-check the origin, never the scale.
- **Say which of the two the number came from**, because a scale fitted on a small feature is
  repeatable-looking and wrong: the same marks measured **215 mm²** and **361 mm²** under the two ring
  fits, and a third fit of the region itself gave **247 mm²**. Three answers for one drawing, all from
  the same tool. The shape and any *ratio* (region width ÷ bank pitch) survive that error and are safe
  to act on; the absolute millimetres are not, and must be quoted with their tolerance.
- **Their premise and your measurement can disagree, and both readings may be defensible.** The marks
  enclosed **215 mm²** yet bounded a band of **~790 mm²**, and the reviewer's stated reason was that it
  gave *much more space* than the 301 mm² in use. Enclosed says smaller than today; the band says
  2.6×. Report both and ask which they meant — never quietly take the flattering one.
- **Draw the measurement back onto their own screenshot**, with the known anchors marked for
  reference, and hand it over for confirmation. Cheapest possible check on a hand-decode: a wrong
  reading is obvious at a glance instead of costing another agent run.
- **Prefer the artifact's own coordinate channel.** If the page has a click-to-comment mode that emits
  model coordinates, ask them to use it rather than decoding strokes afterwards — that is the entire
  reason the channel exists. Decoding is the fallback, not the plan.

### 6. An auto-capture launders other agents' claims into facts

Anything that records automatically — a learnings journal, a digest, a status roll-up — reads *other
agents' reports*, which are claims about their own work. Transcribed unmarked, they become
indistinguishable from verified entries, and the record then propagates an error rather than catching
one.

Observed: a scheduled recorder wrote *"one spec exits 6 for the same reason another does, whatever the
routing"* as a learning. Re-checked live it was **exit 5, with no clauses run at all** — that spec
fails earlier, on findings, so the estimate clauses were never what gated it. The journal needed
correcting, and the correction was the more valuable entry.

- **Bind every entry to evidence** — the commit or file plus the measured number — and mark an
  agent's assertion *as* an assertion.
- **Keep a correction path.** When a claim is displaced, rewrite the entry to say what was wrong and
  what replaced it. Deleting it silently teaches nothing; leaving it standing teaches the wrong thing.
- **Expect this to be routine**, not exceptional. Everything captured from a report is a candidate
  for correction the first time somebody re-derives it — and surfacing claims worth re-checking is
  the capture's real value.
- **A collector that reads "the newest log" reads the run starting right now**, which holds a header
  line and nothing else. The context then always looks empty and the capture reports nothing. Take
  the newest artifact that actually *has* content, not the newest by mtime.

### 7. It shows a subset, so the reader cannot judge it

An artifact can be entirely correct and still **uncheckable**, because the data behind it covers only
the part that changed. Observed: a page rendered from a parallel agent's own model — which held the one
group it was working on, and nothing else — so the board it drew was *empty except for that group*.
The reviewer's reply is the rule to keep: *"this preview does not include the rest of the board so how
can I check, pleas make sure I do not need to tell you that everytime."*

- **Land on the whole artifact, in context.** The reader is judging the change against everything it
  must coexist with; a view zoomed to the change cannot be judged at all.
- **Zooming out does not fix a subset.** The missing parts are absent from the data, so a wider viewBox
  just shows more emptiness. Add a **context layer** — the full source (594 parts, read through the
  same loader the whole-board page already used) drawn dimmed beneath the change, which stays bright
  on top — plus a toggle. That is the fix; the viewBox is a red herring.
- Offer the tight view as a **button**, never as the landing state.
- **Treat a repeated review requirement as a skill signal.** When the user says *"make sure I do not
  need to tell you that every time"*, the requirement belongs in the skill governing the class, not
  only in memory.

### 8. Its numbers come from files another process is still writing

If the artifact is rendered from a *live* agent's outputs, the numbers move under you. Measured, three
renders of one page minutes apart: **32/50** nets closed, then **28/50**, then **31/50** with **7**
regressions where there had been 4 — the agent was rewriting its own route-test files as it ran and
the page read whatever bytes happened to be on disk. All three were true of those bytes; none was
labelled as in-flight.

- **Print a SNAPSHOT line** naming each input, its sha256 and its mtime, and state plainly that the
  figures are a moment rather than a final result — re-render once the agent finishes.
- Bind every number to the bytes it came from. A page that does not name its inputs cannot be audited,
  and a half-written test looks identical to a finished one.
- Say which numbers are **structural** (calibration-independent, safe to act on) and which are
  in-flight. An automated test asserting counts will pass on a half-written file too.

### 9. It judges containment by the bounding box, not the region

When the requirement is *"put X inside this region"* and the region is an irregular outline, a
rectangular test passes while the arrangement is visibly wrong. One report declared *"I placed 68/68
roles inside it"*; point-in-polygon on the agent's own placed positions gave **47/72 inside**,
**25 outside** — of which 3 were ruled-fixed connectors and **22 were roles the placement itself
placed** — while **70/72 were inside the bounding box**. Inside the *box*, not inside the *region*.
The reviewer's eye caught it at once and every box check called it green.

- **The acceptance test is point-in-polygon against the drawn outline.** A bbox test is a different
  and weaker claim; ray casting over ~26 vertices is all it costs. Recipe and worked numbers:
  `references/containment-and-region-compliance.md`. Runnable probe:
  `measuring-annotated-marks/scripts/check_region_containment.py`.
- **Split the outside parts by whether they could have moved**, so ruled-fixed keep-outs are not
  counted as evidence of a bad arrangement — 3 fixed connectors versus 22 placed roles are different
  findings.
- **Declaring the right region is necessary, not sufficient.** An agent can adopt the reviewer's
  exact polygon as its declared band — bbox identical, holes respected as keep-outs — and still place
  outside it. "Uses your region" and "fills your region" are two separate checks.
- **Compare the shapes too.** Extents of 15.3 × 50.0 mm (3.3:1 tall) against a region of 20.2 ×
  27.5 mm (1.36:1 wide) is a second, independent finding: wrong *shape* and wrong *fit* fail
  differently and need different fixes.

### 10. It has the wrong affordances — or ignores the example already approved

A page can be truthful and complete and still unfit to judge with, because the controls the reviewer
needs are missing. This was the **second** correction of the same session, and the second time it had
to be said: *"you did not make this nice preview including the layer and the X Ray sight, I mean I gave
you an example so why not following it."*

The example existed — an earlier page this same reviewer had already approved — so the failure was not
invention, it was **not porting**.

- **When a reviewer refers to an example, port that example's affordances; do not re-derive them.**
  Read the earlier template and copy the construct. Here that meant a `LAYER` map (`1` top, `16`
  bottom, inner copper between) with a swatch legend naming each layer, a `Both faces (x-ray) / Top
  only / Bottom only` selector, and translucent body fills with opaque pads so nesting is visible
  instead of hidden behind solid shapes.
- **Interference is the property those controls exist for.** Copper / pads / references / context /
  marked-region toggles, with copper drawn *under* the parts, is what makes "do these overlap?"
  answerable from the page at all.
- **Port the hover identification too, and make it page-specific.** The example's `bindTips()` shows
  `ref · group`, value, package, position and face on pointermove, with `.part:hover .body`
  brightening the part. Ported verbatim — plus the one field this page existed to answer: whether the
  part falls **inside or outside the reviewer's region**. The reviewer can then hover the flagged
  parts and see the finding per component instead of trusting a count. Rebind at the **end of every
  draw**, not once at load, or the handlers go stale the first time a toggle redraws.
- **Ring the findings on the artifact, and make them commentable.** Same example, same treatment: the
  parts a row is about carry a ring — **red** for a placed role that is wrong, **amber** for
  ruled-fixed geometry no arrangement can move — the legend states both colours **with counts**, the
  row text **names the refs** so table and drawing cannot disagree, and clicking a ringed part in
  comment mode **pre-fills the note with that part's reference** (`on J16: `) so a note is
  unambiguous rather than a bare coordinate. Compute the flags in the renderer from the same test the
  row uses; a fixed ring radius swallows small passives and vanishes on a large IC.
- **Verify an interactive affordance by driving it, not by counting nodes.** Asserting the elements
  exist proves nothing about whether they work. Dispatch synthetic events across every wrapped
  element and read the resulting text: `el.dispatchEvent(new PointerEvent('pointermove',{clientX,
  clientY,bubbles:true}))` counted **666 of 666** parts raising a tooltip, a `pointerleave` clearing
  it, and a synthetic click in comment mode returning `on J16: ` in the note field. Same rule as §3,
  applied to behaviour.
- **Never print the language's null.** A live rewrite can momentarily drop a field, and a template
  interpolating it literally renders `placed None` — a rendering defect that reads as a finding.
  Substitute an em dash and let the snapshot line (§8) carry the warning.
- **Label the provenance of anything drawn as context.** That page's copper was the *original* board's
  routing — the agent's own fixtures were literally named `*-unrouted.brd` — and the legend said so.
  Drawing context as though it came from the proposal would be the same class of lie the numbers were
  in §3 and §9. **And then resolve the caveat instead of leaving it standing**: a bank routing test on
  the same arrangements writes a **routed board** each, which is that arrangement's *own* copper — so
  the label must be swapped when the run lands. A caveat already answered by a run is worse than no
  caveat: it tells the reviewer the page is stale.
- **A missing affordance and a missing number fail the same way**: the reviewer cannot judge, and says
  so. Fix both by *adding* the thing, not by explaining why it was absent.
- **Distinguish "cannot be measured" from "was not measured".** Routed copper and a native DRC were
  both skipped for want of a binary that was installed on the machine; naming the path turned two
  reported gaps into two measurements.

Constructs, exact control set and the accompanying space measurement:
`references/page-affordances-and-copper.md`.

## Relaying a bad verdict without overstating it

When the artifact's job is to make another agent's work checkable, **separate the false claims from the
honest limits**. One page carried four claims its own artefacts contradicted — a "0 regressions" that
was 8 wins against 4 losses, "0 placement failures" where validation recorded failures, a "marked area"
it never used, and a review page landing on the baseline — *and* three things it stated correctly and
unflatteringly (three opens still open, no fresh DRC run, propagation correctly blocked). Lumping them
together overstates the criticism and buries what was right:

- Label each row **FALSE CLAIM** or **honest limit**, and carry that split into the badges.
- Pair every claim with the artefact that checks it, and name the field or command used.
- Quote the agent's own wording, so the correction is checkable rather than asserted.
- **Re-render each round and mark what the agent then fixed.** A row set is not static: a later round
  turned four FALSE rows into **CORRECTED** (the agent re-read its own artefacts, confirmed the error,
  added an explicit `regressions` field, corrected its page and README) and one into **ANSWERED** (it
  measured the conflict and reported it with the pitch it would need, instead of papering over it).
  Let one status line count all four — `2 still false · 4 corrected · 1 answered · 3 honest limits`.
  A page still calling a corrected claim FALSE misleads as badly as one that never said FALSE: the
  reviewer needs the **delta between rounds**, not a fresh verdict.
- **Do not place two counts side by side unless their denominators are comparable.** One page carried
  a full-board trial (**40/49** local nets) beside a maze test run inside a **clipped region**
  (x 21.0..43.5, y 0.5..30.0 mm, **31/50** nets). The clipped run is only apples-to-apples against its
  own baseline *inside that window* — juxtaposed, the two numbers imply a comparison that does not
  exist. State the clip explicitly and name which delta is valid.
- **Compute derived deltas; never type them into prose.** A row reading "the spread is 3 parts worse"
  was hardcoded and silently became false when the numbers moved to 6 better. Every figure inside a
  claim's text must come from the same live values as the table beside it.
- **An "honest limit" may still be resolvable.** `not_verified` because a tool was "absent" deserves
  one check against the machine: a native DRC was skipped for want of `kicad-cli` while the toolchain
  sat installed at a path the agent never looked at. Report the limit, but distinguish *"cannot be
  measured"* from *"was not measured"*.
- **A fix for one property is not evidence for another.** A re-placement that put every part inside the
  region and cleared the hole keep-outs established exactly those two things: it carried **no route
  test** on the new arrangement, and every overlap figure inherited from the incumbent was unchanged by
  it. State which properties a fix settles and which it does not, or a geometry fix reads as a routing
  fix.
- **When the property is measurable, measure it before calling anything progress — geometry-only
  progress can be a regression.** That same re-placement, routed, closed **21/50** nets where the
  arrangement it was "fixing" closed **26** and the untouched baseline closed **28**: strictly better on
  every geometric axis it was checked on (parts outside the region 22 → 0, keep-out violations 3 → 0,
  interferences 28 → 1, the empty side used 23 → 35) and **+5 newly closed against −12 regressed, net
  −7**. Net closure is also the only falsifiable form of the claim: geometry can be argued, a closed net
  cannot. Route-test **every** arrangement, the incumbent's included — a published *"+4 nets, none
  regress"* re-derived per net was 8 newly closed against 4 regressed. Procedure and the exact driver
  commands: `measuring-annotated-marks/references/running-the-route-test.md`.
- **When a measure's interpretation is ambiguous, hand over the geometry rather than a verdict.** An
  incumbent's *"0 body overlaps"* measured **28** overlapping pairs on the model's own body polygons
  (the grouped baseline: 29) — but most pairs were small passives against driver bodies, the signature
  of a **courtyard**-level overlap that may be entirely legal. Write down which polygons you measured
  and let the reviewer rule. Asserting a defect you cannot classify is the same overreach as a claim
  nobody re-derived — and so is accepting "0" when your own geometry says 28.

## Before relaying any claim

An agent's, script's, or tool's summary is a **claim**, not a finding. Run this before it reaches a
human:

1. **Re-derive the headline number from the raw artifacts.** Not from the summary, not from the
   README the same run wrote.
2. **Check the set, not the total** (§3).
3. **Suspect your own instrument before you accuse theirs.** Three of this session's disagreements
   were *my* errors: an unset environment variable read as a board failure, a verdict read under the
   wrong field name (`verdict` where the data said `closed`, yielding "0 closed" against 32),
   and a lookup by bare filename where the manifest bound by relative path (marking all 30 exports
   "unbound"). Each looked like a finding. Re-read the data's own schema first.
4. **Make every check fail once on purpose.** A check that cannot fail is not a check — the
   bare-filename lookup rendered a perfect page while verifying nothing.
5. **Re-test against the constraints the report never mentions.** A validation that checks overlap,
   containment and placement count can pass while the artifact sits on a mechanical keep-out nobody
   measured: scoring an M2.5 hole against its ⌀2.9 mm **drill** instead of the ⌀5.0 mm **screw head**
   left three parts in violation — unflagged by the agent that placed them, and surfaced only when the
   reviewer said *"the M2.5mm holes and its clearance need to be respected too"*. Enumerate the
   constraints the design actually has and check each one; absence of a complaint is not evidence of
   compliance.
6. **State which part you verified and which you assumed.** "The link path resolves and all six
   targets exist with matching sizes" is honest; "the downloads work" is not, if you never pulled a
   file through.

## Sequencing: freeze the placement, then check the order is satisfiable

Two corrections arrived back to back at the end of this session, and both are about *when* work may
start rather than how it is done. Getting them wrong wastes the most expensive thing in the loop — a
routing run on a layout nobody has chosen.

**Routing is corridor assignment: a net laid first keeps the corridor. Route a placement that then
moves and the routing is void.** The reviewer asked it as a question — *"this is the next task you can
only begin if the component positioning has finished, correct?"* — because the turn before had briefed
an agent to start routing while the position was still an open question. That run was killed. Two more
in the same session: a routing run killed for a board whose parts were about to move, and a re-brief
killed because it had been launched against a superseded region. Kill the run rather than let it
produce work on a layout that is going to change.

- **"Frozen" means chosen, not merely geometrically clean.** Every candidate placement was inside the
  reviewer's region and every candidate *regressed* routing (21, 26 and 28 closed nets for mine, the
  agent's, and the untouched baseline). Nothing had earned the freeze. Name the criterion — net closure
  — *before* starting, or the freeze is whatever the last run happened to leave behind.
- **Check the instruction is satisfiable inside the artifact being measured.** The order was to route
  the encoders and the SPI bus first; the fixture in hand had **no SPI net at all**, and all **18
  encoder pairs were single-pad nets** — 18 of the fixture's 68 nets have exactly one pad, and they are
  precisely the `ENC*` nets, because each terminates at the connector and leaves for the MCU outside
  the fixture. A single-pad net cannot be routed. The first two priorities were unsatisfiable there,
  which is a **scope** answer, not a routing failure, and it belongs in front of the person who set the
  priority rather than in a run that quietly starts at priority three.
- **Closure is not completion.** On one and the same set of nets the closure probe said most were
  "reachable" and the bank routing test laid copper and completed fewer. Different measures, different
  numbers, one set of nets — never present them as if they were the same scale (§ "Relaying a bad
  verdict" on denominators). A bank routing test also writes a **routed board per arrangement**, which is
  that arrangement's own copper and retires any "context is unrouted" caveat on the page.
- **Turn "route X first" into a rank function, not a sentence in a brief.** The order that worked:
  `0` encoder pairs → `1` ADC reads and their references (`_SENSE`, `_ILIM`, and the reference/select
  nets) → `2` everything the drivers need (`FAST_IO*`, `FIELD_IO*`, `IO*_EN/DIR/DIODE/NPN_BIAS/RX*`) →
  `3` power → `4` the rest. Verify the classification against the board by *printing the distribution* —
  a rank function that returns a constant is indistinguishable from a correct one until you look — and
  keep the rank at **module level** so the test and the router import the same one: two copies of a
  priority key drift and the comparison silently stops meaning anything.
- **Editing a script that a loop re-reads splits the results across two revisions.** A three-invocation
  loop ran the baseline, then the second arrangement — and the script was edited for the new ordering
  between them. The baseline would have been measured under the old order and the rest under the new,
  in one table. Kill and re-run the whole set. The same hazard as an artifact rendered from a live
  agent's files, one level up: **the instrument is not frozen either.**
- **Verify an order change by driving it, not by importing it.** Stub the slow inner call
  (`connect_groups`) so `main()` completes in seconds, then assert the order actually handed to the
  router: count **distinct** nets (a per-net call happens once per *turn*, so the call count is ~15×
  the net count — counting calls "failed" a correct script), require the priority sequence to be
  non-decreasing, and include control names that must rank as intended. Recipe:
  `references/routing-order-and-fixture-scope.md`.

## Pitfalls

- **A green badge on a not-ready artifact.** A "Complete" badge on a package whose own manifest said
  `fabrication_ready: false` and `exit_code: 6`; a stat reading "412 violations (fixed)" when 412 was
  the unchanged baseline and the delta was zero. Badges must say what is complete, not that something
  is.
- **A status word doing two jobs.** "Old" and "stale" are different complaints: one is a wrong
  landing state, the other is outdated content. Ask which before regenerating.
- **A correct artifact showing a subset reads as unfinished work.** A reviewer cannot separate "the
  change is small" from "nothing was done" when the rest of the artifact is not drawn — and when the
  missing parts are absent from the model, no view change will rescue it (§7).
- **Silent-drop rendering.** SVG/HTML discards invalid elements without an error, so a page can claim
  a count and draw nothing while looking plausible. Assert drawn counts against the *source* counts.
- **One malformed row blanks every section after it.** A table builder that maps rows and reads a field
  only some rows carry (`g.cols.map` against a newly added entry) throws, and everything *below* that
  point renders empty — headings present, tables gone, the drawing an empty node — while the page still
  looks structurally sound and reports nothing. Adding one data entry without its siblings' fields is
  enough. After any change to a list that a template iterates, probe each section's rendered children
  (`document.querySelectorAll('#grouptests tr').length`) rather than trusting that the page loaded.
- **Absence of a delta is a result, not a gap** — say "0 new findings" rather than "no data".
- **Never let the human-facing artifact become the spec.** It renders a claim; the source data and
  the verifier stay authoritative.

Support files:
- `references/context-and-snapshot.md` — making an artifact checkable: the context layer that rescues
  a subset render, binding displayed numbers to the bytes they came from while an agent rewrites them,
  and the claims-vs-honest-limits table.
- `references/landing-state-and-arrangement.md` — the rejected landing state, the own-share metric,
  and asserting the landing variant in a headless test.
- `references/claim-rederivation.md` — worked examples of a claim collapsing under re-derivation, and
  the set-vs-total check.
- `references/downloads-and-file-links.md` — copy-beside-the-artifact downloads that resolve from
  `file://`, with per-row hash verdicts.
- `references/decoding-reviewer-marks.md` — turning a reviewer's freehand marks on a screenshot back
  into millimetres: fitting the calibration from a feature the artifact drew, measuring the enclosed
  region, the four ways it goes wrong, and closing the loop by drawing the result back onto their
  screenshot.
- `references/containment-and-region-compliance.md` — judging a placement against an irregular region
  with point-in-polygon rather than its bounding box: the 47/72-inside versus 70/72-in-box
  measurement, the fixed-vs-placed split, and the region-width-to-pitch arithmetic worth settling
  before briefing an agent.
- `references/page-affordances-and-copper.md` — the controls a reviewer needs to judge interference
  (copper per layer with a legend, X-ray across both faces, translucent bodies over opaque pads), why
  you port the approved example instead of re-deriving it, labelling the provenance of context
  geometry, and the occupancy measurement that turns "use the space to the left" into a target.
- `references/hover-and-finding-affordances.md` — the hover-identification construct (`bindTips()`,
  translucent bodies, rebinding per draw), ringing findings on the artifact with commentable parts,
  the exact CSS/markup/JS to copy, and the synthetic-event recipe that proves an affordance works.
- `references/routing-order-and-fixture-scope.md` — sequencing a routing task: why the placement must be
  frozen first (routing is corridor assignment; three runs killed over it), why "frozen" means *chosen*
  not *clean* (every geometric improvement regressed routing), how to check a routing priority is even
  satisfiable inside the fixture in hand (18 of 68 nets single-pad; no SPI net at all), closure versus
  bank-routing-completion (28 vs 24 on the same 50 nets), the rank function and why it lives at module
  level, and the stub-and-drive recipe for verifying an order change.
- `references/read-the-artifact-with-its-own-reader.md` — a container that looks opaque almost
  always has a reader in the repo that produced it: grepping for that reader before declaring a
  file unreadable, and why an untested assertion about an artifact is itself the defect.
