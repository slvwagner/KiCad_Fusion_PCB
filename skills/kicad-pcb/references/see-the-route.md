# See the route: choose routing tools by looking, not by passing a gate

A connectivity gate says a route is legal. It does not say a designer would
keep it. Render every candidate the same way, look at it next to a good
reference route, and let what you see decide which tool fits the board.
Board-independent.

Found here: a board reached zero open connections through a chain of
general-router passes and repairs, and still looked nothing like the human
route of the same placement. Two renders showed the difference in seconds:
the human route ran its signals as one tidy parallel bus on the face of the
surface-mount connectors; the tool chain ran them on the other face with a
tangle of crossings at the connector rows. A per-link push-and-shove run on
the same bare board, rendered the same way, looked like the human route.

## Render candidates comparably

**Plot copper and outline only, without pour fills.** A filled pour of the
same colour hides the tracks on its layer and the pads under it; the first
renders of a poured board showed almost nothing. Drop the filled polygons in
a view copy, never in the board.

```bash
python -m kicad_fusion.review.snapshot <board.kicad_pcb> <out.svg> both   # top | bottom | both
node tests/browser/svg_to_png.mjs <out.svg> <out.png> 1800
```

Render the reference and every candidate with the same command, the same
layers and the same width, so a difference in the picture is a difference in
the copper.

## What to look at

- **Layer use per net class.** Which face carries the signal bus, which the
  power. A bus on the face of the surface-mount connectors needs no via at
  that end.
- **Bus discipline.** Parallel runs at constant spacing, bends grouped at
  the same place, a fan-in that keeps the connector's pin order. Crossings
  inside a bus mean the escape order was not planned.
- **Via placement.** Layer changes placed together where the plan wants
  them (at a through-hole connector, outside the bus) look different from
  vias scattered wherever a search found room.
- **Power runs.** Few, straight, wide. A power trace that loops around the
  board edge is a detour the length numbers may understate.
- **Doubled or dangling copper.** Two parallel traces of one net, or a stub
  that ends next to a pad, are leftovers of incremental routing.

Pair the picture with the numbers (total length against a 45-degree
reference, detour count, redundant loops, vias): the picture finds the
pattern, the numbers measure it.

## Choose the tool by a test, not by habit

**State the hypothesis, run the smallest test that can falsify it, and look
at the result.** One pass of a general router with its default layer
directions and one pass with the directions set from the reference route,
same board, same settings otherwise, rendered the same way, settles which
directions to use. A whole-board push-and-shove run next to the
general-router chain settles which router fits the board. Keep the losing
run and its picture; a rejected approach with its evidence saves the next
session from repeating it.

A tool that reaches the gate is not thereby the right tool. When the result
does not look like a route a designer would keep, change the tool or its
plan, not the threshold.

## Re-checks

- Render the reference route and the candidate with the commands above and
  compare them side by side before reporting a routing result.
- Route-quality numbers: `python -m kicad_fusion.verify.route_quality <board> [<board> ...]`.
