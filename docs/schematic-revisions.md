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

## Verification commands

```powershell
python -m unittest tests.test_schematic_revision tests.test_placement_envelope tests.test_no_literals
python -m kicad_fusion.cli review verify --root <playground>
node tests/browser/probe_schematic_review.mjs <loopback-url> <evidence-directory> <new-reference> --component-selection
```

The browser check includes filled-symbol contrast in both themes. KiCad's pale
symbol background receives an explicit dark palette entry; light mode retains
the original artwork colors.
