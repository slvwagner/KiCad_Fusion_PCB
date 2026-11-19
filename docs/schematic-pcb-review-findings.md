# Schematic-to-PCB review findings

Recorded 2026-11-19. This is an implementation handoff with bounded evidence,
not a fabrication approval or a replacement for the repository's doctrine.
Read [the revision workflow](schematic-revisions.md) before creating another
generator. Its tools live in `src/kicad_fusion/review/`; project-specific plans,
CAD, models and generated reports belong in the external project.

## Verified lessons and how to check them

| Finding | Implementation and evidence | Recheck |
|---|---|---|
| Electrical equality does not establish consistent power artwork. Imported bars and new arrows can name the same net. | `schematic_revision.audit_power_symbols` compares canonical drawings, duplicate anchors and remaining labels. Original pin identities and wire anchors are retained. | `python -m unittest tests.test_schematic_revision`; see [power-symbol correction](power-symbol-consistency.md). |
| Placement inside an outline does not prove routability. Cutouts can belong to footprints rather than board-level drawings. | `route_corridor.project_model` includes footprint Edge.Cuts and the project edge clearance. Placement proposals remain proposals until native routing checks. | `python -m unittest tests.test_board_revision tests.test_route_corridor` |
| Equal copper counts can conceal net reassignment. | An isolated candidate via was reassigned during native refill in the measured trial. `route_corridor.copper_signature` compares track/via geometry **and net membership** before and after refill. Create a transition via with its intended connection in the same candidate. | `tests.test_route_corridor` checks detection of reassignment with unchanged counts. Reproducing engine behavior requires the original candidate and pinned KiCad; the unit test does not simulate refill. |
| A successful join can disconnect another part of a poured net. | Corridor acceptance checks uncapped opens, pad-cluster changes and native non-silkscreen findings for the complete candidate. | Run `route_corridor.route` on a declared plan; inspect `corridor-report.json` and native `drc.json`, not only its returned status. |
| A footprint family does not uniquely identify an imported 3D model. | `board3d` prefers per-reference assignments over family mappings. `assembly_models` extracts supplied STEP products, checks occurrence placement and carries declared library models portably. | `python -m unittest tests.test_review_board3d`; inspect the generated `models.json` and supplied-model hashes. |
| Correct reflection arithmetic does not prove a reflection is needed. | Fixing reflected bounds and nested transforms repaired picking, but still reversed the silkscreen. Native board review now retains KiCad's right-handed GLB frame and uses matching selection pivots. The old reflection utility is no longer in that pipeline. | `python -m unittest tests.test_review_board3d tests.test_review_derived3d`; the build regression preserves asymmetric native triangle streams and node transforms. Add `--native-frame-check` to the browser command to check both camera faces and capture lettering. |
| Display rounding must not discard measured body outlines. | `board_delivery.publish` follows hash-bound body-evidence ancestry and accepts at most 0.0001 mm position rounding with unchanged rotation. Missing exact models get selection origins, not substitute bodies. | Inspect the new `views3d.json` body outlines and run the browser command below. |
| Native launch depends on the server's environment. | A working export process does not configure a separately started review server. The server needs `KFR_KICAD_ROOT`; `/api/kicad` exposes availability. | Follow [schematic review setup](schematic-review.md), inspect `/api/kicad`, then exercise the button. |

Set `PYTHONPATH=src` before these Python commands. Native checks additionally
require the pinned `KFR_KICAD_ROOT`; STEP extraction requires OCP bindings.

```powershell
python -m unittest discover -s tests
python -m kicad_fusion.cli review verify --root <project>
node tests/browser/probe_schematic_review.mjs <review-url> <evidence-dir> <reference> --component-selection
```

The browser probe uses real pointer clicks. It checks schematic/PCB/3D selection,
schematic centering, separate-tab synchronization, missing-model markers and both
themes. A connector's bounding-box centre can lie in a cavity; the probe chooses
an exposed model surface using ray intersections. This still requires a real
click to select the expected reference. Preserve the existing review controls
and empty initial finding selection when extending the UI.

The user's subsequent silkscreen correction exposed a gap in the earlier checks:
the 2D Y-flip had already been removed, but the 3D generator still reflected Z.
Matching component centres, corrected bounds and successful picking all passed
while lettering remained reversed. Validate handedness with asymmetric artwork
and native geometry, not only correspondence between generated views.

## Evidence boundaries and continuation

- Copper-pour reassignment requires explicit electrical intent. The user approved
  connecting the two previously isolated outer pours to GND in this trial. That
  approval is project-specific, not a rule to ground every unidentified pour.
- The routed trial reached zero native open connections and zero schematic
  mismatches, with 45 DRC findings still reported. Thirty of 35 placements had
  models; the regulator and four non-solid mounting features did not. These are
  measurements of that delivery, not acceptance thresholds or universal results.
- Preserve project rules and severity settings. Native saves can materialize
  defaults; the revision tools restore the original project bytes and judge the
  result using those rules. No waiver was added to obtain the connectivity result.
- The Fusion exporter is a **schematic candidate** exporter. Its retained board
  and cached assembly are historical. Electrical projection checks do not prove
  package copper/paste/mask fidelity or native Fusion reopening. Before a paired
  PCB return, handle bottom-side thermal pads and paste-only apertures explicitly,
  reconcile per-layer via rings with native rules, and independently compare the
  forward-imported pad/copper multisets. Do not treat the current exporter as a
  verified arbitrary-footprint converter.
- Remaining hardware work includes the actual fixed-supply current budget and
  cable drop, effective capacitance under bias, startup, noise/bandwidth, thermal
  behavior, force calibration/gain, enclosure fit and source/KiCad board thickness.
  Separating amplifier supply from programmable bridge excitation does not by
  itself establish the requested measurement range or resolution.

The measured run used KiCad 10.0.6. In the shared working tree, default tests
completed with 1,270 tests and 80 skips; browser and review-integrity checks
passed. Other routing changes were being developed concurrently and are not
part of this handoff's commit. The isolated staged tree passed 1,265 tests with
81 skips; the full native routing sequence has not been replayed from that tree. Re-run
against the current checkout and artifacts: historical results do not certify
future edits or establish a byte-identical rebuild.
Runtime recipes and reports remain project data; this repository carries the
reusable implementation and checks. No generated trial is a fabrication release.

## Learning from a saved manual routing edit (2026-11-19)

A user refinement of the delivered board reinforces the existing
[route-quality procedure](../skills/kicad-pcb/references/route-quality-review.md):
review complete paths after achieving connectivity, including unnecessary
transitions, detours and leftover branches. This is evidence that the procedure
needed to be applied more thoroughly, not newly invented routing doctrine.

The immutable readback separated a whole-board translation from real edits.
All 35 component placements were unchanged relative to the outline, and no
schematic file changed. Native schematic-update metadata appeared on footprints;
the comparison retained those changes instead of silently treating them as
approved electrical edits. The existing clearance/width/drill constraints did
not change; project initialization added metadata and defaults.

Measured explicit copper changed from 629.6 to 613.0 mm and vias from 42 to 36.
The fixed-supply route fell from 109.798 to 107.531 mm with one fewer via;
the positive analog-supply route fell from 107.392 to 106.038 mm. Five of the
removed vias were ground vias. Ground continuity through pours does not establish
equivalent return-path impedance, noise or stitching quality, so do not turn
this example into a general instruction to minimize ground vias.

The user's clarification is essential: **poured copper is a connection, not a
decorative area around explicit tracks**. No nearby ground via is required merely
because a pad has no drawn track to ground. A fresh-fill check of the captured
edit found all 18 distinct ground terminals, including the input ground pad, in
one connected group spanning five fill regions. The removed ground vias were
not necessary to establish connectivity in that captured layout. Do not add them
back on the basis of a trace-only graph or a per-pad via rule.

Fresh native DRC on separate analysis copies retained the same 45 ordinary
violations and zero schematic-parity findings, but the edited copy had one new
open connection at an amplifier's positive supply pin. Therefore the shorter
layout is a useful refinement example, not a fully accepted replacement.
Removing an apparent loop or stub must be judged by complete pad connectivity
after refill; a geometric loop count is only an advisory measurement.

Recheck a captured edit using `exchange capture` as described in
[saved-project exchange](exchange.md), then run
`verify.route_quality.analyze(verify.copper.read_copper(board))` and
`fab.gate.run_drc(board, report, refill_zones=True, schematic_parity=True)` on
analysis copies of both revisions. Review the native copper plots using
`review.snapshot.copper_svg`. The project's captured `readback.json` records
both board hashes; `comparison-summary.json`, `before-drc.json`, `after-drc.json`
and the before/after SVGs carry this session's measurements. Preserve the live
workspace and immutable intake; do not replay the earlier generator over manual
edits or publish them merely because their track/via totals are smaller.

## Source-connected pours and island settings

Reuse `verify.net_groups.groups` for pads, tracks, physical layer transitions and
actual fill polygons including holes. The older `unstitched` helper reports only
groups without pads; that is insufficient to find a floating island containing
ground pads. `source_connectivity` now reports every group relative to an
explicit `REF.PAD` source, including isolated groups with terminals. The largest
group is not assumed to be the source. Reports include each fill region's layer,
outline, holes and actual area so a repair can target a particular region.

```powershell
python -m kicad_fusion.verify.net_groups <refilled-copy.kicad_pcb> --net GND --source-pad J1.1
python -m unittest tests.test_verify_net_groups tests.test_verify_connectivity
```

Substitute the project's actual ground input terminal. Embedded saved fills are
used by default. The optional `--fills` input is for a board without embedded
fills; do not combine two competing fill versions. Source mode returns `5` for
disconnected groups and `6` when the geometric report is connected but its native
verification remains outstanding. Refill and run native DRC separately on a copy.

KiCad's **Remove islands** settings are **Always**, **Never**, and **Below area
limit**. They can remove unwanted isolated copper; they cannot create a missing
electrical connection. KiCad also retains islands in completely unconnected
zones regardless of this setting. See the [KiCad zone documentation](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html).
After the chosen fill policy is applied, check which pad groups actually reach
the source. Use a track, copper bridge or layer transition only for groups that
still need a connection. Existing `autoroute.contact_via.stitch` judges candidate
island joins with fresh native connectivity and DRC; its strict improvement gate
rejects a redundant via that joins nothing new. No zone settings or user copper
were changed while recording this lesson.
