# Schematic review starting point

The existing combined review has an optional schematic panel. Build a data-only
playground using `kfr review playground --fusion <archive> --root <new-root>`;
use `--no-publish` while preparing its first review. Then:

```powershell
python -m kicad_fusion.review.schematic --root <playground> --out evidence/schematic-r1 --source project/source/design.sch --library <library.flbr>
python -m kicad_fusion.cli review refresh --root <playground>
python -m kicad_fusion.cli review serve --root <playground> --port <port>
```

The schematic command exports every sheet through the configured KiCad engine,
runs ERC without exclusions or severity changes, and compares source terminal
multisets with engine XML when a source schematic is supplied. Exit 5 retains
findings; exit 6 means no failing check but the overall review remains unqualified.
It copies the original library without merging it into the design. The project
inputs, plots and check reports are hashed and checked before the page is built.

When a converted project lacks schematic pen defaults, the engine may plot wires
and junctions almost invisibly. `--plot-template <installed-template.kicad_pro>`
fills only missing drawing thicknesses and junction size on a separate plot copy.
The template, plot copy and changes are recorded; original CAD, electrical rules
and ERC inputs stay untouched. Fit includes artwork outside the paper boundary.

The first circuit sheet opens at a reading scale above the existing board,
component and release panels. Small labels target 16 screen pixels; Whole sheet
is an explicit overview mode. A clickable miniature, component jumps and text
search navigate the circuit. Selected text also appears at normal UI size in
the sidebar. Dark theme and Clear text are reversible display options; the
latter uses the engine SVG's own text strings, anchors and text lengths instead
of its stroked glyphs. Expand gives the drawing the full window. No symbol, wire,
label anchor or CAD text size changes. Sheet selection, pan/zoom, located notes
and JSON note export are available.
The schematic defaults to a dark background with light text, green wires and red
symbols. Its explicit palette applies to the drawing and overview without image
inversion. The Dark theme control remembers the viewer's choice across reloads;
light mode restores the original plot colors. This display preference is separate
from the revision-bound notes and does not change CAD or check results.
Notes stay in browser storage under the evidence revision, never transfer silently
to another revision, and do not grant approval. Export and share the notes to bring
them back into the work. Shared note storage, schematic task assignment, ERC
location navigation and automatic edit replay are not implemented. The panel's
capability table records those gaps.

Proposed review loop: mark circuit questions, agree on intended changes, edit a
working copy, compare connectivity and rerun ERC, then review the new revision
before updating the PCB. This is a provisional process, not established doctrine.
Source parity does not qualify the circuit; ERC findings in a converted project
must be distinguished from native source-design defects. Native Fusion acceptance
and schematic-to-PCB synchronization remain separately unverified.

Check with `python -m unittest tests.test_schematic_review tests.test_review_page`.
The browser probe `tests/browser/probe_schematic_review.mjs` drives the served
panel, verifies note persistence/export and captures its actual rendered state.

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
