# Schematic review starting point

For electrical changes to an existing project, use the
[explicit schematic revision workflow](schematic-revisions.md). It verifies the
declared terminal changes and connector contract while keeping the retained PCB
and 3D assembly visibly identified as baseline evidence until implemented.

The combined review has an optional schematic panel and links to a dedicated
schematic workspace generated from the same evidence. Build a data-only
playground using `kfr review playground --fusion <archive> --root <new-root>`;
use `--no-publish` while preparing its first review. Then:

```powershell
$env:KFR_KICAD_ROOT='<KiCad installation directory>'
python -m kicad_fusion.review.schematic --root <playground> --out evidence/schematic-r1 --source project/source/design.sch --library <library.flbr>
python -m kicad_fusion.cli review refresh --root <playground>
python -m kicad_fusion.cli review serve --root <playground> --port <port>
```

The server process must inherit `KFR_KICAD_ROOT` too, including when launched in
the background. Setting it only for an earlier export does not configure a later
server. `GET /api/kicad` reports `available: false` and disables the launch button
when the configured installation's `bin/kicad.exe` cannot be found. Restart the
server with the setting and reload the page; existing editable workspaces are
preserved.

The schematic command exports every sheet through the configured KiCad engine,
runs ERC without exclusions or severity changes, and compares source terminal
multisets with engine XML when a source schematic is supplied. Exit 5 retains
findings; exit 6 means no failing check but the overall review remains unqualified.
It copies the original library without merging it into the design. The project
inputs, plots and check reports are hashed and checked before the page is built.

The command also judges its own picture. Every wire and junction of each sheet
file is looked up in the engine's export of that sheet, by end points and
position and not by count: a wire that exists and is drawn with no visible
stroke, or a junction drawn as a degenerate dot, fails the check
`schematic_wire-drawing` (badge *Wires drawn*, exit 5), and one that cannot be
found in the export at all leaves it `not_verified`. The usual cause is a net
class in the project file without its schematic fields
(`python -m kicad_fusion.schematic_defaults check <project.kicad_pro>`; `repair`
adds only the missing fields and reports the file's sha256 before and after;
[findings.md](findings.md), "A net class without its schematic fields draws no
wires").

When a converted project lacks schematic pen defaults, the engine may plot wires
and junctions almost invisibly. `--plot-template <installed-template.kicad_pro>`
fills only missing drawing thicknesses and junction size on a separate plot copy.
The template, plot copy and changes are recorded; original CAD, electrical rules
and ERC inputs stay untouched. Fit includes artwork outside the paper boundary.

The first circuit sheet opens fitted to the available view above the existing
board, component and release panels. Read labels explicitly zooms to a reading
scale where small labels target 16 screen pixels; Whole sheet restores the fitted
overview. A clickable miniature, component jumps and text
search navigate the circuit. Selected text also appears at normal UI size in
the sidebar. Dark theme and Clear text are reversible display options; the
latter uses the engine SVG's own text strings, anchors and text lengths instead
of its stroked glyphs. Expand gives the drawing the full window. No symbol, wire,
label anchor or CAD text size changes. Sheet selection, pan/zoom, located notes
and JSON note export are available.
The schematic defaults to a dark background with light text, green wires and red
symbols. Its explicit palette applies to the drawing and overview without image
inversion. The page's Light/Dark mode switch and the schematic's Dark theme
checkbox control the same persisted preference. Both the drawing and overview
follow it immediately and after reload; old drawing-only preferences are ignored.
Light mode restores the original plot colors. This display preference is separate
from the revision-bound notes and does not change CAD or check results.
Notes stay in browser storage under the evidence revision, never transfer silently
to another revision, and do not grant approval. Export and share the notes to bring
them back into the work. Shared note storage and automatic edit replay are not
implemented. The embedded panel remains available during workspace development.

## Schematic viewport behavior

On screens with at least 1920 CSS pixels of viewport width, the combined review
places the schematic and board side by side. Narrower windows stack them. Both
panels retain their controls, notes/findings and selection behavior; board sidebar
resizers remain usable. Expand still opens the schematic across the window.
This is shared responsive CSS in `review/assets/review_layout.css`, applied only
when both schematic and board evidence are present. Browser zoom affects the
available CSS width and therefore the breakpoint. The dedicated schematic
workspace keeps its existing three-panel layout.
The browser probe accepts `--wide-layout` to check both arrangements at 1920,
2560, 1600 and 900 CSS pixels, including sidebar resizing, X-ray hit testing,
full-window expansion and the shared dark/light theme.

Both the combined panel and dedicated workspace embed the same renderer,
[`schematic_review.js`](../src/kicad_fusion/review/assets/schematic_review.js),
through `review.schematic.render`. View state is a map keyed by each sheet's
index in the current immutable review payload. It works with any sheet count,
including the root index sheet, and does not depend on display names, component
references, board dimensions or project paths.

| Action | Result |
|---|---|
| Open or reload the page | The first circuit sheet fits the available view, including artwork outside the paper boundary. |
| Visit a sheet for the first time | That sheet starts fitted. |
| Switch away and return | Restore that sheet's latest SVG viewBox (position and zoom) and its read/custom/overview mode. |
| Pan, zoom, use the miniature, Read labels or Whole sheet | The resulting view is retained when leaving the sheet. |
| Jump to a component, finding or note | Focus the explicit target even if the destination sheet already has a saved view; this becomes its latest view. |
| Reload, close the tab or open another tab | Start a fresh viewport map. Viewports are neither persisted in browser storage nor broadcast between tabs. |

Theme preferences and revision-bound notes retain their separate storage rules.
Cross-tab component selection can still focus a component; it does not transfer
the other tab's zoom or pan. These controls change presentation only, never CAD,
electrical connectivity or review findings. A canvas resize preserves the viewBox
in custom/overview mode; read mode retains its center and recalculates the viewBox
to maintain the target text size.

Rebuild with `python -m kicad_fusion.cli review refresh --root <playground>`;
do not patch generated HTML or add project-local JavaScript. Run the same browser
probe on the combined page URL and its linked `schematic-review.html` URL:

```powershell
node tests/browser/probe_schematic_review.mjs <combined-page-url> <combined-evidence-directory> <reference> --component-selection
node tests/browser/probe_schematic_review.mjs <workspace-page-url> <workspace-evidence-directory> <reference>
python -m unittest tests.test_schematic_review tests.test_schematic_workspace tests.test_no_literals
```

The browser probe compares actual SVG viewBoxes after reload and after switching
between independently panned/zoomed sheets. It also checks that Whole sheet
replaces a saved view, Read labels remains readable, and explicit component
navigation still centers its target. Multi-sheet assertions run when the review
contains more than one sheet; single-sheet reviews keep the reload/fit checks.

The dedicated workspace follows the board review's three-panel layout: sheets
and display settings on the left, the drawing and navigation in the center, and
ERC findings, component inspection and notes on the right. Sidebar resizing,
page theme, instruction dialogs, downloads and the KiCad launch panel reuse the
shared review implementation. The layout stacks on narrow screens. Both pages
and all reusable behavior are generated by this repository.

Click a symbol body, reference label or component-list entry to select it across
the schematic, PCB and 3D views. Ctrl/Cmd-click adds or removes a component;
Clear selection clears all three. Show PCB and Show 3D open the corresponding
board view. Selecting a component on the PCB or in 3D opens its schematic sheet
and centers the symbol in the drawing. With multiple components selected, the
most recently selected component is centered. A board click keeps the board
viewport in place. The dedicated workspace shares selection with the combined review
in other tabs on the same server origin, including selection made before 3D
loads. Selection is keyed by the board, root schematic and schematic evidence hashes and never
transfers to a different design revision. It is browser view state, separate
from shared finding assignments and review decisions.

Symbol hit regions come from the bound library graphics and visible pins, with
unit/style filtering and native-plot-tested right-angle rotations and x/y mirrors.
Unsupported transforms retain reference/list selection with an anchor marker.
Power symbols without footprints are explicitly identified. 3D instances without
a solid get a labelled origin marker when the evidence supplies that origin;
the marker is not component geometry. Reference matching here does not establish
native KiCad F8 identity or authorize a schematic-to-PCB update. A saved F8 text
report without input hashes is an observation, not proof about the current board.

ERC filters, Ctrl/Cmd and Shift selection, copy, assignment to user or AI,
editable instructions, Ignore with a reason, Restore and task export use the
existing revision-bound task service. Saving an AI assignment does not execute
work. Ignore records a review decision without changing ERC, waivers or approval.
The report identity binds the schematic evidence as well as the board. Decisions
are shared between browsers using the server; automatic transfer across changed
schematic revisions is not implemented. The capability ledger states this gap.

Finding navigation matches source symbol references or UUIDs within an identified
sheet, verifies those source bytes, and marks component anchors. It does not use
unchecked ERC coordinates as failing-pin positions. Unmatched sheets and items
remain `not_verified`; exact failing-pin/segment navigation is also `not_verified`.

Proposed review loop: mark circuit questions, agree on intended changes, edit a
working copy, compare connectivity and rerun ERC, then review the new revision
before updating the PCB. This is a provisional process, not established doctrine.
Source parity does not qualify the circuit; ERC findings in a converted project
must be distinguished from native source-design defects. Native Fusion acceptance
and schematic-to-PCB synchronization remain separately unverified.
Approved additions to a component's physical pad mapping can be rebuilt in both
source and KiCad using the [added-pad connection workflow](pad-connections.md).

Check with `python -m unittest tests.test_schematic_review tests.test_schematic_workspace tests.test_review_page`.
Selection-specific checks are `tests.test_schematic_selection` (set
`KFR_KICAD_ROOT` for the native mirrored-symbol oracle) and
`node tests/browser/probe_schematic_review.mjs <combined-review-url> <evidence-directory> --component-selection`.
The latter checks actual schematic/3D pointer clicks, multiple selection, pan,
lazy loading, separate tabs, changed-revision rejection and missing-solid markers.
See [board review](board-review.md#supplied-step-assembly) to bind a STEP assembly.
The browser probe `tests/browser/probe_schematic_review.mjs` drives the served
panel or dedicated workspace, verifies note persistence/export and captures its
actual rendered state. Workspace checks additionally exercise column geometry,
sidebar resizing, filtering, selection and component navigation. Its optional
`--task-actions` argument requires a disposable task database; never run that
mode against the user's review state. Serve the frozen review through
`review.server.ReviewFiles` and `make_server` with a separate `TaskStore` path to
exercise assignment, instructions, Ignore/Restore, reload persistence and export.

## Rebuild a corrected schematic from its source

The converter preserves source pin lettering separately from visible lead geometry,
and preserves source reference/value positioning, size, alignment and hiding. A
saved Fusion/EAGLE schematic can be reapplied to a new copy of the imported project:

```powershell
python -m kicad_fusion.emit.reimport_schematic --source <source.sch> --project <baseline-project> --out <new-candidate-project> --expected-version <engine-version> --drawing-template <installed-template.kicad_pro>
python -m kicad_fusion.review.schematic --root <playground> --project <candidate-relative-path> --out evidence/schematic-next --source <source-relative-path> --plot-template <installed-template.kicad_pro>
python -m kicad_fusion.cli review refresh --root <playground>
python -m kicad_fusion.cli review verify --root <playground>
```

Reconstruction retains PCB/rule/model files and rejects changed electrical objects
or symbol body geometry. Source netlist parity is checked independently by KiCad.
The optional drawing template supplies only absent schematic pen settings to the
deliverable project too, so the editor and review use the same drawing defaults.
Existing pen settings, PCB constraints and other project settings cannot change.
This rebuilds from the declared source; it is not a merge of separate KiCad edits.
The optional review `--project` replaces the package and all design bindings
together, requires the retained board hash, and keeps the existing review policy.
The earlier project and review remain available. Native checks use private config
and document directories, including the preliminary engine-version query.
KiCad's symbol-level pin-name/number switches preserve uniform source lettering
visibility. Mixed per-pin lettering policies currently refuse with an explicit
conversion error; per-pin `effects.hide` was not honored by the native plotter.

## Check the launch and presentation fixes

An isolated export used to start an unisolated `--version` subprocess while
preparing its English-language profile. Under restricted filesystem access that
probe attempted to initialize the user's Documents directory and timed out with
access-denied messages. Supplying private config/document homes to the same
executable returned its version successfully. Version probes now use the supplied
private profile or a temporary one, with no recursive profile setup. Background
schematic checks suppress Windows crash dialogs but still reject failed exits.
This fixes the reproduced startup failure; the reported native memory-access
dialog had no retrievable Windows crash record, so its exact fault stack is unknown.

```powershell
python -m unittest tests.test_env_hardening tests.test_kicad_language tests.test_schematic_presentation tests.test_schematic_review
# With KFR_KICAD_ROOT set, the presentation suite also checks native SVG leads,
# absence of source-hidden pin numbers, and engine-exported source connectivity.
node tests/browser/probe_schematic_review.mjs <served-url> <evidence-directory> <reference>
```
