---
name: kicad-pcb
description: Board doctrine for placing, routing and reviewing a PCB - via geometry and mask intent, ground return, clearance rule classes, repeated placement, escape strategy and route quality, each with the evidence it needs and the limits of that evidence. Use for board-level layout work, and for reviewing a board someone else laid out.
---

# PCB layout doctrine

Rules that hold for **any** board, kept beside the engine so they travel with the repository
instead of with one design. Every rule here was established by measurement on a real board;
where that is so, the file says what was measured and — more usefully — what it does not prove.

Board-independent.

## Where a rule lives

| The question | The file |
|---|---|
| How big is the via, what does it open, and which layers does it span | [via geometry and masks](references/via-geometry-and-masks.md) |
| Where does the return current actually go | [ground return](references/ground-return.md) |
| Which package, and where do the support parts go | [packages and support placement](references/package-and-support-placement.md) |
| The copper is legal electrically and still too close | [clearance rule classes](references/clearance-rule-classes.md) |
| A layer shows a number instead of the name the source tool used | [layer names](references/layer-names-and-identity.md) |
| A board arrives from another tool, or a layout is reworked | [transfer and rework discipline](references/transfer-and-rework-discipline.md) |
| A converted board draws no component bodies; the STEP models already hold the outlines | [body outlines from STEP models](references/step-body-outlines.md) |
| Whether a fit model is the *right* model, and what cannot prove parity | [model parity and qualification](references/model-parity-and-qualification.md) |
| Opening the real CAD tool from a served review page | [native launch workspace](references/native-launch-workspace.md) |
| The same circuit, twenty times over | [repeated circuit placement](references/repeated-circuit-placement.md) |
| Text, flags and passive groups on the sheet | [schematic presentation](references/schematic-presentation.md) |
| Whether a matching sheet is actually finished | [schematic electrical intent](references/schematic-electrical-intent.md) |
| What makes a footprint and a symbol the same object | [schematic to board linkage](references/schematic-board-linkage.md) |
| An escaped-from search, or a review handed to someone else | [constrained routing checkpoints](references/constrained-routing-checkpoints.md) |
| An incoming board, or a routing change to judge | [route quality review](references/route-quality-review.md) |
| Which routing tool fits this board, judged by looking at rendered candidates | [see the route](references/see-the-route.md) |
| Route signal groups (buses, encoder lines) as parallel bundles before the general passes | [signal-group bundles](references/signal-group-bundles.md) |
| Whether a push/shove is the right tool for what is left | [push, shove and open connections](references/push-shove-and-open-connections.md) |
| Your clearance model and the engine's DRC disagree | [copper geometry predicates](references/copper-geometry-predicates.md) |
| The routing workflow end to end: escapes, planes, joins, exchanges, shoves | [routing practice](references/routing-practice.md) |
| The LoadBoard edit surface: the Delete/Remove law, GetWidth(layer), zone min-thickness vs spokes, import rename suffixes, rotate-before-mirror | [native board editing](references/native-board-editing.md) |
| Bringing a dense package's pins out to lands and test access | [BGA fanout](../bga-fanout/SKILL.md) |
| How any of it is proven, and what a waiver may touch | [verification and evidence discipline](references/verification-evidence-discipline.md) |
| What the pinned KiCad version actually does | [latest and tested](references/latest-and-tested.md) |

The last two are the ones to read first: a rule you cannot show evidence for is a preference,
and KiCad behaviour that is not version-checked is a guess.

## Do not relax a rule to obtain a passing result

Not a clearance, not a hole size, not a netclass, not a DRC severity. A clean practice fixture
does not qualify a production design, and a rule that was loosened to clear a finding has
converted a defect into a silence.

Read the file, not the rule's name. An imported pad can carry a local solder-mask margin that
overrides the board setting; a project netclass can override the global minimum; a native rule
whose built-in identifier still matches may no longer describe the same thing. Inspect the
enabled values and scopes, and fix the design rather than the rule.

## Counts alone are insufficient evidence of a faithful conversion

Compare multisets, not totals — equal counts with different membership is exactly the failure a
total cannot see. And **agreement between two tools running the same transform is not independent
validation**: it proves the transform is deterministic, not that it is right.

A count the tool capped is not a count. A report that stops at its limit says nothing about what
is past it, so an inventory claim needs a query that cannot truncate.

## A layer-count or copper-weight change is a design change

More layers do not qualify power capacity, impedance, timing or EMI, and neither does a heavier
weight on its own. Every such change is explicit, recorded, and re-verified with fresh pours and
fresh checks — including on the second face and on every traversed inner layer.

## Reserve the layers and the nets before routing them

Choose which nets are routable and which layers are reserved, explicitly, before the pass starts.
Keep power loops, analog measurements and high-speed pairs **out of an ordinary routing pass** until
their electrical constraints are defined — routing them first fixes a geometry that the constraint
then has to work around.

Derive the active copper layers from the source stack rather than assuming a number: a fixed
four-layer assumption misses inner lands that a real stack has. And reserving a layer from *new*
signals does not remove the signal copper already on it; that still has to be checked.

A ground-sharing change needs a checked replacement path and fresh pour connectivity before it is
accepted — see [ground return](references/ground-return.md).

## An escape is not an access point

A via that reaches outside the body is not a test point until the mask actually opens over it,
and a local fanout is not a routed net. What is required for a probeable access point, and the
per-ball audit that proves one, are in [BGA fanout](../bga-fanout/SKILL.md).

## A model is not a land pattern

A 3D model that renders correctly establishes nothing about the electrical land pattern, and an
empty interference list is meaningful only when every relevant outline was checked. Check the
package variant, lead count, dimensions, units, pin-1 orientation and mounting height — then
check the copper separately.
