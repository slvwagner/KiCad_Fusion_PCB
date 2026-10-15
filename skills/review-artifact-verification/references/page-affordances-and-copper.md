# Affordances: copper, layers, X-ray — and porting the example you were given

A page can be honest, complete, land on the right state, and still be **unjugeable** because the
controls the reviewer needs are absent. This is the note behind §10 of the skill.

## The correction, verbatim

> *"almoste good but we can no more distinguish if we have an interference because you did not make
> this nice preview including the layer and the X Ray sight, I mean I gave you an example so why not
> following it"*

Two failures in one message, and they are different:

1. **Missing affordances.** Without copper drawn per layer and a way to see both faces at once, an
   interference question cannot be answered from the page at all.
2. **Not following the example.** An approved page already existed in the same workspace with exactly
   those controls. The work was not to invent — it was to *read the old template and port it*.

**Rule: when a reviewer references an example, go read that artifact and copy the construct.** Do not
re-derive an equivalent from first principles; you will land on something subtly different and be told
again. Locate the earlier template, port the control set, and say in your reply which file you ported
from.

The drawing rules this correction produced — copper per layer with a named legend, a face control
derived from the board's own stack, translucent parts — are in
`../../kicad-design/references/design-review-pages.md`. This file is the evidence for them.

## The control set that satisfied it

Ported from an earlier board page plus an earlier assembly page in the same workspace:

| Control | Form | Why |
|---|---|---|
| **Face** | `<select>`: `Both faces (x-ray)` / `Top only` / `Bottom only` | x-ray renders both faces at once; the filter is a single predicate `onFace(p)` |
| **Copper** | checkbox | the routing, drawn *under* everything else |
| **Pads** | checkbox | opaque pads over translucent bodies is what makes nesting readable |
| **References** | checkbox | labels only on demand — they clutter at board scale |
| **Context** | checkbox | the rest of the board, dimmed |
| **Marks** | checkbox | the reviewer's own region, so it can be switched off when judging |
| **Whole board / Zoom to region** | two buttons | whole board is the landing state (§7); zoom is a button |

```js
/* 1 Top, 16 Bottom, inner copper between — the layer colours the earlier page already used */
const LAYER={1:'#e0705a',16:'#5b8ee0',2:'#7fae6a',3:'#c8a24a',14:'#8f7fd0',15:'#4fb8b0'};
const LAYERNAME={1:'top',16:'bottom',2:'inner 2',3:'inner 3',14:'inner 14',15:'inner 15'};
const OTHER='#54687b';
```

Drawing order that works: **copper → vias → context parts → outline + holes → parts (translucent
bodies, opaque pads) → region outlines → labels → comment pins.**

```js
const face=$('face').value;              // 'all' = x-ray
const xray = face==='all';
const onFace = p => xray || (p.face||'top')===face;
const bo = xray ? 0.45 : 0.9;            // translucent bodies in x-ray: nesting shows through
```

## Label the provenance of anything drawn as context

The copper on that page came from the board's **original** routing, because the agent's own placement
fixtures were named `bank4-baseline-unrouted.brd` and `bank4-respread-unrouted.brd` — literally
unrouted. So the legend read:

> *copper: ■ top · ■ inner 14 · ■ inner 15 · ■ bottom · ■ inner 3 — the ORIGINAL board's copper; the
> spread is a placement proposal and is not routed*

Drawing context as though it belonged to the proposal would be the same class of misrepresentation as
an unlabelled in-flight number (§8). Carry a `copper_note` (or equivalent) in the model and render it
beside the legend — it costs one line and removes a whole category of wrong conclusion.

**And a limit stated in a legend is still a gap to close.** "The proposal's copper cannot be shown"
was true only of the file the agent chose to export; asking for a *routed* export turns it into a
measurement.

## Measuring the space before you brief the shift

The same message asked for components to move west. Turning that into a brief the agent could not
argue with took one measurement pass over the board's own geometry — split the marked region at its
midline and compute, per half:

```
west half   x 22.0..32.1 mm   277 mm²   10 parts   24.5 % occupied   209 mm² free
east half   x 32.1..42.2 mm   277 mm²   60 parts   70.2 % occupied    83 mm² free
-> the west half is 2.9x emptier
```

plus where the parts actually sit at the moment: *median part x 34.4; only 23 of 68 placed roles west
of the midline*. Body area is a shoelace sum over each part's polygons — a few lines, and it is the
number the brief carries instead of an adjective.

Two related measurements worth taking in the same pass, both of which the brief should quote:

- **Occupancy per half** — the target ("within ~10-15 % of each other").
- **The region-versus-pitch arithmetic** if the region may repeat across identical groups: a 20.17 mm
  region against a 13.5 mm pitch overlaps 6.67 mm, four copies span ~80.7 mm, and they need either an
  x ≤ 14.3 mm start or a ~20.7 mm pitch. Settle this *before* briefing, and make the agent report the
  conflict rather than silently shrink the region.
