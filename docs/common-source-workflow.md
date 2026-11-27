# Common-source readback workflow

## Failure boundaries and persistent project notes

Revision recipes may declare `open_notes` entries with `key`, `title` and
`description`. These are project-owned findings: later readback/refill recipes
that omit them do not resolve or delete them. Publication carries them forward,
and a repeated key updates wording while retaining the finding ID and disposition.
Keys must be unique within a recipe. Legacy notes without a key are preserved;
review their provenance explicitly instead of guessing whether they were intended.
Only native connectivity findings and the tool-owned `pcb-implementation` note
are replaced by their corresponding current evidence. No automatic resolution
of project notes is introduced here.

The fabrication gate migrates an older manifest's rule baseline before running
tools that can fail. An earlier run with unreadable or absent rules leaves a
durable `not_verified` marker; it is not treated as a first run. Failure to preserve
that evidence refuses the run without overwriting the original manifest.

DXF outline intake validates the converted segments before removing an outline:
each selected geometric entity must produce finite, nondegenerate geometry. A
recognized entity type alone is insufficient. An unreadable EAGLE/Fusion layer
stack likewise refuses normalization rather than leaving extended copper unmapped.

Recheck these boundaries with:

```text
PYTHONPATH=src python -m unittest tests.test_review_fix_edges
```

`roundtrip/workflow.py` provides one scripted transaction path for saved KiCad
files and returned Fusion archives. It adapts the reference workflow into the
shared library. The existing review delivery pointer is the only published
selection; there is no second independently advancing CAD pointer.

## Current implementation scope

Implemented: baseline-bound immutable intake in both directions; retained blocked
Fusion edits; source/workspace/tool/profile checks; shared native reverse mapping;
scripted candidate preparation; matching output/evidence verification; compare-before-
publish through the existing review builder; configured review-service controls.

The native producer recipe is a required integration, not an automatically invented
converter. The predecessor's full F3Z/FLBR/linked-project/PDF/3D/review producers
have not yet all been generalized. An empty recipe produces an explicitly unverified
candidate (exit 6), never an applied source. Tests of publication use synthetic
validators and do not qualify actual CAD conversion or manufacturing.

## Local profile

Place `common-workflow.json` in a project root served by the shared review service:

```json
{
  "schema_version": 1,
  "pointer": "releases/current-review.json",
  "storage": "common",
  "roles": {"design": "design", "library": "library", "kicad": "package"},
  "policy": {
    "layers": {"F.Cu": "1", "B.Cu": "16"},
    "through_via_extent": "1-16",
    "min_via_drill_mm": 0.2,
    "min_annular_ring_mm": 0.1
  },
  "recipe": [],
  "recipe_inputs": [],
  "timeout_seconds": 600
}
```

The layer/rule numbers above describe a synthetic test only. Use the design's
existing declared rules. `roles` maps the common assets to the selected review
source's input roles. The portable project manifest must bind exact
`fusion_board_sha256` and `fusion_schematic_sha256` values. The packaging CLI's
`--fusion-source` records that ancestry; recording hashes alone does not prove
conversion equivalence. A generated candidate also needs the validation below.

Run from the shared package environment:

```text
python -m kicad_fusion.roundtrip.workflow --root PROJECT scan-kicad WORKSPACE
python -m kicad_fusion.roundtrip.workflow --root PROJECT scan-fusion RETURN.f3z
python -m kicad_fusion.roundtrip.workflow --root PROJECT prepare INTAKE_ID
python -m kicad_fusion.roundtrip.workflow --root PROJECT publish INTAKE_ID
```

All paths are confined to the configured root. `--config` selects another local
profile. Captures use unique identities and preserve exact bytes. Unsupported
Fusion edits remain in the intake and block preparation. A changed source or new
saved workspace edit requires a new intake/reconciliation; no automatic rebase.

## Script recipe contract

`recipe` is a list of argv lists, executed without a shell. Values can reference
`{python}`, `{root}`, `{candidate}`, `{output}`, `{intake}` and `{revision}`. Braces
that are literal arguments must be doubled. Executable tooling belongs in the
shared package; projects contain configuration and generated artifacts. Pin any
additional recipe inputs as root-relative `{path, sha256}` records. Do not put
credentials in recipe arguments. Logs, elapsed times, exit codes, timeout failures
and partial outputs are retained. A failed output directory is never overwritten.

The recipe must produce `review-source.json` and `validation.json` in `{output}`.
The former uses the standard shared review-source contract and includes design,
library and package roles. Its Fusion documents must exactly match the mapped
candidate; its library must equal the unchanged parent library. Unsupported library
changes require a separate qualified mapping, not a bypass. Board/schematic review
inputs must identify the matching native or packaged KiCad documents.

`validation.json` contains:

- `inputs`: exact SHA256 values for `design`, `library`, `kicad` outputs.
- `checks`: `forward_geometry`, `terminal_parity`, `library_parity`,
  `rules_preserved`, `drc_regression`, `native_drc`, `native_erc`.
- Each check has `status` and a hash-pinned root-relative `evidence` record.
  The first five require `passed`; DRC/ERC may report `findings`, which must remain
  visible in the built review. `not_verified` is never accepted as a pass.

These reports must come from real native checks in a production recipe. The
workflow verifies their identity and completeness, not the truth of a substituted
fake validator. The synthetic regression fixture deliberately supplies fake
validation and is labelled accordingly. Native Fusion acceptance and manufacturing
approval remain separate from updating the engineering common source.

The workflow builds the complete review without publishing, rechecks ancestry and
workspace hashes, and records its outputs. Apply rechecks evidence/tool hashes and
uses the existing build lock and atomic reviewer-state-preserving publisher.
Original CAD, workspace and preceding immutable deliveries remain available.

## Review integration and remaining parity

With a valid local profile the existing service dispatches Scan, Prepare and Apply
to this workflow. Unconfigured reviews retain readback-only behavior. Fusion intake
is script-driven; no arbitrary-path upload/command endpoint was added.

Still required: a complete generalized native producer recipe, all reference
projection/save mappings, older-workspace reconciliation, and the predecessor's
detached persistent worker/recovery integration. Current service jobs use threads;
completed immutable intakes survive restart, but an interrupted job is not resumed.
Do not characterize these differences as complete reference parity.

Verification: `python -m unittest tests.test_common_workflow -v` exercises both
intake directions, paired ancestry, preservation, stale source/workspace/profile
refusal, failed recipe retention, altered evidence, duplicate identities, annotation
movement and the configured service's scan/prepare/publish chain. All CAD and
publication tests use isolated synthetic roots. A read-only ancestry check against
a real paired source is recorded in the calling project's evidence, not hard-coded
into this package.

## Verified routing-only Fusion bundle

`python -m kicad_fusion.roundtrip.routing_bundle` reuses the native container writer
and shared reverse mapping for a reviewed board with unchanged native component
poses, pad/net identities, schematic/library caches and pour definitions. Its
`--review-root` path freshly imports the generated native board through KiCad,
compares all tracks/vias and pad multisets, checks schematic canonical equality,
pairs the KiCad manifest with exact native hashes, and publishes through the
existing review pointer. It removes original-source cards from current downloads.
Original archives and previous snapshots remain intact. Run with `--help` for the
explicit source/board/policy/output/report arguments; output paths must be new.

This scoped path does not replace the full common-workflow producer recipe. It
preserves native source models and reports their mechanical cache as requiring
synchronization. Computed pour caches are removed for native refill. Fusion
application acceptance and manufacturing qualification remain separate checks.

## F8 export preparation

`python -m kicad_fusion.review.f8_project --package BASELINE.zip --native CURRENT.f3z
--output NEW_DIRECTORY --observed-project IMMUTABLE_SAVED_PROJECT --review-root ROOT`
(one command line) prepares and publishes an isolated corrected projection.

Only SMD support lands absent from the native device mapping, native contactrefs,
and exported schematic pins, and carrying no PCB net, become unnumbered. Both board
and per-reference local footprint templates change together. `pad-projection.json`
retains native names and exact pad UUIDs inside the portable archive. Existing
mappings survive repeated preparation and are revalidated; electrical pads cannot
be erased through this path. Native Fusion data remains unchanged.

Fresh native netlists supply sheet and pin metadata. Single-unit pin ordering can
be retained from native-observed F8 output only when schematic/library file hashes,
component paths and complete pin sets match. No arbitrary sort order is presented
as KiCad's native order. Multi-unit metadata needs the qualified unit adapter and
is refused by this scoped preparer.

Publication checks complete board equivalence after removing only declared metadata
and reversible support-pad aliases, then runs fresh native DRC/ERC and schematic
parity. It requires zero opens/parity issues and unchanged DRC finding-class counts.
Geometric review/3D assets are reused only with the explicit equivalence proof.
A changed evidence fingerprint gets a new review identity; previous user workspaces
and reports remain unchanged. An actual native GUI F8-and-save retest is still
required before `native_f8_verified` may become true.

Saved-project comparison now compensates absolute-coordinate zones nested under
footprints when the entire outline proves a global translation. Footprint-local
pads/text are not shifted; an independent zone or pad edit remains a finding.
