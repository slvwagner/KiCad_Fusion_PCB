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

The combined page and dedicated schematic workspace embed the shared
`review/assets/review_theme.css` skin. Its dark blue/grey and light palettes,
control borders, selected buttons, links and notices follow the reference review;
the source and hash are recorded in `vendor/PROVENANCE.md`. Existing page tokens
map to that skin so panel colors remain consistent in both modes. Controls keep
their existing panels and behavior, including X-ray and schematic viewport
memory. CAD drawing palettes remain separate from the page skin. Theme switching
uses the existing persisted page preference. The CSS is repository-owned and
inlined into generated HTML; no sibling checkout is needed to rebuild or view it.

Top/Bottom, X-ray, opposite-face opacity, Fit board and zoom share one toolbar
above the drawing. The Layers & pours panel controls pads, bodies, silkscreen,
drills and copper overlays. X-ray makes bodies translucent on both faces;
otherwise a body outline can obscure covered pads. These are display preferences.

What a footprint or the board draws on an outer copper layer is drawn as copper
on that side, with its own stroke and fill: a fiducial without a pad is a gold
dot in *Copper pads / vias*, and selecting it rings that dot. Its mask circle,
like every pad's mask opening, is an outline in *Solder-mask edges*. A circle on
the outline layer, inside a footprint or inside the board, is a hole that no
drill file lists: it has its own entry, *Outline cut-outs (not drills)*, shown
only for a board that has one, drawn as a dashed ring, and the legend under the
layer list says *cut-out in the outline, not a drill* with the board data's own
counts of pad drills, slots, vias and cut-outs; the two hole entries carry what
they mean as a tooltip as well. Text drawn on copper is not drawn.

Pad centres use the footprint transform; pad shapes use KiCad's stored absolute
board angle. This applies to every footprint, including rotated back-side parts.
Assembly graphics and click targets appear on their mounted face, while copper
and holes follow their own layers. No CAD geometry or electrical rules change.

Hover and click selection use the same component outline on both sides, including
multiple selection and navigation from the schematic. Closed footprint body
graphics take priority. When those are absent, a bound STEP assembly can supply
the projected body silhouette using the existing triangle-shadow procedure;
the selection is no longer restricted to the pads. Missing body geometry remains
explicit: those components use the pad extent and the information panel says so.
Pad bounds stay separate from selection bounds for geometry checks.

Copper, silkscreen, mask and body display layers cannot intercept component hits.
X-ray enables the opposite side's targets; overlapping components prefer the
currently viewed assembly side. Turning X-ray off disables the hidden side's
targets. Hover outlines are drawn at full contrast regardless of opposite-side
opacity. These are review interactions, not changes to the CAD footprint.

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
the actual source geometry. The reusable builder needs the OCP bindings, which
this checkout owns: `python -m kicad_fusion.toolchain fetch ocp_bindings` unpacks
the wheel pinned in `toolchain.json` under `.tools/toolchain/`, and every file of
it is re-hashed before `OCP` is imported. `KFR_OCP_BINDINGS` is an explicit
override only (used as given, reported as not hash-checked). No project-specific
script is needed:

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
OCP and Shapely also generate the missing 2D body silhouettes from projected STEP
triangles, reusing the repository's body-solid selection and outline procedure.
The projection is a display aid and retains the source model's qualification
limits. Existing footprint outlines and any explicit model scope notes are kept.

Thickness discrepancies remain visible and return exit 5; unavailable KiCad
thickness is `not_verified`, exit 6. Neither changes CAD or electrical checks.
Zero only means these scoped conversion checks passed: source-model qualification,
pad contact, full board-outline equivalence and native F8 update behavior remain
separate. Empty STEP occurrences count as missing solids; their verified origins
can be marked for selection. Pad-centre rotation calibration is unavailable for
this import, so the existing adjustment panel explains why its edits are disabled.

## Model fit pre-check

Before a 3D model is trusted as evidence, check it against its footprint. The
command reads the board, the model map and the models, and writes only its report:

```powershell
$env:PYTHONPATH='src'
python -m kicad_fusion.toolchain fetch ocp_bindings      # once
python -m kicad_fusion.verify.model_fit --board <board.kicad_pcb> --root <playground> `
  --stated-thickness owner=1.0 --height-limit-top-mm 4 --height-limit-bottom-mm 2.5 `
  --output <playground>/evidence/model-checks/model-fit.json
```

Every modelled part on the top **and** on the bottom gets the same nine checks:
`file` (exists, sha256 equals the recorded one), `scale` (a factor-10 or 25.4 units
error is named), `centre` and `outline` (plan shadow against the courtyard, else the
drawn Fab body), `pads` (copper pads the model reaches), `side`, `seat` (not sunk,
not floating above the allowed standoff), `height` (against a limit when one is
given) and `orientation` (only where the pad contact pattern is met in one quarter
turn alone; otherwise `not checked: no orientation feature`). Each result carries
its measured values and one of `pass`, `mismatch`, `not checked: <reason>`. A part
without a model is `not checked` unless the map lists it under `missing_models`.
Tolerances are inputs (`--set name=value`); the report repeats the values used.

Exit `0` all pass, `5` any mismatch, `6` no mismatch but a check not run, `2` tooling
failure. It is a fit screen: it does not qualify a model against a manufacturer
drawing. The placement law it uses is checked against the engine's own STEP export
by `tests/test_model_fit_native.py`.

To look at both sides, `node tests/browser/shot_review_sides.mjs <served-url> <out-dir>`
captures top and bottom in 2D and in 3D through the page's own buttons (four images)
and fails when two of them are byte-identical.

## Verification

```powershell
$env:PYTHONPATH='src'
python -m unittest tests.test_no_literals tests.test_review_pad_visibility tests.test_review_drc_findings
python -m unittest tests.test_review_step3d tests.test_review_views3d tests.test_schematic_selection
node tests/browser/probe_pad_visibility.mjs <served-url> <evidence-directory> <reference> [more-references]
node tests/browser/test_review_board_browser.mjs <served-url> --out-dir <evidence-directory>
node tests/browser/probe_schematic_review.mjs <served-url> <evidence-directory> --component-hit-check --component-selection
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
