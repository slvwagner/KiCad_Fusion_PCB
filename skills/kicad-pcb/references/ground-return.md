# Ground returns: shared copper and local vias

**There is no one-via-per-ground-pin rule.** A local group of components may share a continuous
ground pour or short, wide ground connection and one nearby via. The design criterion is the
current's complete return path, including loop area, shared impedance, current capacity and heat
flow. One via per group is not a universal limit either. This file states what a shared return must
satisfy, what a saved-fill connectivity audit does and does not prove, and which circuits still
need individual review. Board-independent.

## A shared-return cleanup, and what it does not change

A completed cleanup removed the separate ground vias/stubs of a group of nearby bypass capacitors.
Their ground pads remain connected through the shared copper and existing plane connections after a
fresh KiCad fill. Regulator thermal vias remain. The matching schematic and library are unchanged.
A review that precedes such an edit is historical and does not itself edit CAD.

## What comparing earlier boards showed

Two earlier boards were read side by side, in different CAD formats, without changing either input.
Neither provided a separate ground via for every grounded pad.

| Board | Ground connection style |
| --- | --- |
| An earlier two-layer design | Shared pours on both copper layers; ground carried as pour plus a small number of explicit trace items |
| An earlier denser design | Shared pours; ground carried almost entirely as pour, with very few explicit wire segments |

**These are not equivalent circuit populations** — a denser board adds components an earlier one
never had. Counts alone do not say how many vias are necessary. They do show that a board need not
provide a separate via for every grounded pad.

Actual copper in an earlier fill contains shared-return examples:

- Two adjacent pads — a device pin and a nearby capacitor — share one local ground via.
- Several pins of one package, together with nearby decoupling pads, share a ground area with one
  via.
- A resistor pad and a capacitor pad share a ground area with one via.

A copper comparison image shows one such shared pair, and a machine-readable review records source
hashes, per-pad connectivity and the other shared groups. Distances in that kind of report are
**straight-line distances to a same-region via**, not routed return lengths or an impedance
measurement.

## A connectivity warning that was wrong

An audit that considered explicit traces, pads and vias on the outer faces, but omitted the
top/bottom poured copper, reported connector pins as disconnected once two short stubs and their
shared via were removed. **That was not evidence that those pins were electrically
disconnected.**

The saved native Fusion fill connects those pins through the top ground pour, which reaches the
input ground, and an existing via also joins that copper. So another dedicated via for them is not
required merely to establish continuity. Their straight-line distances to that via are short, and
**signal return-loop quality is still a separate layout question.**

With the exported fill included, **every native SMD ground pad** — including the grounded balls of
the processor package — has a source-connected copper path. Across the whole board, every SMD
ground pad is connected in this saved-fill model, and an earlier board's pads are all connected
too. The counts from the earliest board come from its netlist data, not a new full CAM
connectivity calculation.

## Ground each circuit according to its return current

| Circuit | Grounding approach |
| --- | --- |
| Nearby low-current pulls, straps and logic support | Share a short local ground area and a suitable nearby via where the return path stays direct |
| Reset/supervision and analog references | Keep a quiet local return; avoid sharing a narrow section carrying noisy switching current |
| Dense package power balls and fast decoupling | Preserve short capacitor-to-power/ground loops and low-inductance plane access; do not consolidate all bypass grounds into a long chain |
| Buck converters and motor stages | Keep high-current switching loops local with wide copper; use enough ground/thermal vias for their electrical and thermal demands |
| Signal layer changes and connectors | Provide an appropriate nearby return transition; judge its position relative to the signal path |

NXP emphasizes placing decoupling close to a processor's power balls to reduce inductance and
satisfy transient current demand (the vendor's hardware development guide for the part, section
7.2). TI's layout guidance for a synchronous buck converter uses local top-side ground copper for
input/output capacitors and PGND, plus thermal vias for heat spreading; reducing a power stage to
one shared via is not the objective (the vendor's layout guidance for that converter, section
10.1). Both are the vendor's own guide **for the part being placed** — find the guide for your
part rather than trusting a section number alone.

An automatic fanout is a conservative starting point, not the final via-count requirement. The first
consolidation candidates are nearby boot/strap pulldowns and other low-current support groups.
Decoupling, converter and thermal vias need individual review against the completed power and
signal routing. **This review does not delete or relocate any PCB vias.**

## What a connectivity audit proves

The audit includes Fusion's saved calculated fills, with their actual holes, thermal reliefs and
separate islands. It joins copper on each layer and bridges layers through ground vias and plated
pads. **A shared via is accepted; a floating ground island is not.** A stale cache is rejected if
copper, pour outlines/settings, board outline/holes or design-rule parameters have changed.

This is saved-fill connectivity evidence. It does not run Fusion's pour engine, measure
high-frequency impedance or qualify a board for fabrication. **Recalculate pours and run native
ERC/DRC after further routing changes.**

The review is re-run in this order: the ground-sharing review tool; the native board generation
tool and its `--check` mode; the native validation tool; and the focused unit suite discovered from
the tools directory.

```sh
python -m unittest discover -s <tools directory> -p "test_*.py"
```

The uploaded schematic, board and library files are unchanged by such a review. Only audit tools,
reports, previews and documentation are updated. Verification includes shared-via acceptance,
floating-island rejection, void interpretation, stale cache rejection, and the specific shared-pad
groups and connector pins the audit was built against.

## Solid connections are bounded, local, and reversible — never global

Making a ground pad's connection solid (thermals off on that pad only) is a
local strengthening when a pour spoke starves a pad; the bounded contract a
measured sibling edit ran (2026-11-02, `ground_pad_connection`) generalizes
as: name the net and the engineering rationale *and* the evidence first;
scope to exactly the shared package's full reference list (a shared-package
scope that changed is a refusal — one silent member is the classic way a
"local" edit goes global); assert every affected pad is explicitly on the
net; assert the pad's **before-state** is unchanged since the review and not
already solid; and never touch a global rule to reach the local outcome. In
KiCad terms this is not the pour's spoke filter — a starved pad is repaired
at the connection (spoke width on the pad, or a dedicated stitch), while DRC
stays the judge and rule relaxation stays forbidden.
