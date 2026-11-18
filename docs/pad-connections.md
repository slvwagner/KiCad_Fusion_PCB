# Explicit added-pad connections

An unmapped footprint pad can be an electrical thermal pad or plated thermal
hole. Establish its required net from the manufacturer's specification before
using this workflow. Missing source pin mappings alone do not establish that a
pad is mechanical or may be unnumbered.

`review.pad_connection` adds explicitly selected, previously unassigned pads to
an existing supply-pad net in a new KiCad project and a paired Fusion archive.
The original files stay available. A JSON plan supplies the design-specific
choices; reusable code stays in this repository.

```powershell
$env:PYTHONPATH='src'
python -m kicad_fusion.review.pad_connection --root <playground> --plan <connection-plan.json> --out changes/pad-connection-r1 --publish
```

Omit `--publish` to build and check the candidate without advancing the review.
To reproduce an already applied repair, pass `--source
changes/pad-connection-r1/baseline-review-source.json` and that revision's saved
`connection-plan.json`, with a new output directory. The current source contract
is also pinned, so a concurrent review change prevents publication.
Set `KFR_KICAD_ROOT` to the pinned engine. A review already using supplied STEP
geometry also needs the optional OCP bindings documented in
[board review](board-review.md#supplied-step-assembly).

The plan has these fields:

| Field | Meaning |
|---|---|
| `schema_version` | `1` |
| `expected_version` | Exact installed KiCad version |
| `source_role` | Bound native archive input role in `review-source.json` |
| `supply_pad` | Existing, connected PCB pad number whose net is required |
| `pads` | Previously unmapped and unassigned pad numbers, first the visible exposed pad, then any coincident plated holes |
| `pin` | Added visible pin's `name`, library-space `at: [x,y]`, `angle`, and `length` (`short`, `middle`, `long`) |
| `instances` | Objects containing `reference` and `join_native: [x,y]`, on an existing wire of that source schematic net |
| `track_width`, `layer` | Explicit width in mm and copper layer for the local connection |
| `return_policy` | Existing native layer map and via constraints described in [exchange](exchange.md) |

The builder splits the existing wire at the specified join and adds a junction.
The exposed pad is visible in the symbol; coincident extra lands have separate,
hidden electrical identities. Every new native pin maps to one physical pad,
so source and KiCad terminal multisets can be compared without discarding pad
identities. Existing schematic labels retain their type, text and appearance.
The repaired PCB net follows the exact name exported by KiCad for those labels,
including its sheet prefix. The complete pad membership must match before the
name is aligned; collisions, merges and name-specific custom rules/netclasses
refuse. Copper geometry and electrical partitions stay unchanged. Other nets
remain unchanged. Full schematic/PCB paths are
repaired through the existing native-netlist identity tool.

The PCB join is a short diagonal/axis path between engine-measured pad centres,
not obstacle-aware autorouting. Native connectivity must place every added pad
in the supply pad's copper group. A new DRC violation object group refuses the
candidate. Existing findings remain recorded, including the changed descriptions
of pads that now have a net. The report retains full before/after DRC evidence,
not just counts. It also checks the complete retained copper multiset, exact
project/rule bytes, native archive readback, and the netlist's exact declared
additions with the recorded supply-name alignment.

Currently supported: single-unit, unrotated, unmirrored schematic instances;
straight existing schematic wires; coincident added PCB pads; unique PCB pad
labels. Unselected uses of a shared symbol/device refuse. These limits are
checked, not silently approximated.

Publication regenerates schematic plots/ERC, checks current DRC using the
verified portable project's settings, packages the corrected project, and keeps
component selection across schematic/PCB/3D. Supplied STEP component placements
are rechecked; its copper still represents the earlier assembly and is labelled
accordingly. Native Fusion fill caches are invalidated and require a refill in
Fusion. Actual F8 editor acceptance, native Fusion acceptance and thermal
performance remain `not_verified`. Existing nonempty custom findings need their
own fresh producer before this publisher can rebind them.

The output includes `connection-plan.json`, the input source snapshot,
`connection-report.json`, native netlists, before/after DRC, ERC, corrected source
documents and the corrected archive. With publication it also includes the
portable KiCad project and schematic/STEP review evidence. Exit 5 retains check
findings; exit 6 retains unverified acceptance; exit 2 indicates a refused or
failed build. No waiver, clearance, severity or gate is changed.

Run `python -m unittest tests.test_pad_connection tests.test_review_drc_findings`.
The actual candidate additionally supplies native netlist, copper-connectivity
and DRC evidence bound to its exact bytes.
