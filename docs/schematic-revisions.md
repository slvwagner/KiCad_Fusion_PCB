# Explicit schematic revisions

For measured failure modes, regression commands and remaining qualification
work, read the [agent handoff](schematic-pcb-review-findings.md).

`kicad_fusion.review.schematic_revision` applies a JSON recipe to a fresh copy of
an existing KiCad project. Use it when electrical intent changes during schematic
review and the routed PCB must remain a clearly identified baseline.

```powershell
$env:PYTHONPATH='src'
python -m kicad_fusion.review.schematic_revision --root <playground> --plan <recipe.json> --out changes/<revision> --publish
```

The recipe and engineering requirements are project data. The builder, drawing
operations, verification and review publication live in this repository. The
output directory must be new. No operation changes the source CAD, existing board
geometry, project rules, netclasses, severities or waivers.

The recipe declares:

- A hash-bound baseline review source, schematic sheet and pinned engine version.
- Drawing operations identified by UUID and the hash of the complete object
  before editing. Removals are restricted to drawing objects. Label changes retain
  plain local labels; no implicit conversion to global-label tags occurs.
- Added parts selected from installed KiCad libraries, with every pin assigned to
  a named net or explicitly left unconnected. Pin types come from the library.
  Symbol units, footprints, component metadata and field positions are explicit.
- Wire paths using terminal identities or sheet coordinates. Remaining connections
  use short named stubs. Pin landings use the existing verified transform;
  unsupported mirrored target instances refuse the build.
- Each existing terminal that moves, with its old and new complete net name.
- An immutable connector pin-to-net contract, plus engineering assumptions and
  unresolved requirements.

The native engine exports both netlists. The builder compares complete terminal
multisets against the baseline plus exactly the declared moves and additions.
Open-terminal names are normalized without losing reference or pin identity.
An unintended short, omitted connection or changed connector pin fails the build.
The original project settings, board and model bytes are independently rechecked.
Optional `power_symbols` entries replace matching local labels with installed,
single-pin native power symbols (for example `{"GND": {"symbol": "power:GND"}}`).
Their definitions are included in the portable library. References are hidden;
`show_value: true` retains the voltage text for symbols such as +5 V. Existing
single-pin supply annotations are promoted in place, preserving their terminal
identity, and redundant labels on their connected wires are removed. This avoids
drawing a second ground glyph beside the imported one.
Existing annotations also receive the canonical artwork; promoting only their
electrical type is insufficient. A per-net graphical audit refuses mixed glyphs,
duplicate anchors and remaining plain power labels. See the
[recorded power-symbol consistency correction](power-symbol-consistency.md).
Native power symbols introduce global net names: declare each scope change in
`net_renames`, such as `{"/Sheet/GND": "GND"}`. The terminal comparison applies
exactly those renames and still checks every terminal, including connector pins.
Input plans and source contracts are saved as immutable snapshots so advancing the
current review does not invalidate the evidence about an earlier revision.

Fresh ERC and schematic-parity DRC reports retain every finding. Exit `5` means
findings remain; `6` means the checked intent has no findings but physical
implementation is not verified; `2` means the revision could not be built.

Publication retains the existing review controls, downloads, selection and 3D
capability. It identifies the PCB and supplied assembly as baseline evidence,
adds open work items for implementation and qualification, and leaves comparison
with the original Fusion circuit `not_verified`. A source archive is historical
evidence until an actual corresponding Fusion revision has been produced and
checked. A native terminal match does not establish PCB routing, power capacity,
stability, noise, calibration, thermal performance or machine compatibility.

## Component envelope proposal

An optional `placement_envelope` provides top-view positions in millimetres
relative to the board outline origin. The companion `placement_envelope` module
produces JSON measurements and an SVG proposal without changing the PCB.

It checks conservative courtyard/pad rectangles, declared existing body extents,
drill dimensions, same-side overlaps and a rectangular board boundary. A board
with cutouts or a nonrectangular outline is refused. Source body evidence must be
hash-bound in the recipe. Missing body outlines are listed explicitly. This is a
packing proposal: copper, pours, keepouts, routing access, height and enclosure
clearance still require separate checks. Component fit alone is not routing proof.

## Fusion schematic candidate

`kicad_fusion.review.fusion_schematic_revision` exports the checked revision into
a copy of its paired Fusion archive. Supply `--root`, `--revision`, `--source`,
`--out`, and the explicit `--native-y-offset` defining the source sheet's Y-axis
conversion. `--publish` adds candidate downloads beside the existing KiCad package.

The exporter retains existing native devices, rebuilds net segments from the
checked KiCad wires, and checks native pin landings against every physical
terminal. Added devices currently support unrotated single-unit symbols with
straight lines and rectangles, rectangular/rounded SMD pads and circular plated
holes. New package artwork contains pads only; silk and other non-copper package
graphics are not exported. Unsupported primitives refuse export.

The archive's PCB and other documents remain unchanged. This creates a schematic
candidate, not a synchronized or routed PCB. A separate projection makes pin
labels uniformly visible because the existing importer refuses mixed visibility;
that projection is reimported and checked with KiCad's native netlist engine.
It verifies electrical connectivity, not native Fusion reopening or graphical
equivalence. Those remain `not_verified`, and successful candidate generation
returns exit `6`. Original and projected files are kept separately.

## Routed PCB delivery

`review.board_revision` applies declared footprint additions, pad-net changes,
ground-pour reassignment and reference-text positions on fresh project copies.
Net reassignment is an explicit input, not an inference from a pour's name.
Existing project rules are preserved byte for byte. `review.route_corridor`
includes footprint-carried board cutouts and checks complete copper/net multisets
after native zone refill; equal track/via counts cannot detect reassigned vias.

`python -m kicad_fusion.review.board_delivery --root <playground> --plan <json>
--out <new-relative-directory> --publish` packages a completed routed candidate.
The plan provides hash-bound `board`, `schematic` and `source_step` records,
explicit `missing_models`, and the review `title` and `scope`. It copies current
schematic files into the routed project, attaches portable models, runs native
DRC/ERC, refuses open connections or schematic mismatch, and publishes the
KiCad archive with regenerated board/3D/schematic evidence. Remaining findings
are retained. Historical Fusion candidates are labelled historical: this command
does not update native Fusion board documents.

Source STEP occurrence positions and rotations must match retained parts. New
parts use their declared library models; missing exact models remain explicit
and selectable by origin markers. Source board thickness and enclosure fit are
separate qualifications. Native KiCad GLB exports retain their right-handed
frame: X is board X, Z is board Y, and model height is Y, all in metres.
Do not mirror the assembly to match the current 2D view: it already displays
KiCad coordinates directly. Selection pivots use the same native frame.
Regression coverage checks unchanged asymmetric exported triangles and transforms,
real browser selection, and top/bottom camera axes. Inspect readable lettering
on both faces; matching placement centres alone cannot establish handedness.

### Explicit manufacturer models

The delivery plan can supply `model_assignments`, keyed by reference. Each entry
names the exact `footprint`, a hash-bound `source` STEP record, its `source_url`,
and `bounds_mm` in local STEP coordinates. Optional `contact_bounds_mm` maps pin
numbers to the expected bounds of individual contact solids. The model checker
requires a unique solid match for each declared contact and checks that its centre
lands on the correspondingly numbered copper pad. This currently supports
unrotated models on rectangular pads; it refuses unsupported contact transforms.
Full solid-shape qualification and solder-joint suitability remain separate.

The model is copied into the portable project's `models/` directory. Both the
placed footprint and its project library entry receive the same project-relative
assignment, so opening the archive or refreshing from the library retains it.
The source URL, hash, measured dimensions and numbered-contact checks travel in
`models.json`. The KiCad archive includes the STEP bytes. The browser probe's
optional `--model-reference=<reference>` checks actual rendered geometry and shared
selection for that component and captures a close-up.

For a saved, connected KiCad revision, set `model_mode: "preserve"` and point the
plan's board and schematic records at a verified intake's `saved/` project.
Include the hash-bound `intake.json` record as `intake`. The delivery builder
verifies the complete intake, retains its project rules and model assignments,
and packages those saved files; it does not replay the earlier circuit recipe.
The existing zero-open/zero-parity delivery checks still apply, and other DRC
findings remain visible. This is a KiCad review update, not a Fusion return.

A verified whole-board translation also translates measured body-selection
outlines. The STEP outline Y axis points opposite to PCB Y. Reuse requires the
same model bytes and transforms (allowing only numerical serialization noise),
footprint family, side and orientation. Translation evidence is accumulated
through earlier reviews so a later refresh does not lose the original outlines.

A footprint's model filename does not establish that the model is installed.
Check the file itself before classifying a gap. For TI parts, the public CAD
catalogue at `https://webench.ti.com/cad/cad.cgi?partno=<MPN>` can provide a direct
package STEP link even when the current product page routes through an embedded
provider. Use the manufacturer's actual link, verify the package variant and
numbered contacts, and retain its source page and file hash as project evidence.

## Repairing F8 library and pad warnings

`python -m kicad_fusion.review.f8_cleanup --root <project> --plan <json>
--out <new-directory>` operates on a verified saved-project intake. The plan
provides hash-bound `intake` and matching native `native` archive records,
the new footprint-library nickname, explicit `support_references`, and `nc_pins`
declarations (library, symbol, number, name, local pin position/length and affected
references). Missing NC pin declarations must be grounded in the device drawing;
an unconnected pad is not automatically an NC pin or a mechanical land.

The native footprint writer exports per-reference templates so local footprint
overrides are preserved. Only unqualified board/schematic footprint identifiers
are replaced. The existing `f8_project` adapter is scoped to the declared support
references and requires native evidence that their mechanical pads are unmapped
and unconnected. Their pad UUIDs and native names remain in `pad-projection.json`.
Physical NC pins retain their actual numbers and gain explicit schematic pins
and no-connect markers instead of becoming anonymous mechanical lands.

Both native netlists are compared as complete terminal multisets; only declared
NC terminal additions are permitted. The entire PCB is compared after reversing
only those declared logical edits. Geometry, tracks, vias, models, placement,
existing nets and rules must remain unchanged. A separate audit checks library
resolution, schematic/board footprint assignments and every numbered pad's pin
coverage. Native ERC and DRC reports retain unrelated findings.

The hash-bound cleanup report can be supplied as `f8_cleanup_report` to the
delivery builder. This preserves measured body-selection outlines across the
verified footprint-identifier changes. The report distinguishes an automated
warning-cause audit from an actual GUI F8 rerun; producing it returns exit `6`
while the GUI check remains `not_verified`. Do not claim a clean GUI update from
a structural audit alone.

Session verification, 2026-11-19: the original F8 report had 26 warnings and
zero errors. The repaired copy's automated warning-cause audit reported zero,
with native terminal-delta and physical-geometry checks passing. After opening
the repaired project, the user reported: "good no erros anymore". Record this
as user-reported native F8 success, separate from the automated checks; a new
machine-readable GUI report was not captured. This does not close the remaining
PCB DRC findings or change the builder's default `not_verified` GUI status for
future projects.

## Verification commands

```powershell
python -m unittest tests.test_schematic_revision tests.test_placement_envelope tests.test_f8_cleanup tests.test_f8_project tests.test_no_literals
python -m kicad_fusion.cli review verify --root <playground>
node tests/browser/probe_schematic_review.mjs <loopback-url> <evidence-directory> <new-reference> --component-selection
```

The browser check includes filled-symbol contrast in both themes. KiCad's pale
symbol background receives an explicit dark palette entry; light mode retains
the original artwork colors.

## Importing a source layer stack

`python -m kicad_fusion.review.source_stack_revision --root <playground>
--design <source.f3z> [--publish]` creates a revision using the source stack without
changing routing or project rules. Its recipe records the source hash and the
operation performed; it does not invent an owner decision or approval date.
Engineering decisions remain project data.

The report preserves the native DRC exit code. The command returns `5` for DRC
findings (including unconnected items and schematic parity), `6` when verification
is incomplete, and `2` for tooling failure. Creating or publishing the artifact
does not imply verification: Fusion and fabricator confirmation remain explicitly
`not_verified`.

Board revision placement checks resolve imported reference aliases before deciding
which footprints are new. Retained aliases receive the schematic's value and
native pad nets. A symbol excluded from the board cannot be retained through an
alias; removing its existing footprint requires an explicit removal in the recipe.

## STEP frame and model evidence

STEP review and assembly-model attachment anchor XY translation to the board's
Edge.Cuts centre-line extents (including footprint edges and arc extrema), then
require every component to agree within the existing placement tolerance. Moving
components alone cannot establish a new board frame. Missing or unsupported
outline geometry is refused. Matching extents establish translation only; full
outline equivalence and model qualification remain unverified.

When a board revision brings project-local models into a schematic revision,
each model must match its recorded model hash. Older revisions may retain models
already hash-bound by the baseline; newly introduced models require a manifest.
Both source and copied model paths are checked again at the end of the build,
and STEP/STP/WRL files are included in the output manifest. A later model edit
therefore invalidates the revision evidence rather than silently replacing it.

## Keepouts in the board review

The copper-pour selector lists electrical copper zones only. Rule areas carry
restrictions, not net membership, and are excluded from pour counts and saved
island counts. The separate **Keepout areas** layer draws dashed, unfilled
boundaries; it starts hidden and follows the selected face and X-ray setting.
Board and footprint rule areas retain their native layers and restrictions.
This display operation does not change the CAD, copper fills or routing rules.
