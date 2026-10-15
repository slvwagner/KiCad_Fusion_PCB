# Package selection and support-part placement

How to place a support component and how to choose its package: put it with the circuit it serves,
pick the package from voltage and effective capacitance rather than capacitance or wattage alone,
and size a resistor by its dissipation rather than its nominal value. Board-independent.

## Place each support part with the circuit it serves

A support part exists to serve one circuit, so it is placed with that circuit — on the sheet and on
the board — where its purpose is visible and its return path is short. Support parts kept in a
separate loose block lose that pairing; do not keep them that way.

- **Connect an IC bypass directly to its owner's VCC/VDD pin.** A bypass moved to another sheet is a
  defect, not a layout choice.
- **Connect a timing capacitor directly to the pin it times.**
- **Give each support part a `FOR_COMPONENT` attribute** in the schematic *and* the PCB, so the part
  it serves is machine-readable and not only visual.

Each block carries its own support, by circuit class:

| Circuit | Local support placed with it |
| --- | --- |
| Power entry / relay interface | Input and reservoir capacitors beside the regulator, and the power-good pull resistor beside its PG output |
| Supervisors and watchdogs | Each its own named block, bypass, timing part and pull resistor |
| Logic ICs | Each a directly connected local 100 nF bypass and its associated default-state resistors |
| Isolated input | Input/pull resistors and protection; each status buffer its own local bypass |
| Controller, interface, motor stages and encoder circuits | Nearby 0402 bypasses retained |

A schematic-and-package cleanup must not move placements: preserve existing PCB centres and
rotations, and retain every existing copper wire and via. Local PCB bypass placement, return paths
and unrouted circuitry are **not** settled by such a cleanup — review them during routing.

## Choose the package from voltage and effective capacitance, not wattage alone

**0402 means imperial 0402 / metric 1005, approximately 1.0 × 0.5 mm.** Use the smallest package
for a resistor or capacitor by default; **a larger footprint requires a documented electrical
exception**, listed below and stored in CAD as a `PACKAGE_EXCEPTION` attribute.

- **A current shunt stays large.** A current shunt retains its power and pulse capability; do not
  shrink it to 0402.
- **A resistor that drops a field voltage stays large.** 1.5 kΩ on a 24 V field input dissipates
  about 0.38 W before the LED drop, so it needs a 2512 at 1 W; 0402 is unsuitable.
- **A resistor that can see a fault short must survive it.** 150 Ω at 3.33 V with an LED short
  dissipates about 75 mW (3.33 V across 148.5 Ω, the 1 % low value) — above the 63 mW standard-mode
  rating of the 0402 family, so it moves to 0603 at 0.1 W.
- **A capacitor on a high-voltage bus keeps its voltage rating.** A 100 nF part retains its
  motor-bus voltage rating and transient/DC-bias margin in 1210; no smaller replacement has been
  qualified.
- **Bulk storage and ripple stay in a radial package** — 33 µF / 100 V for motor-bus storage, and
  470 µF / 16 V for bulk storage.
- **A regulator reservoir keeps its effective capacitance under bias** — a 22 µF / 16 V X7R output
  reservoir and a 4.7 µF / 16 V X7R input reservoir stay in 1210; effective capacitance under bias
  and stability must be retained.

**Capacitor exceptions depend on voltage and effective capacitance, not wattage alone.** A retained
footprint is **pending qualification** — it is not a claim that no smaller suitable capacitor
exists. Final power limits must also include ambient-temperature derating, the actual field voltage
and PCB heat removal. Bulk-capacitor procurement may remain open.

**Size a resistor by its dissipation, not by its nominal value.** Dissipation is `V² / R`, taken at
the low tolerance end (a 1 % part: `R × 0.99`), and compared against the package's *rated*
dissipation in the mode you intend to use. Worked at a 3.33 V rail: a 10 kΩ 1 % pull dissipates at
most about 1.12 mW and a 100 kΩ pull about 0.112 mW — both far inside a 0402. The Vishay document
lists **0402 standard mode at 63 mW and extended mode at 100 mW**; use the conservative
standard-mode limit, which is what forces the 150 Ω case above out of 0402.

The vendor families that carry these values are ordinary 0402 and 0603 parts: a 100 nF / 16 V / X7R
0402, a 470 pF / 50 V / C0G / 5 % 0402 timing capacitor, 1 % 10 kΩ and 100 kΩ 0402 resistors, and a
150 Ω 1 % 0603 for the higher-dissipation case. **Record the vendor documents behind a selection
with a retrieval hash**, so the selection can be re-checked without re-deriving it.

## Reconcile the export, then verify the failure modes it can hide

An export can contain **two identically named project libraries with different URNs**. Consolidate
compatible objects under the library the design actually uses, and recover missing older passive
devicesets. **Conflicting definitions make the importer fail before writing outputs** — nothing is
written — so resolve them rather than working around them; the library must include every deviceset
the schematic uses.

**A reimport can silently revert an agreed pin assignment.** Re-check physical pin mappings against
the agreed mapping and restore them; do not assume the incoming export matches. Treat the original
input archives as untouched inputs.

**A polygon cutout stroke widens the exclusion it draws.** A native plane cutout converted to a
cutout polygon keeps its outline, and a stroke of width `w` expands the exclusion boundary by
`w / 2` — a 0.1524 mm stroke expands it by 0.0762 mm. Preserve pour boundaries through the
conversion, and keep the solid planes.

Check at least: schematic/PCB consistency, actual physical pin assignments, permission logic,
package exceptions, local bypass connections and footprint body overlaps. **A checker must catch an
oversized unapproved footprint, a bypass moved to another sheet, and a detached label-only
bypass** — those are the failure modes a cleanup introduces. Reimporting an updated design must
preserve later user placement changes.

**Inspecting simplified previews and running static checks does not substitute for native
upload/ERC/DRC.** State which was run and which was not. Unresolved inherited discrepancies and
incomplete routing stay explicit in the handoff instead of being absorbed.

SMD resistors and capacitors come from the managed standard `Resistor` / `Capacitor` libraries, and
the schematic/board pair uploads together under the `to fusion ` upload prefix, with no archive
extraction. **Reference designators change across reannotation**: a historical name is not the
current CAD designator, so map by physical role rather than by name.
