# Reusing saved KiCad edits and verifying assembled STEP exports

These library and CLI tools generalize the saved-project exchange and mechanical
export mechanisms recorded in [provenance](../vendor/PROVENANCE.md). They operate
on explicit inputs and new output paths. They do not update a review pointer,
publish a release, launch an editor, or overwrite the original CAD.

Set `PYTHONPATH=src` when running from a checkout. In PowerShell:

```powershell
$env:PYTHONPATH = 'src'
python -m kicad_fusion.cli exchange --help
python -m kicad_fusion.cli project-links --help
python -m kicad_fusion.cli step --help
```

## Automatically generate a native Fusion archive for the current review

The accepted design now seeds an explicit **ground-truth revision**, implemented
by `ir.design_truth`. This follows the repository's KiCad-native architecture;
it is not a new format-neutral CAD language or two independently edited libraries.
The selected review binds one immutable revision manifest and library catalog.
Both output sets are built from that revision:

- KiCad project, project-local symbol libraries, footprint libraries and portable
  model files, with the revision identity embedded in the package manifest.
- Fusion F3Z with both electronics documents and `CurrentDesign.lbr`, containing
  the exact symbols, packages and devices embedded in the native design.

The seed takes current embedded schematic definitions and normalizes placed
footprints through the pinned KiCad engine. Placed reference positions, values,
UUIDs and other instance metadata remain on the board/in the catalog; they do not
create conflicting reusable footprint definitions. Different actual geometry
under one footprint identity is refused. Model assignments and source pin/net
identities remain explicit. Generated local libraries are loaded by native KiCad
library export before the revision is accepted. Existing board/schematic bytes,
rules, no-connect declarations and saved exclusions remain unchanged.

GND and named supply symbols are shared package-free Fusion devices with `sup`
pins. Power flags are separate package-free devices with an `out` pin and do not
rename their attached net. Every occurrence is a real part/instance with a net
pinref. Same-signal artwork mismatches fail. KiCad's leading `#` on hidden power
references is projected explicitly into a native reference; both names are in
the report. No supply annotation becomes a PCB footprint. The library file uses
Fusion's supported local `.lbr` import format; no stale FLBR cloud identity is
reused. Native Fusion library opening still requires application testing.

Editor changes are candidate inputs. Once accepted through readback, they seed
a new ground-truth revision and regenerate both output sets. Arbitrary reverse
library edits/conflict merging are not implemented and must not be described as
automatic bidirectional synchronization. The immutable revision itself is never
patched in place. The old KiCad-import workaround is labelled historical.

Regression: `python -m unittest tests.test_design_truth_library tests.test_fusion_native_sync`.

### Reusable Fusion library entries

The local Fusion compiler shares symbol definitions independently of instance
rotation/mirroring, and shares package geometry independently of reference or
value. Compatible devices within a logical source family use one deviceset with
package variants; distinct IC identities are not merged merely by drawing shape. Pin types,
pin-to-pad mappings, pad shapes, mask/paste apertures, layer identity and artwork
remain part of compatibility; nominal package size alone is insufficient.
Equivalent primitive order, straight-wire direction and the start vertex of a
closed contour do not create new definitions. Values, tolerances and other
instance data do not become new footprint clones. Managed library identities
are not silently substituted with local ones.
Reference prefixes and editable `>NAME`/`>VALUE` fields belong to reusable
symbols/devices; placed text positions and visibility remain instance attributes.

The standalone LBR and both embedded caches receive the same consolidated
definitions. `library-reuse.json` records each reference's deviceset/variant and
the symbol/package aliases. Validation expands every instance's dependencies
before and after sharing and compares their semantic content, plus the complete
non-library schematic/board trees. Unused definitions are pruned. The usual
native netlist and geometry checks still run after consolidation.

Re-check: `python -m unittest tests.test_fusion_library_reuse`.

Native CLI exports use generated working copies of the ground truth: KiCad can
write `.kicad_prl` even during a schematic export. Such writes must never change
the immutable revision's file set or be hidden by weakening its manifest check.

Declare a hash-bound `fusion_export_config` input in `review-source.json`. Its
JSON contains a hash-bound native `template`, the existing `return_policy`
(native copper layers, through-via extent and via constraints), and an optional
`output_root`. Every review build then invokes `review.fusion_sync` before it
publishes. No separate conversion command is needed after a reviewed CAD change.
Saved editor files must first enter the established readback workflow; unsaved
editor buffers and unrelated workspace copies are not silently substituted.

The generator hashes the current board, all project schematics, libraries,
models, settings, template, tool code and KiCad version. An unchanged input set
reuses a verified export. A changed set generates a fresh native `.f3z` containing
both current electronics XML documents. The old archive is never the fallback
for an unsupported construct or failed comparison. Output evidence is hashed,
and a modified cached archive/report refuses reuse. The current download is
listed first; other F3Z files are explicitly labelled historical.

For an isolated diagnostic build:

```powershell
python -m kicad_fusion.review.fusion_sync --root <playground> --config <configuration.json> --out changes/<new-output>
```

Verification compares physical terminal multisets against the current native
KiCad netlist, reimports the PCB through KiCad, compares routed track/via
multisets, and checks engine-measured pad centres and extents. A separate
schematic visibility projection is reimported and netlisted too. Shared-number
lands receive explicit native aliases and a multi-land device connection;
paste-only pads become paste artwork. All aliases travel in the report.
Native XML coordinates use decimal notation and nonnegative rotations because
native importers misread scientific notation and negative rotation spellings.

The output is for native Fusion testing, **not fabrication approval**. Its
schematic and routed PCB are current. The retained Fusion 3D cache still needs
native synchronization. Native refill/DRC and rule equivalence are `not_verified`;
per-zone KiCad thermal gaps currently have no verified native mapping, and
dimension annotations are listed as unconverted. Repeated sheet instances,
buses, multi-unit parts, changed board outlines/cutouts, area-threshold island
removal and unsupported primitives fail explicitly. Existing stackup/rules are
retained unless a `native_rule_updates` entry supplies the exact old/new value,
human `authorized_by`, date and reason. Such an entry is an explicit user design
decision; it must never be generated simply to make a comparison pass.

CLI success for the implemented conversion scope still exits `6` because native
Fusion acceptance is unverified. A failed comparison prevents archive publication.
The pipeline does not upload, overwrite or approve a Fusion cloud design.

Regression: `python -m unittest tests.test_fusion_native_sync`.

## Optional: test a current KiCad project using Fusion's native importer

Fusion can import a KiCad project with its associated schematic and board using
[Data Panel > Upload > KiCad Design Files](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-KICAD-IMPORTER-DO.htm).
This is useful when the retained F3Z predates added components or changed pours
and the bounded routing exporter cannot represent that transition.

```powershell
python -m kicad_fusion.review.fusion_import --root <playground> --out changes/<handoff> --publish
```

The handoff verifies the current review's linked package and every archive
member, copies the ZIP byte for byte, and extracts a separate data-only folder.
Its instructions name the project entrypoint. Local libraries, child sheets,
models, settings and DRC exclusions remain intact. Publication adds three
downloads without replacing the KiCad package or labelling an older F3Z current.
Exit `6` is intentional: a verified input package does not prove Fusion imported
it correctly. Native rule/exclusion translation, poured connectivity and model
mapping remain `not_verified` until the import log and resulting design are
checked. The user imports into a separate test location and retains the log.
This does not update an existing Fusion cloud design or generate a native F3Z.

Regression: `python -m unittest tests.test_fusion_import_handoff`.

## Repair and audit schematic-to-PCB identity

The package builder now audits the **complete hierarchical path**, not just the
last symbol UUID. Wrong root prefixes, wrong sheet paths and duplicate footprint
paths fail. Repeated instances of one child schematic have distinct paths.

```powershell
python -m kicad_fusion.cli project-links audit --board project/design.kicad_pcb --project project
```

Exit `0` means the structural audit passed; `5` means identities do not resolve.
Neither proves an actual native editor update. To repair a new board copy, first
export an XML netlist with the configured KiCad engine from the matching root
schematic, then:

```powershell
python -m kicad_fusion.cli project-links repair --board project/design.kicad_pcb --project project --netlist evidence/engine.xml --out repaired/design.kicad_pcb
```

The repair joins references to the engine-exported `sheetpath` and symbol UUID;
it refuses ambiguous/missing references or paths that disagree with the schematic
hierarchy. Only footprint path spans change; other board bytes are preserved.
Keep the matching project/rule files alongside the new board before native use.

The repair exits `6`: structural repair is complete, but native Update PCB and
post-update netlist/DRC checks are still `not_verified`. Its JSON report records
input/output hashes and this distinction. In the editor, preserve a copy, run
Update PCB, and check both footprint identity and pad/net consistency as described
in [schematic linkage](../skills/kicad-pcb/references/schematic-board-linkage.md).

## Capture saved edits against a verified package

Use the portable ZIP originally given to the editor, containing the package
builder's `project-manifest.json`. A random ZIP is not an accepted baseline.
The workspace is the directory containing the extracted project and manifest.
Save all editors first; unsaved buffers are outside this interface.

To package an existing project as a baseline before editing:

```powershell
python -m kicad_fusion.review.kicad_package --root . --project project --out-zip baseline.zip --doc baseline.json
```

Extract that ZIP and edit the extracted project. For a report only:

```powershell
python -m kicad_fusion.cli exchange scan --archive baseline.zip --workspace editable/design --out evidence/readback.json
```

For an immutable intake, optionally binding the **original matching** native
archive for a later return:

```powershell
python -m kicad_fusion.cli exchange capture --archive baseline.zip --workspace editable/design --source originals/design.f3z --out intakes/edit-001
```

Capture retains the original baseline ZIP, every saved non-runtime file, the
native archive when supplied, the semantic delta, and a hash manifest. It checks
for concurrent changes before publishing the completed intake directory.

Both commands exit `5` when changes/findings are present, including supported
edits. That means **the report/intake was produced and contains findings**, not
that capture crashed. An unchanged project exits `0`. Bad inputs or moved hashes
exit `2`. Output paths must be new.

The comparison understands inline and coded nets, whole-board translations,
geometry-preserving UUID changes, and semantic numeric formatting. It reports
unknown files, library changes, schematic changes and project settings explicitly.
No remembered project-default profile is silently exempted. Runtime files such as
editor locks, backup folders and local view settings are listed separately.

## Prepare a bounded native return candidate

Create a policy describing the design's **existing** native layer IDs, through-via
extent, drill minimum and annular-ring minimum. Values below illustrate a
synthetic two-layer fixture; they are not fabrication defaults:

```json
{
  "layers": {"F.Cu": "1", "B.Cu": "16"},
  "through_via_extent": "1-16",
  "min_via_drill_mm": 0.2,
  "min_annular_ring_mm": 0.1
}
```

All four fields are required. Read the actual source/project rules; do not lower
a value to make an edit map. The mapper also reads native via-layer rules where
present; an unknown rule profile or unsupported padstack blocks the transaction.
Native constraints themselves are never rewritten.
The baseline must have matching component-reference coverage and at least two
matched placements to establish the coordinate frame; ambiguous identities refuse.

```powershell
python -m kicad_fusion.cli exchange prepare --intake intakes/edit-001 --source originals/design.f3z --policy return-policy.json --out candidates/edit-001
```

Preparation rechecks the intake, recomputes the plan from captured files, and
requires the current source archive to equal the captured native baseline. It
does not trust an edited plan. It writes `preparation.json` and, when there are
mapped operations with no blockers, `candidate.f3z`.

| Change | Mapping |
|---|---|
| Existing component pose | Explicit coordinate/rotation mapping; pad/library/model changes block |
| Existing component Value | Updated in both native schematic and board; conflicting proposals block |
| Straight/arc tracks and ordinary through vias | Explicit net/layer mapping and retained native attributes |
| Symmetric via tenting | Mapped explicitly; unsupported asymmetric states block |
| Uniform board translation or unchanged-object UUID regeneration | Retained as projection evidence; native bytes stay unchanged when these are the only changes |
| Zone-fill cache only, Fab Reference/Value position/visibility, DRC-exclusion records | Retained in the saved project/intake as overlays; never native approvals or review dispositions |
| Other geometry, nets, components, libraries, models, outlines, rules or unknown fields | Explicit reconciliation required; the entire candidate is blocked |

An unsupported edit produces a blocker report and exit `5`, with no candidate
archive. A prepared candidate exits `6`: native forward conversion, DRC, actual
editor update, Fusion/cloud synchronization and manufacturing acceptance remain
`not_verified`. A no-change intake also produces a report at exit `6` and no new
archive. There is no automatic three-way rebase or partial publication.

Saved KiCad-only overlays remain in the intake's `saved/` tree. This command does
not rebuild or publish a new linked KiCad review package. Mechanical cache members
inside a candidate F3Z are preserved, not regenerated. These limits are recorded
in the preparation report.

After independently forward-converting a candidate to KiCad, compare its routed
geometry with the saved board:

```powershell
python -m kicad_fusion.cli exchange verify-copper --saved intakes/edit-001/saved/design.kicad_pcb --converted checked/design.kicad_pcb --source candidates/edit-001/candidate.f3z --policy return-policy.json --out evidence/copper.json
```

This compares track/via multisets, including width, arcs, padstacks and tenting,
within the measured converter's 2.1 nm envelope. It is a geometry check, not a DRC
or connectivity verdict. A pass exits `0` only for that stated scope. Producing
both inputs with the same transform does not establish independent correctness.

## Export and independently read back an assembled STEP

Set `KFR_KICAD_ROOT` to the pinned installation. OCP is loaded only for STEP
readback, from the wheel pinned in `toolchain.json`: run
`python -m kicad_fusion.toolchain fetch ocp_bindings` once (CPython 3.11,
Windows x64). `KFR_OCP_BINDINGS` is an explicit override for another bindings
directory and is not hash-checked. Missing OCP is reported as `not_verified`
(exit `6`); bindings whose bytes no longer match the record are a tooling
failure (exit `2`).

The expectations file declares modelled component references, board bounds and
cutout probe points in **exported STEP XY millimetres**. With KiCad 10.0.6 and
origin `(0,0)`, STEP Y is the negative of PCB Y. For the synthetic integration
fixture:

```json
{
  "component_references": ["U1"],
  "board_bounds_xy_mm": [0, -10, 20, 0],
  "board_cutout_probe_points_mm": [[3, -3]]
}
```

```powershell
python -m kicad_fusion.cli step export --board project/design.kicad_pcb --expected step-expectations.json --expected-version 10.0.6 --origin 0 0 --out mechanical/export-001
python -m kicad_fusion.cli step inspect --step mechanical/export-001/assembly.step --expected step-expectations.json --out evidence/step-readback.json
```

Export discovers and binds every referenced model, the board, matching project
and rule files, the expectations, tool hashes and engine version. Model references
must equal the expected reference set; components without models are listed.
The engine runs with isolated configuration. OpenCascade then checks each expected
component appears once with nonempty geometry, one PCB body has positive thickness,
its XY bounds match within 0.002 mm, and each named cutout probe is outside the body.
The final directory contains `assembly.step` and `verification.json` and appears
only after successful validation and input-hash rechecks.

These are mechanical export checks, not full shape equivalence, component pose
qualification, interference analysis or fabrication approval. Bounds do not prove
an entire curved outline, and point probes do not prove a complete hole profile.
The export includes pads, mask and silkscreen; it does not request all routed copper.

## Library entry points and regression checks

### Returned native libraries and multiple sheets

`emit.fusion_intake` prepares an isolated native return from a JSON plan. The
plan supplies hash-bound `archive`, `library`, and `managed_libraries` records
(paths relative to the trial root), explicit `passives` selections containing
`reference`, `library`, `deviceset`, and `device`, and the human choice
`retain_existing_kicad_models`. Any `native_rule_updates` require the same
explicit authorization records as forward export. A native resave can restore
default annular rules: inspect the values; do not assume an earlier adjustment
survived. Never reduce a rule merely to pass conversion.

```powershell
python -m kicad_fusion.emit.fusion_intake --root <trial> --plan <plan.json> --output <new-native-directory>
python -m kicad_fusion.emit.fusion_return_project --prepared <new-native-directory> --previous-board <previous-project/design.kicad_pcb> --output <new-project-directory>
```

Preparation compares standalone and embedded library definition multisets,
ignoring only cache revision stamps and definition order. Managed passive swaps
preserve pad roles and instance values, extend schematic wiring to new pin
anchors, invalidate computed fills, and retain the standard library/model URNs.
They can change pad dimensions; fresh DRC remains necessary. Native polygon and
technology projections are import intermediates, never the authoritative archive.

The linked importer retains each named source sheet, regenerates local KiCad
libraries, and compares complete physical net partitions with engine output.
Wire segmentation is repaired in plotted coordinates: a pin inside a long wire
must become a wire endpoint. PCB net names come from the native PCB netlist
format, including escaped label characters and singleton unconnected nets.
Source pour isolation, priority, orphan policy and global thermal gap are mapped
explicitly. Saved exclusions remain byte-identical; matching excluded object
UUIDs are restored only after geometric matching. Unmatched identities remain
`not_verified` in the import report.

The generated `native-library-bindings.json` is supplied to forward export as a
hash-bound `library_binding_registry` record. `standalone_library` selects the
custom project library for the LBR download; standard managed libraries remain
separate embedded caches. Symbol definitions and footprint artwork/apertures are
pinned before native cache reuse; unsupported library edits refuse export rather
than restoring stale geometry. Values, routing and supported placements remain
instance data. The returned archive is the export template, preserving its native
3D members. Native Fusion solids are not portable STEP models: retaining previous
KiCad solids is an explicit model policy, not proof that the new Fusion solids
were converted. Native Fusion reopening/refill and mechanical cache updates are
still `not_verified`.

The review retains all circuit sheets plus the KiCad root index. Selectors display
hierarchy titles, while plot names/hashes remain stable binding identities.
Component selection opens and centers the corresponding sheet. The browser
keeps each sheet's latest zoom, pan and view mode for the current page session;
switching sheets restores that view. Explicit component, finding and note
navigation still focuses its target. Reloading starts a new viewing session with
the full sheet fitted to the available view; first visits to other sheets also
start fitted. Read labels remains an explicit zoom action.
The [viewport behavior contract](schematic-review.md#schematic-viewport-behavior)
documents the shared implementation, tab/session lifetime and regression commands.
The browser component-selection probe preferentially selects components on different sheets
when available, and checks board/3D selection and separate-tab synchronization.

All commands run from this repository. External projects contain source data,
plans, CAD, models and generated evidence only.

| Module | Entry points |
|---|---|
| `review.project_links` | `audit`, `repair`, `schematic_paths` |
| `roundtrip.readback` | `inspect`, `compare_board`, `compare_schematic` |
| `roundtrip.intake` | `capture`, `verify_intake`, `prepare` |
| `roundtrip.merge` | `plan`, `apply`, `verify_copper_projection` |
| `fab.step` | `export`, `inspect` |

```powershell
python -m unittest tests.test_roundtrip_readback tests.test_roundtrip_overlays tests.test_exchange_workflow tests.test_step_verification tests.test_review_kicad_package
# Requires KFR_KICAD_ROOT and the fetched bindings (toolchain fetch ocp_bindings):
python -m unittest tests.test_step_native
```

The optional native test exports a synthetic modelled board with a cutout, then
requires the reader to reject a solid-body probe and a missing component. It does
not qualify a real product or the native Fusion return path.
