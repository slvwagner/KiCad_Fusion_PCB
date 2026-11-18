# Generated board review

The repository generates the board view, findings queue and downloads from the
project's bound inputs. The playground holds CAD, configuration and generated
evidence; reusable Python, JavaScript and templates remain in this checkout.
No package name, reference designator or project path is required by the fixes.

With KiCad configured as described in the README, rebuild and serve a playground:

```powershell
$env:PYTHONPATH='src'
python -m kicad_fusion.cli review refresh --root <playground>
python -m kicad_fusion.cli review verify --root <playground>
python -m kicad_fusion.cli review serve --root <playground> --port <port>
```

`review refresh` publishes the review artifacts. A successful publication is not
a clean DRC result or manufacturing approval: inspect the gate checks and findings.
Use `--prepare-only` to build a candidate without moving the current-review pointer.

## Display controls and pad geometry

Top/Bottom, X-ray, opposite-face opacity, Fit board and zoom share one toolbar
above the drawing. The Layers & pours panel controls pads, bodies, silkscreen,
drills and copper overlays. X-ray makes bodies translucent on both faces;
otherwise a body outline can obscure covered pads. These are display preferences.

Pad centres use the footprint transform; pad shapes use KiCad's stored absolute
board angle. This applies to every footprint, including rotated back-side parts.
Assembly graphics and click targets appear on their mounted face, while copper
and holes follow their own layers. No CAD geometry or electrical rules change.

## Native findings

Every declared `fresh_drc` check retains its full report and supplies review rows
for violations, unconnected items and schematic-parity findings. The queue offers
native type filters, selection, assignments, Ignore/Restore and evidence download.
An Ignore decision is review state, not an ERC/DRC exclusion or waiver.
When the review binds a portable KiCad project, DRC extracts that verified
package and checks its matching PCB, schematic, project settings and custom
rules together. Renamed delivery files otherwise separate the PCB from its
project and silently make the engine use defaults. Package/board mismatches
refuse; project identity travels in the downloaded DRC report. Schematic parity
findings are included when this matching project is available.
Both board and schematic finding queues start with nothing selected on every
page load. Select all is explicit; assignment polling does not select findings.

Violation counts and affected-item counts are separate. Duplicates and unfamiliar
native types remain represented. Known engine truncation caps are disclosed as
lower bounds. An absent findings report is explicitly unavailable; it does not
mean the board passed. Reports are hashed into the preparation manifest and
bound to the board bytes. Execution timestamps are omitted from normalized DRC
downloads so equal-input reports remain stable; native result records are retained.

Native object UUIDs identify references and layers without relying on translated
description text. Markers locate the engine's reported items. They do not infer
the exact clearance-conflict point. Unsupported coordinate units and zone-island
locations remain unverified and have no invented navigation target. Component
and schematic task queues retain their separate identities.

## Supplied STEP assembly

When a review has no KiCad component models, a named STEP assembly can provide
the actual source geometry. The reusable builder uses optional OCP bindings;
point `KFR_OCP_BINDINGS` at an environment containing `OCP` if it is not on the
Python import path. No project-specific script is needed:

```powershell
$env:PYTHONPATH='src'
python -m kicad_fusion.review.step3d --root <playground> --step <assembly.step> --out review/step-assembly-r1
python -m kicad_fusion.cli review refresh --root <playground>
python -m kicad_fusion.cli review verify --root <playground>
```

The output directory must be new. STEP occurrence names must equal a PCB
reference or end in `:<reference>`; references must be unique and all PCB
references must have an occurrence. The board product defaults to `Board`;
override it with `--board-product`. The assembly must use the board's coordinate
origin: STEP XY corresponds to KiCad X and negative Y, with the native rotation
and bottom-side reflection. Placement mismatch refuses the import; parts are
never assigned by proximity or replaced with lookalikes.

The builder checks each occurrence's XY origin (0.002 mm tolerance) and rotation,
tessellates its real geometry, then independently checks the exported component
vertex bounds against the STEP bounds (0.06 mm tolerance). It preserves occurrence
identity, colours and outward triangle winding through the review frame change.
Source STEP, GLB, placement evidence and family map are hash-bound. Evidence binds
all three source/model identities; changed bytes refuse the build or serving guard.
The page identifies the model as a supplied STEP assembly and exposes both the
source and placement evidence for download. Board and schematic selection reuse
those reference identities, including selection across schematic workspace tabs.

Thickness discrepancies remain visible and return exit 5; unavailable KiCad
thickness is `not_verified`, exit 6. Neither changes CAD or electrical checks.
Zero only means these scoped conversion checks passed: source-model qualification,
pad contact, full board-outline equivalence and native F8 update behavior remain
separate. Empty STEP occurrences count as missing solids; their verified origins
can be marked for selection. Pad-centre rotation calibration is unavailable for
this import, so the existing adjustment panel explains why its edits are disabled.

## Verification

```powershell
$env:PYTHONPATH='src'
python -m unittest tests.test_no_literals tests.test_review_pad_visibility tests.test_review_drc_findings
python -m unittest tests.test_review_step3d tests.test_review_views3d tests.test_schematic_selection
node tests/browser/probe_pad_visibility.mjs <served-url> <evidence-directory> <reference> [more-references]
node tests/browser/test_review_board_browser.mjs <served-url> --out-dir <evidence-directory>
```

Set `KFR_KICAD_ROOT` to include the native pad-bounds oracle. Browser probes use
an isolated Chrome profile (`CHROME_PATH` can override the executable), actual
mouse clicks for the toolbar, screenshot pixels for pad visibility, and complete
record multisets for DRC evidence. The optional `--task-actions` argument belongs
only on a test server with a disposable `TaskStore`; it changes assignments and
Ignore/Restore state. Read-only probes can use the user's served review.

The diagnoses and measured regressions are recorded in [findings.md](findings.md).
For a manufacturer-required connection missing from the source symbol mapping,
see [explicit added-pad connections](pad-connections.md).
