# Provenance

Where the code and knowledge in this repository came from.

Everything listed here originates in `D:\Projects\MotionController_teensy_4.1`
(the "source project"). Recorded against:

    commit  7eec3d5613295ff6317772a0f9c9436221224a6e
    date    2026-10-10T17:57:56+02:00

Hashes are the first 16 hex characters of the sha256 of each source file at that
commit. Re-check before trusting a row:

    sha256sum <path>

## Shared library contracts reviewed on 2026-11-20

The following current sibling files were inspected before implementing reusable
local Fusion device families. The implementation is independent and imports no
sibling code. Source-specific part choices, reference designators, managed URNs
and filesystem paths were not adopted. Hashes below are the first 16 SHA256 digits.

| Source | Here | Source sha256 | Contract adopted |
|---|---|---|---|
| `hardware/tools/fusion_library_usage.py` | `src/kicad_fusion/emit/fusion_catalog.py` | `049c97ef4c7bca83` | Retain used device variants and their symbol/package dependencies; update schematic and board caches together; preserve per-instance values and geometry. |
| `hardware/docs/fusion-standard-libraries-2026-09-29.md` | `docs/exchange.md` and shared-library regression cases | `e1896fe51a700a91` | Standard R/C families use package variants rather than per-reference or per-value clones; managed library identities remain authoritative. |
| `hardware/skills/kicad-pcb/references/component-standardization.md` | `src/kicad_fusion/emit/fusion_catalog.py` verification boundary | `e1c69a463e279181` | Matching nominal values/sizes is not compatibility; preserve pin/pad mappings, instance requirements and real geometry. |

## Why this file exists

The source project's 190 commits contain both the best and the worst of what we
have. The best is a proof discipline and ~2,900 lines of field manual; the worst
is ~290 one-off scripts (`apply_*`, `diagnose_*`, `finish_*`, `_2026*`) with
module-level constants that encode one board's topology and cannot be reused.
Separating those two is the whole point of this repository, and a claim of
separation is worthless without a record. This is that record.

## Adopted into `src/` (behaviour copied, adapted for this package)

| Source | Here | Source sha256 | Notes |
|---|---|---|---|
| `hardware/tools/cad_io.py` | `src/kicad_fusion/io.py` | `7554a37c29836ce8` | Logic unchanged: temp file + `replace`, no-op on identical bytes, concurrent-edit assertion, Windows `EACCES`/`EINVAL`/`EBUSY` retry. Added typing, chunked hashing neighbours, and `write_json`. |
| `hardware/tools/native_schematic.py` | `src/kicad_fusion/synth/wire.py` | `a547d7387d3f2f5f` | `class Router` only. Costs preserved: base 1, turn 2, foreign-net 12. Grid `1.27` and the pin-launch reservation are the source's. |
| `hardware/tools/native_fusion_exchange.py` | `src/kicad_fusion/emit/fusion.py` | `36d8743f943d8f6c` | The **contract only**: replace the schematic and board blobs inside the original containers, leave every other archive member byte-identical. Reimplemented rather than copied — this writer resolves a document by suffix and refuses an archive that holds more than one match, where the source's job was to preserve a specific stack for one design. |
| `hardware/tools/fusion_handoff.py` | `src/kicad_fusion/emit/native_layers.py` | `ed023a780e119b6e` | The **transform only**: renumber the copper to the native extended IDs (`14→302`, `15→303`, `16→304`, via extent `16→64`) and lift `<layers>`, `<designrules>` and the stackup from a native document. The source's path resolution, git handling and publication steps are not carried over. |

The source file has no coupling to any board, so it is adopted rather than
vendored behind an adapter — an adapter for 38 lines would be ceremony.

### What changed in the router, and why

Four departures. The first two are corrections to the ported algorithm, found by
KiCad's own netlist and ERC refusing the sheets the faithful copy produced; the
last two are this package's requirements.

1. **A cell holds a *list* of occupants, not one.** The source keeps a single
   `(net, axis, endpoint)` per cell, which cannot express "two nets cross here
   without joining". That is the one distinction the whole router turns on —
   crossing is fine in KiCad, overlapping is a short — so it is made explicit
   rather than approximated. `_claim` refuses only a *collinear* foreign claim.
2. **The interior of a routed path is claimed, and a net that would still touch a
   neighbour is unrouted rather than emitted.** The source leaves searched-path
   interiors out of its occupancy map, and derives junctions afterwards; since
   splitting a tree at its branch points turns an interior node into a wire
   *endpoint*, a net merely crossing another's branch point is joined to it. The
   source could not see this coming either — where a tree branches is only known
   once the whole tree exists — so the check is made after the fact.
3. **Dead-end spurs are pruned, and junctions are only where three wires meet.**
   The source splits at bends too, which is right (a KiCad wire is two points), but
   it does not distinguish a bend from a junction; reporting every bend as a
   junction put 36 dots on a four-net sheet.
4. **The search is bounded by the sheet, not by the source's hardcoded
   `6..323, 8..216`**, which is one board's grid.

Not taken: everything around the class — `configure_symbols`, `redraw`,
`compact_two_pin`, and the rest of that file's single-board hardcoding.

## Adopted into `src/` — from a trial checkout, not the source project

2026-10-23.  These come from the freerouting staged-routing pipeline in
`E:\Projects\di16do8-io24-trial-20261015\worktree\hardware\internal\di16do8-routing-2026-10-12\work\preview\route\` —
a git-less trial folder, so the hashes below were measured on the live files the
day of the port (`sha256sum`, first 16 hex).  The land here is
`src/kicad_fusion/autoroute/`, generalised: every board-specific value the
sources baked in (the rank table, the class names, the minimum width, the CLI
path) is a parameter now, and the measured defects the port fixed are named in
the Notes.  The pcbnew-side operations run through a worker spawned under
KiCad's bundled python (`autoroute/worker.py`), because this package never
imports pcbnew in-process.

| Source | Here | Source sha256 | Notes |
|---|---|---|---|
| `route/export_dsn.py` | `autoroute/boards.py` `export_dsn` | `f3ecaba22a550203` | Verification strengthened: pin counts checked against netted pads, per-layer copper length compared (wires merge polylines, so length, not count); refuses a truncated export instead of printing it. |
| `route/import_ses.py` | `autoroute/boards.py` `import_ses` | `42f5192fe877c789` | **Fixed a fail-open defect:** the source printed the import's `False`, saved the partial board and exited 0. Here a refused import raises before any write; a failed refill likewise. Refill stays after `BuildConnectivity` (the stale-fill trap is the same). |
| `route/split_dsn_classes.py` | `autoroute/dsn.py` `split_classes` | `6ee57b4fdc75766c` | Rank is a callable parameter; the source's per-board rank table did not come over. The degenerate-rank refusal (a constant key looks like it ran) is ported; two source classes with different rules now refuse to flatten. |
| `route/rank.py` | not ported | `e7cc90d74b195da7` | The table is one board's net names; what transferred is the *shape* (one callable, degenerate check) and its doctrine, both in `dsn.split_classes`. |
| `route/dsn_stage.py` | `autoroute/dsn.py` `stage_by_pins` | `175bdac8b99625d7` | Stage decision is the `keep` predicate parameter. The `-inc`/fanout and session-append traps are kept in the docstring next to the code that defends against them. |
| `route/ses_nets.py` | `autoroute/ses.py` | `2ed834fd56619146` | **Fixed the parser:** names read quoted or bare (the source read bare nets as the first quoted via padstack), vias counted with or without `(type ...)`. Comparison reports loss symmetrically. |
| `route/connectivity_report.py` | `autoroute/boards.py` `net_clusters`/`clusters_differ` | `7755c061bf860aff` | **Fixed an asymmetric default** (`before.get(n,0)` vs `after.get(n,1)`) that could report a phantom loss; one-side-only nets are named. |
| `route/measure_route.py` | `autoroute/measure.py` `measure_route` | `76a6ea4e060db6cd` | **Fixed stale-evidence acceptance:** the report's `source` must name the board passed, or it is refused. Cap caution comes for free via `fab.gate.parse_drc_report`; the hardcoded CLI path is `env.kicad_cli()`. |
| `route/clean_dangling.py` | `autoroute/boards.py` `clean_dangling_round` | `38bbc7fccead369d` | One round per call stays, with the dead-SWIG reason kept. Default DRC runs with `--refill-zones` (a stale pour makes false dangling verdicts); the finding kinds are the `kinds` parameter. |
| `route/widen_tracks.py` | `autoroute/boards.py` `widen_below` | `34c89eb3bc248126` | **Fixed the hardcoded floor:** the default minimum is each net's own netclass width (multi-floor boards stay multi-floor), and a net with no resolvable class width is refused by name. Only ever widens upward. |

### The maze router and the per-ball access gate

From `D:\Projects\wagniusMotion\hardware\internal\di16do8-stub-return-2026-10-21\routing_adapter\`
(and the trial report the lessons were measured in), hashes measured the day of
the port.  Re-implemented, not adapted: the source couples its search to
shapely/numpy and the EAGLE XML tree, and this package runs on the standard
library alone, so the landings re-state the same constructions over this
repo's sexpr model.  The directory's own `source.json` pins
`a55757c8…`/`b190c1cc…` for these files -- stale already at port time (another
binding the audit found first); the live hashes below are the ones checked.

| Source | Here | Source sha256 | Notes |
|---|---|---|---|
| `routing_adapter/grid_multilayer_routes.py` | `autoroute/maze.py` | `fd51a9da63cd1997` | Behaviour re-implemented stdlib-only: true-rotation rounded-rect pads, drilled-only hole clearance, strict sign-change crossing, terminal-centre stubs, anchor lattice, density ordering, exact acceptance against full copper, engine (not raster) has the final word. The numpy/shapely raster sharding did not come over -- windowed calls are the stated limit. |
| `routing_adapter/route_supply_fanouts.py` | `autoroute/maze.py` `BoardModel` | `8e06e284b66c7210` | The copper/clearance model: required-gap by netclass pair (same-net via->SMD keeps its clearance), keepouts, drill-to-drill as its own class. The polygon `planes()` helper and EAGLE XML mutation did not come over -- board-specific pour shapes, and boards here are written through sexpr. |
| `place/PLACEMENT-REPORT.md` (trial `E:\Projects\component-placement-rework-trial-20261019`) | `autoroute/maze.py` + `autoroute/access.py` | `2f6f793bc84098d7` | The measured hardening list the port encodes: mid-track DRC endpoints, zone-as-non-obstacle, refill after `BuildConnectivity`, a route kept only when the engine's count falls, and the access gate's honest construction (T-joins count, a pour's outline is the witness, never the blob). |


## Vendored verbatim into `vendor/legacy/`

The schematic converter and its two dependencies, copied byte-for-byte except
where noted below. These are driven through the single adapter
`src/kicad_fusion/emit/legacy_sch.py` — renamed from `kicad_sch.py`, a name
reserved for the synthesizer emitter that writes sheets from a spec.

| Source | Here | Source sha256 | Lines |
|---|---|---|---|
| `hardware/tools/kicad_schematic_export.py` | `vendor/legacy/kicad_schematic_export.py` | `1b99cf95bce3b38a` | 1478 |
| `hardware/tools/schematic_geometry.py` | `vendor/legacy/schematic_geometry.py` | `b3f64a929b9b7f31` | 96 |
| `hardware/tools/validate_kicad_hierarchy.py` | `vendor/legacy/validate_kicad_hierarchy.py` | `30aa7f0215e1bc3b` | 96 |

### Patch applied to `kicad_schematic_export.py`

One line, marked `kfr-patch` in the file. Original sha256 `1b99cf95bce3b38a`,
patched sha256 `6738bb909cd017ce`.

    --- a/vendor/legacy/kicad_schematic_export.py
    +++ b/vendor/legacy/kicad_schematic_export.py
    @@ emit_sheet, label emission @@
    -            theta = float(rot.replace('R', '') or '0') % 360
    +            # kfr-patch: EAGLE label rots may carry the mirror prefix ('MR0').
    +            # Stripping only 'R' leaves 'M0' and float() raises.  Every other
    +            # site in this file strips 'MR' first; this one did not.
    +            theta = float(rot.replace('MR', '').replace('R', '') or '0') % 360

Why: EAGLE label elements can carry a mirrored rotation such as `MR0`. This site
stripped only `R`, leaving `M0`, and `float()` raised — so any schematic with a
mirrored label failed to convert. Every other rotation site in the file strips
`MR` first. The fix is to match them.

Recorded rather than fixed from outside because the fault is inside a 400-line
function that cannot be wrapped.

## Provenance of behaviour that is *not* copied

Two things the adapter does differently from the vendored code. Both are
documented in `src/kicad_fusion/emit/legacy_sch.py`.

- **`calibrate_transform` is replaced.** The vendored version brute-forces the
  EAGLE `rot` -> KiCad `(angle, mirror)` map against the pin-landing oracle, then
  asserts the winner matches an analytic formula, and aborts on disagreement. The
  formula is correct; the brute force is not, because the oracle it fits against
  shares the converter's own mirrored transform. Measured against the netlist
  oracle on a real board, the brute force picked a candidate that put 8 nodes on
  the wrong nets while the formula's candidate was exact. The replacement emits
  the formula and *records* the disagreement as a finding.
- **`symbol_graphics` is extended** to handle `polygonshape`, a Fusion-era filled
  shape the vendored code never met (it raises on unknown graphics, which is the
  right default). The extension is a wrapper, applied at import.

## Doctrine ported from the source project

The source's `hardware/skills/` and `hardware/docs/` hold board doctrine — the rules that
generalise past the board they were measured on, separated from the measurements themselves.
Eleven files were taken, genericised (board, product, part, net and checkout names removed, along
with one design's counts and dimensions) and written under `skills/`. Every rule, caveat and
stated **limit** was kept: the limits are the part worth having.

These were re-read against a *later* revision than the commit pinned at the top of this file, so
they carry their own pin:

    commit  277c70889a1aa21bc14058b2c23b18dbbd06d975
    date    2026-10-15T12:44:39+02:00

Hashes are the sha256 of each source file at that commit, first 16 hex characters.

| Source | Here | Source sha256 | Source lines |
|---|---|---|---|
| `hardware/skills/kicad-pcb/SKILL.md` | `skills/kicad-pcb/SKILL.md` | `181512a1de822c2e` | 268 |
| `hardware/skills/kicad-pcb/references/via-geometry-and-masks.md` | `skills/kicad-pcb/references/via-geometry-and-masks.md` | `ef6eea7172a3edae` | 85 |
| `hardware/docs/ground-return-strategy.md` | `skills/kicad-pcb/references/ground-return.md` | `46ffede2d2eb88fa` | 117 |
| `hardware/docs/local-support-and-0402.md` | `skills/kicad-pcb/references/package-and-support-placement.md` | `6e72ffb5132e8a7c` | 104 |
| `hardware/docs/via-clearance-review-2026-10-01.md` | `skills/kicad-pcb/references/clearance-rule-classes.md` | `1e423ee0514e996a` | 79 |
| `hardware/skills/kicad-pcb/references/repeated-circuit-placement.md` | `skills/kicad-pcb/references/repeated-circuit-placement.md` | `dbac1ac7b6a56c08` | 308 |
| `hardware/skills/kicad-pcb/references/schematic-presentation.md` | `skills/kicad-pcb/references/schematic-presentation.md` | `158ff3b1b6ebc16a` | 109 |
| `hardware/skills/kicad-pcb/references/constrained-routing-checkpoints.md` | `skills/kicad-pcb/references/constrained-routing-checkpoints.md` | `566bf6cd29036df9` | 86 |
| `hardware/skills/kicad-pcb/references/return-and-routing-review.md` | `skills/kicad-pcb/references/route-quality-review.md` | `fd3634a5f8030a5a` | 69 |
| `hardware/skills/bga-fanout/SKILL.md` | `skills/bga-fanout/SKILL.md` | `9094374d1b09cf2e` | 113 |
| `hardware/skills/bga-fanout/references/verified-escape-strategy.md` | `skills/bga-fanout/references/verified-escape-strategy.md` | `a8611ee7508dac54` | 143 |

Two of these need saying out loud, because they are the rows a later reader would otherwise
mis-trust:

- **`skills/kicad-pcb/SKILL.md` here is not a copy.** The source file is 268 lines of mostly
  KiCad API mechanics, which change with the engine version and were deliberately not carried
  over. What was taken is its index role plus the handful of rules with no other home — the
  counts-are-not-evidence rule, the layer/copper-weight honesty rule, and the
  model-is-not-a-land-pattern rule. Per-version mechanics are this repository's own to maintain,
  in `skills/kicad-pcb/references/latest-and-tested.md`.
- **The dropped worked example in `verified-escape-strategy.md`.** The source ends with one
  board's solved escape: ball count, package, stackup, drill and clearance values, a frozen board
  hash. All of it went. What replaced it is the *shape* of the acceptance evidence — the per-ball
  audit, the per-class summary, the exact-centre endpoint check, the hash-bound negative
  regressions — so the method keeps its acceptance criteria without one board's numbers standing
  in for them.

A third judgement is worth recording: **two vendor citations lost their locator.**
`ground-return.md` keeps the rules drawn from NXP's hardware development guide (section 7.2) and
from TI's layout guidance for a synchronous buck converter (section 10.1), but not the documents
themselves — the source's URLs name the processor family and the converter part, which is exactly
what `skills/` may not carry. The citation now says *which guide, for which kind of part*, and the
identity stays here.

### Two lessons added after that port

The port above is pinned to `277c7088`. The source has since added exactly two doctrinal sections.
Both are in files that port deliberately did **not** take — those two references are Fusion- and
export-specific end to end — but each section generalises on its own, so each was taken alone:

    commit  e78d7a3726cdfb3879717c27e96a939b1ca1fc46
    date    2026-10-15T14:55:12+02:00

| Source section | Here | Source sha256 |
|---|---|---|
| `hardware/skills/kicad-pcb/references/fusion-drc-parity.md`, "explicit via diameter is not always the inner land" | `skills/kicad-pcb/references/via-geometry-and-masks.md`, "An explicit diameter does not fix the inner land" | `b010721a4198ea06` |
| `hardware/skills/kicad-pcb/references/kicad-project-export.md`, "explicit ERC intent and safe wire-tail cleanup" | `skills/kicad-pcb/references/schematic-electrical-intent.md` — a file that did not exist here before | `82305886140482e5` |

Only the lesson came across, not the file around it. The first generalises from a converter that
maximized every inner land against an explicit outer diameter; the second from deleting a wire that
looked like a stub and split two real nets. Both cost a board to learn, which is why they are
recorded against the revision that states them rather than folded into the port's own pin.

Every file dropped the same class: names, one-off counts, dated script names, and links into the
other checkout. Nothing in `skills/` names a board, a product or another checkout, and
`tests/test_doctrine_generic.py` fails the build if something does.

### Release doctrine, added 2026-10-17

The source grew a hardware *release* process — a procedure for quotation, fabrication and
assembly, distinct from laying a board out. Nothing here covered it, and unlike the two lessons
above it is a whole procedure rather than a section, so it was taken as a fourth native skill.

    commit  3e357810fb57471065ec2b7731ee16dd5b0cd868
    date    2026-10-17T20:17:01+02:00

| Source | Here | Source sha256 | Source lines |
|---|---|---|---|
| `hardware/docs/hardware-release-process.md` | `skills/hardware-release/SKILL.md`, `references/release-artifacts.md` | `e9bbcde89d528bf1` | 429 |
| `hardware/docs/hardware-release-gates.md` | `skills/hardware-release/references/release-gates.md` | `94c4b81078d46cf1` | 118 |
| `hardware/docs/hardware-release-build.md` | all three references | `0ea185567c27239a` | 565 |
| `hardware/docs/hardware-release-intake.md` | `references/release-traps.md` | `d65436a96e8fcbd8` | 173 |
| `hardware/docs/component-selection-release-review.md` | `references/release-gates.md` (G1) | `a1e051bd85d0534f` | 110 |
| `hardware/build-release.ps1` | `references/release-gates.md`, the ledger note | `9e2a621ca640b676` | 30 |
| `hardware/releases/README.md` | `references/release-artifacts.md` | `f2f875df03ad2ac1` | 72 |

**This is a condensation, not a copy** — around 1,500 source lines became four files, and the
rows above are many-to-many because the source splits by workflow stage while this splits by what
a reader is asking. What went is the whole value layer: every product, board, net and rail name,
every part number and library name, the named fabricator and its spreadsheet formats, the named
toolchain and version, every absolute path, every count and dated incident, and every threshold
that is one project's policy rather than a rule — layer counts, thread sizes, hole diameters,
clearance radii, fiducial and mask dimensions, outline size. Where the source said a number this
says *"a specified minimum"*, on the same reasoning as `clearance-rule-classes.md`: the number is
evidence, the rule is the doctrine.

**What was kept is the mechanism and every stated limit** — the seven-gate split, the frozen
prepared version with a separate mutable pointer, the single allocated identity, the human
protocol bound to a context hash, the reopen matrix, the negative-control requirement for a
detector, and the standing caveats that a ledger validates records without running tools and that
a report stopping at its limit is not a count.

**Checked by an independent reader against the sources rather than trusted**, for the same reason
as the port above: the guard catches a name, and this failure is a rule or a limit going missing.
It read the sources first and built its own inventory of ~130 rules before opening these files,
then swept for the vocabulary each rule needs in order to appear at all. It found twelve families
of loss, one invention and six distortions. All were corrected:

- **Lost, and the most costly to lose:** the entire orientation-mark rule set — which polarized and
  indexed parts need a printed mark, that polarity comes from the actual symbol-to-pad mapping
  rather than an assumed pin numbering, that the mark must survive assembly and mask clipping, and
  that a clean copper rules run does not establish orientation coverage. The source project
  superseded a release over exactly this.
- **Also lost:** the fiducial and mounting-hardware rules (per-face non-collinear targets, mask
  aperture, paste absence, optical clearance, panel acceptance; one real non-plated hole per
  centre; rejection of overlaid holes and documentation-layer cutouts; all-layer keep-out scope and
  live-rule enabling); the exclusion of bare features and unfitted parts from purchased quantities
  and placement uploads, with the raw export retained beside any filtered copy; the quotation-to-
  bytes rules; the declaration of what a *preparation* may change as against what freezing forbids
  changing afterwards; build and regeneration hygiene; and the whole class of *"what this check
  does not prove"* — subset scope, no stock reservation, print-and-scan validation, a source-index
  digest not being a build digest, and a software binding not being a qualification.
- **Invented, and removed:** a numeric-equivalence rule describing an epsilon and a nearest-grid
  transform. The sources permit only *explained* hash equivalence; the rule as first written was
  both unsourced and more permissive than anything the source grants.
- **Distortions, corrected:** the fixed-width recovery preconditions had been narrowed from four to
  one, so a recovery the source forbids read as permitted; *requires* had softened to *should*; the
  component review had become a parallel gate rather than a precondition for the human review and
  the export; *availability* had dropped *price*; and the mounting keep-out had lost its all-layer
  scope.

The reader also confirmed what the guard cannot: it swept for project, board, part, net, vendor,
path and threshold tokens and found none, and noted that `test_doctrine_generic.py` would not have
caught a threshold or a vendor name — so the genericisation here is a choice, not an enforcement.
The file went from 430 to 600 lines as the losses were restored.

The release gates are **not** wired into `checks/registry.yaml`. That registry binds each entry to
a runnable detector in `src/kicad_fusion/fab/gate.py`, and its test refuses a detector that does not
exist; these gates are human-verified, so a row there would mean inventing detectors to satisfy a
schema. `SKILL.md` states the relationship instead: the fabrication gate answers *is this board fit
to fabricate*, the release process answers *may these bytes be ordered, and can you show why*.

## To be extracted (planned, not yet copied)

Listed so the intent is on record and a reader can check progress. All paths are
relative to the source project root.  One row below is already taken — it stays
listed, marked, so the list keeps saying where every file came from.

| Source | Source sha256 | Target | Phase |
|---|---|---|---|
| `hardware/tools/native_geometry.py` | `9d21cc722223b60c` | `verify/geometry.py` (the IR-agnostic primitives) | 3 |
| `hardware/tools/filled_connectivity.py` | `b51931c12c2c311d` | `verify/connectivity.py` | 1 |
| `hardware/tools/connectivity_regressions.py` | `72e65fed66f208a6` | `verify/regressions.py` | 1 |
| `hardware/tools/run_kicad_headless.py` | `94b69fd7f8faf900` | `kicad_run.py` (config paths must stop being repo-root-relative) | 1 |
| `hardware/tools/check_native_drc.py` | `8960aa586e523419` | `verify/drc.py` | 1 |
| `hardware/tools/native_schematic.py` | `a547d7387d3f2f5f` | *taken* — `src/kicad_fusion/synth/wire.py` | 3 |
| `hardware/tools/pcb_cpsat_backend.py` | `8ddbb0200424d6db` | `synth/placer_cpsat.py` (optional backend) | 6 |
| `hardware/skills/kicad-pcb/SKILL.md` | `69727c3e2b48ec90` | *taken* — see "Doctrine ported from the source project" | 0 |

### Candidates from a second source project

Not from the source project above.  These come from the sibling `wagniusMotion`
checkout (branch `planning/io-cost-reduction`), which applied a BGA escape to a
real six-layer board; that repository froze its own copies by hash under
`hardware/internal/di16do8-c9-bga-fanout-2026-10-11/routing_adapter/`.  The values
below were re-checked against the live files rather than copied from that record.
`docs/findings.md` says what the technique does and what was independently
verified about it.

| Source | Source sha256 | Target | Phase |
|---|---|---|---|
| `hardware/tools/route_supply_fanouts.py` | `b190c1cc99d602ed` | `synth/route_pcb.py` (the exact-geometry `Router`) | 6 |
| `hardware/tools/grid_multilayer_routes.py` | `96fb15a333781f14` | `synth/route_pcb.py` (the multilayer A\* over it) | 6 |

They are a pair: the search proposes, the Router's exact checks dispose.  Two
costs are worth stating before anyone takes them.  Both need **Shapely and
numpy**, which this package has so far avoided entirely, and that is the reason
the target is Phase 6 rather than the current milestone.  And both carry a
project-specific routing profile (layer order, reserved return layers, power
corridors) that must be parameterised rather than copied.

### Skill prose and helper scripts, surveyed against the fanout

Surveyed while the concrete board still lived in this repository, and mostly **not** taken.  Each
is listed with what it holds and why it was left, so a later reader does not have to survey it
again; two rows are marked *taken* now that the doctrine port above reached them.
Hashes are sha256 as of the `wagniusMotion` revision `76bb1238` (`2026-10-12`);
the `MotionController_teensy_4.1` files were re-read at the commit pinned at the
top of this file.

| Source | sha256 | Holds | Left because |
|---|---|---|---|
| `wagniusMotion/hardware/skills/kicad-pcb/references/schematic-presentation.md` | `c81e98e132cad821` | User's review preferences for text rotation, anchors, flags and parallel-part banks | **Taken** in the doctrine port above, as `skills/kicad-pcb/references/schematic-presentation.md`.  It was left the first time because every rule is about *moving an annotation to a clear space* and the board then in this repository had no clear space to move to — a property of that board, not of the rules, and the board has since gone |
| `MotionController_teensy_4.1/.../references/mcu-exterior-fanout.md` | `b463c245d330518b` | PCB ball escape: via access, retained returns, cut tails, feeds | Board copper, not schematic drawing.  One line transferred: "route difficult ports before easier interconnects" -- measured and found *not* needed here, `docs/findings.md` |
| `wagniusMotion/hardware/skills/bga-fanout/SKILL.md` (+ `references/verified-escape-strategy.md`) | `22a1cf9d86f8ac66` | The solved ball-grid escape, as a runnable skill | **Taken** in the doctrine port above, from the `MotionController_teensy_4.1` copy of the same path.  The two `synth/route_pcb.py` candidates it depends on are still Phase 6 |
| `wagniusMotion/.../references/routing-practice.md` | `a17d91478a790f4c` | 576 lines of routing doctrine | Mostly copper.  Re-read when `synth/route_pcb.py` is built, not before |
| `MotionController_teensy_4.1/hardware/tools/place_mcu_spare_testpads_20261011.py` | `b98258db981c7edd` | Candidates on a Chebyshev ring around a via, nearest first, each accepted only by an exact clearance check | The pattern -- search proposes, exact checks dispose -- is already in `docs/findings.md`.  Its geometry is board vias, and the schematic form of it was measured unnecessary: the ring's order-independence result |
| `MotionController_teensy_4.1/hardware/tools/sch_grid_quantize.py` | `e851ea6d50d52f4e` | 1051 lines of grid quantisation | Larger than `synth/quantize.py` and does the same job for one project.  Re-read if quantisation ever needs to handle more than a right angle |
| `MotionController_teensy_4.1/hardware/tools/repeated_placement.py` | `225e1a7bc6eb3fa4` | Repeating a placement across instances | 72 lines; our placement is a function of the partition and is already deterministic.  Nothing to add |

### Board data extracted from that checkout

Not code, and not vendored: a part, copied out of the sibling's symbol library so that a concrete
board could name it.  It is board data, it lived with the board, and it is recorded here because
a borrowed artifact with a hash is checkable and one without is not.

| Source | Here | Source sha256 |
|---|---|---|
| `hardware/internal/native-rt1062/linked-kicad-2026-10-08/load-repair/before/wagniusMotion.kicad_sym` | `boards/rt1062/rt1062.kicad_sym` (both since removed) | `9804f42e3f6c6228` |

The source blob hashes the same at the commit pinned at the top of this file and at the sibling's
current `HEAD`, so the row is stable across both.  It was copied **verbatim**: the symbol as it
stood, eleven units and all, with its pins hidden where the original hides them.  What this
repository changed about it, it changed at emission, in the sheet's embedded copy -- see
`libs/redraw.py` and `docs/findings.md`.  The library's own pin typing is a separate question,
left open there on purpose.

The extract hashed to `cc21530b8df8daa8`, differing from the source only because it carried one
symbol where the source library carries a board's worth.

**Both copies have since gone**, with the board they belonged to: this repository keeps an engine
and board-independent doctrine, not one design's artifacts.  Git history holds the copy and its
hash.  What was learned from it survives where it can be checked — that a merge must draw the
pins it un-hides, and that a symbol's pin typing is a judgement about the part rather than an
inference from a board — in `docs/findings.md` and in the tests that still exercise a merge.

## Deliberately not carried over

- **The ~290 campaign scripts.** `route_*_2026*`, `apply_*`, `diagnose_*`,
  `finish_*`, `repack_*`. They encode one board's nets and millimetre
  coordinates. The *patterns* transfer; the code does not.
- **`return_kicad_board_to_eagle.py`.** Not reusable as-is and not to be
  described as working: it is tested only against synthetic fixtures, has never
  been run on the real board, and its output is a legacy EAGLE stem that is not
  bridged to the native `.f3z` the Fusion upload path requires. Revisit in
  Phase 5 behind exit code 6.
- **`build_native_drc_copy.py` and `link_kicad_project.py`.** Version-locked to
  KiCad 9.0.7 and EAGLE-shaped. The two ideas worth keeping — content-fingerprinted
  footprint cataloging, and a post-hoc "geometry did not change" assertion — are
  reimplemented rather than copied.

## Note on the netlist fixtures

Three real netlists were once carried here as `tests/fixtures/root-netlist-{9,10,resaved}.xml`:
real output from the source project at the commit above, under

    hardware/KiCad/wagniusMotion_RT1062_20261010/verification/

504 nets, 2071 nodes, 564 components.  The oracle needs a real, full-scale input to be worth
anything, and those carried evidence no synthetic fixture can: the same design netlisted by
KiCad 9.0.7, KiCad 10.0.6, and a KiCad-10 resave.

**They have been removed from the tree** — netlists are evidence, not source, and this repository
carries no board's bytes.  The three tests that used them are *kept*, and read their corpus from
outside the tree through `KFR_PARITY_CORPUS`; unset, they skip rather than pass.  Point that
variable at any directory holding those three filenames to run them again.  Git history has the
originals.

## Review tooling (second source project)

The `src/kicad_fusion/review/` package ports the release-review mechanics of
`D:\Projects\wagniusMotion` (the review tooling's home checkout; the source
project's own files are untouched). Recorded against:

    commit  ddb58acea21db21e4cb59e1578b9304694b221f6
    date    2026-10-24 (working-tree bytes as listed; re-check before trusting a row)
    base    hardware/tools/ of that checkout

    sha256sum hardware/tools/<file> | cut -c1-16

| Source | Here | Source sha256 | Notes |
|---|---|---|---|
| `review_tasks.py` | `src/kicad_fusion/review/tasks.py` | 65acd44cb1808432 | DB path now a required constructor argument; HTTP entry points moved to `server.py` |
| `review_choice_transfer.py` | `src/kicad_fusion/review/transfer.py` | 5a4ab2fba56d8d25 | `stable_key` identity + report-declared `equivalence_rules` generalize the hardcoded kind rules (fallbacks kept) |
| `release_review_state.py` | `src/kicad_fusion/review/state.py` | c15d81ca0a678ba5 | Gates are policy data, not a hardcoded dict; `wording()` prose rewrites dropped |
| `serve_di16do8_preparation.py` | `src/kicad_fusion/review/server.py` | 10f9e087c08fad6d | Follow-pointer mode takes an explicit pointer + verify callback; service name/prefixes/aliases are parameters |
| `build_di16do8_delivery.py` | `src/kicad_fusion/review/build.py` | 2320638a2469e2d7 | Skeleton only: lock/staging/manifest/verify/publish. Dropped: F3Z/FLBR payload rebuild, QR identity, artwork verification, silkscreen/geometry audits (project-side evidence inputs instead) |
| `combined_review.py` | `src/kicad_fusion/review/page.py` | ae9c09888f23c449 | Re-based on a template this repo owns (whole-line marker per `skills/design-review-page`); the source's surgical JS rewriting is not carried |
| `review_build_checks.py` | `src/kicad_fusion/review/preflight.py` | fec236614c2e0343 | Record schema + `require_completed`; geometry verify stages unported (browser stages recorded `not_executed`, never faked) |
| `di16do8_release_review.html` | `src/kicad_fusion/review/assets/release_review.html` | f152bd107ed3faf7 | Rewritten generic and data-driven; gates/checks/findings all render from the policy payload |
| `review_download_guard.js` | `src/kicad_fusion/review/assets/download_guard.js` | 957e800be22adb9d | Verbatim except the service name (page-injected) and one measured addition 2026-10-31: the recovery click navigates a cache-fresh `?open=<nonce>` URL — a browser-poisoned `/` (a plain server's cached 200) otherwise turns the recovery link into a replay loop; see findings, "A hash-bound review page must be served by the review server" |
| `release_review.py` | `src/kicad_fusion/cli.py` (`review` subcommand) | 914bf0022a7dc003 | refresh/status/verify/serve split across the existing CLI; fixed port/pointer constants became policy values |

Not ported (each is variant-specific machinery or non-stdlib geometry, expressible as
policy-declared evidence): `review_identity.py` (QR stamp/decode), `build_payload`
internals (Fusion pair reassembly, upload contract), `orientation_preview` and the
artwork viewer JS chain, `board_crowding.py`/`board_land_clearance.py`/
`component_model_review.py`/`oriented_body_silkscreen.py` (shapely), the XLSX
preparation artifacts, and intake normalization against a second checkout.

## Findings display assets and board viewer (review/ package, board section)

The interactive findings display (board viewer + findings panel + labels +
display controls) ports the sibling reviews' client machinery verbatim where it
is geometry-agnostic; the two blobs it consumes (`DATA`, `FINDING_REVIEW`) are
produced by this repo from the bound `.kicad_pcb` (`review/boarddata.py`) and
from merged policy-declared findings (`review/page.py::merged_findings`).
Recorded against the same working trees: `D:\Projects\wagniusMotion` at
`ddb58acea21db21e4cb59e1578b9304694b221f6` (review tooling) and the source
project at `7eec3d56` (viewer). First-16 sha256 of each source file:
re-check with `sha256sum <path>`.

| Source | Here | Source sha256 | Notes |
|---|---|---|---|
| `hardware/tools/board_findings.js` (wagniusMotion) | `src/kicad_fusion/review/assets/findings_display.js` | a8652dfb0a78efd6 | Counts/source summary fall back when a report has no counts block; overlay loops tolerate findings without pre-rendered `bodies`; measurement cells show "Location only" instead of NaN; a finding with no `side` (multi-layer routing opens) renders on both faces and labels "Both faces" |
| `hardware/tools/board_findings.css` (wagniusMotion) | `src/kicad_fusion/review/assets/findings_display.css` | ef30a6675a6029d4 | `main` selectors scoped to `.board-grid` to avoid styling the page root |
| `hardware/tools/board_finding_labels.js` (wagniusMotion) | `src/kicad_fusion/review/assets/findings_labels.js` | 3dac3468ac83f61e4 | Verbatim except header note |
| `hardware/tools/board_display_controls.js` (wagniusMotion) | `src/kicad_fusion/review/assets/display_controls.js` | 10d1c77699a9d33fc | The board-workspace selector targets `#board-main` (the page's `<main>` is the document root) |
| `hardware/tools/board_display_controls.css` (wagniusMotion) | `src/kicad_fusion/review/assets/display_controls.css` | 1513eed25da579101 | `main.board-review-layout` selectors extended with `#board-main` equivalents |
| (source project) `hardware/tools/artwork_viewer.js` | `src/kicad_fusion/review/assets/board_viewer.js` | 309e1d7ee94572097 | Contract port: same ~20 DOM ids and the globals the findings modules wrap; layer labels say "Copper lands"; no EAGLE rendering logic |
| (source project) `hardware/tools/artwork_viewer.html` | `src/kicad_fusion/review/assets/release_review.html` (DOM contract) | 7d8a5636bc25bc0b4 | Stage/overview/tooltip/pour-panel components-list structure embedded in the combined page; no template placeholders carried |

Not carried from `board_findings.py`'s page path: `decorate()` string surgery
(our combined template owns its DOM directly), the artwork download cards
(the combined page's existing downloads block is the single download set), and
the EAGLE-side `orientation_preview.render` producer (replaced by
`review/boarddata.py`, a stdlib `.kicad_pcb` geometry producer with true
rotated-pad corners and board-origin y-up coordinates).

## Sibling survey, 2026-10-29 (what moved since the rows above)

Both source checkouts have progressed past the commits recorded above. The
rows above stay pinned as written, but a reader planning an extraction against
a recorded hash needs to know what moved and what is new. Recorded against:

    MotionController_teensy_4.1  ea5545cfdea1f7a91f6c408b4e6703bacfc619bf  2026-10-17T20:30:30+02:00
                                 (~45 commits since the pinned 7eec3d56)
    wagniusMotion                66bcb826bc45828e5bcb43c4c438731d56a4f7d8  2026-10-29T18:49:59+01:00
                                 (47 commits since the pinned ddb58ace)
    re-check: git -C <checkout> log -1 --format='%H %ad'

### The findings generators exist, as modules with a contract

`wagniusMotion/hardware/tools/` now carries the five generators our
`docs/plan.md` Phase 8c names, plus context producers around them:

| Source | Source sha256 | Holds |
|---|---|---|
| `net_name_findings.py` | `733b33517a539d3a` | Autogenerated net-name findings (`N$…`, `Net-(…)`, `NET…`), schematic-only nets marked, one finding per bad name with sheet + pad listing |
| `connection_findings.py` | `2e1aff0aaa6a8045` | Loose track ends: `wire_stub`, `missed_pad`, `pad_anchor` (endpoint vs the **transformed pad centre** within 1e-4 mm), `junction_contact`; every finding refuses auto-delete; integrates native KiCad DRC evidence behind a hard `board_sha256` binding |
| `routing_findings.py` | `665bc4d6d7270497` | Routing detours: per-net graph, path chains, `excess_mm`/`detour_ratio` vs an obstacle-free reference; advisory findings, repair-eligibility computed from a `policy(net)` layer |
| `silkscreen_text_findings.py` | (see tree) | Text-overlap/spacing across the printable Name/Value layers from conservative envelopes, plus `verify_findings()` that re-derives and rejects a stale report |
| `board_crowding.py` + `schematic_placement_context.py` | (see tree) | Scored relocation opportunities, then *circuit evidence*: a moving part that shares declared schematic nets has its move samples withheld (`move_requires_circuit_review`) |
| `routing_component_context.py` | (see tree) | Per-detour exact contact-set assertion: the pads the detour copper touches must equal the net's pad set, else raise — the "connection contacts" evidence |

The contract each follows is small and portable on its face: `analyze()` returns
`{schema_version, findings, counts, scope}`; finding *ids are content hashes*
(sha256[:20] of net/refs/points) so identical copper keeps its identity across
snapshots; and `scope` honestly names what was not verified.

**Nobody has the declarative surface yet.** Policy in the sibling lives
implicitly — a per-generator `policy()`/`CONFIG` and a check-role table in its
`review_build_checks.py` (the ancestor of our `review/preflight.py`). The
policy-declared `generate_findings` roles our plan names remain to be **built**
here, not ported.

The real lifting cost is not the algorithms: every generator reads EAGLE-style
`signals/signal`/`contactref` XML with Fusion layer aliasing (`14/62→302`,
`15/63→303`, `16/64→304` — the aliasing our `emit/native_layers.py` records in
the other direction). The extraction shim belongs against this repo's
`review/boarddata.py` geometry, not against their XML access layer.

### The round trip is qualified over there — by protocol, not by API

Both checkouts have since run real, completed Fusion round trips with the human
as the transport (no Fusion API anywhere): prepared F3Z/FLBR uploaded, review
and refill done in Fusion by the user, returns received through a Downloads
intake that pins originals with receipts (`import_release_downloads.py`), then
`review_release_return.py` proves the returned bodies equal the prepared upload
while normalizing **only** documented cloud-library bindings, and classifies
what did change. One return was caught carrying 18 artwork regressions —
differences a byte hash alone would have called "changed files".

Reusable prior art for the still-unverified `.f3z` bridge (exit 6): canonical
readback equality (the SCH/BRD extracted from the returned F3Z must be
canonically equal to the standalone returned files); texture-QR staleness
detection for 3D identity (mismatch ⇒ 'stale', none ⇒ 'unverified', match
confirms identity but never "clean 2D board ⇒ 3D sync"); and
display-suppression survival through the round trip, proven by a canonical-diff
assertion that *nothing but display data* changed. The standing law:
`live_swap_verified` flags stay false until a human confirms.

### A release-qualification ledger exists beyond a hash-bound snapshot

`MotionController_teensy_4.1/hardware/tools/release_engineering_review.py`: 19
required check IDs across named gates (G0 source/identity … G6
fabricate-then-qualify), each check `{status, notes, evidence:[{path,sha256}]}`
with statuses `passed | pending | blocked | quotation_only` — `quotation_only`
being the "can be quoted, cannot be called order-ready" distinction the fab
gate currently lacks — any pending/blocked refusing a full build, and the
builder re-checking every evidence hash at publish. Port the **structure**, not
the 19 IDs (they assume a six-layer Fusion CAM stack).

### Sourcing chain

`jlcpcb_catalog.py` (unauthenticated public catalog endpoint only, allowlisted
fields, query-hash cache, stops on rate-limit rather than bypassing);
`map_jlcpcb_bom.py` (exact manufacturer matches populate the upload; generic
parameter matches stay separate review proposals — never conflated into
"order-ready"; hundreds of refs honestly counted as unresolved, not
collapsed); `release_supplier_bom.py`/`convert_fusion_cpl.py` (strict
reference-set equality between BOM and CPL against the same CAD/CAM).

### One pinned row is now stale downstream

`route_supply_fanouts.py` still matches its pinned hash `b190c1cc99d602ed`
(re-verified 2026-10-29). `grid_multilayer_routes.py` changed in the source
project on 2026-10-14 (commit `93df82ae`): an `exact_diagonals` mode plus
diagnostics counters (`diagonal_geometry_checks`, `legal_narrow_diagonals`,
`blocked_shapes`); its current first-16 sha256 is `a55757c8fa358e45`. The row
above still describes the `wagniusMotion` frozen copy — unchanged and valid.
When `synth/route_pcb.py` is built, decide which copy is the better base and
record either a new row or why the pinned one stands.

### Hazards; do not lift blindly

Hard-coded specifics throughout the new sibling material: QR geometry plus QR
tooling reached from a *third* checkout; an anchor-offset constant in
`native_connection_evidence.py`; a board's net-name regex inside
`routing_findings.policy()`; package fallback lists in
`board_findings.records()`; and the sibling's own documented admission that
its shared geometry dependencies are **not self-contained** across checkouts —
piecemeal file-lifting would inherit the same disease this repository's
no-literals rules exist to cure. The shim-and-contract route above is the plan
for that reason.

## Sibling review-page platform adoption, 2026-11-01 (combined release page)

The sibling (`wagniusMotion`, branch `planning/io-cost-reduction` working tree
of 2026-11-01) published a combined board + release review page — their
`board-review.html` (the board artwork page) merged with a release-checklist
section by `hardware/tools/combined_review.py::merge`, plus a sticky review
header. The user directed a full adoption: same layout, same modules, same
functionality. Recorded against `D:\Projects\wagniusMotion` working tree on
2026-11-01 (their template `hardware/tools/di16do8_release_review.html`
hashes f152bd107ed3faf7 — the same source the release_review.html row above
already pins).

| source (wagniusMotion) | here | source sha256-16 | delta |
| --- | --- | --- | --- |
| `hardware/tools/board_display_controls.js` (9677c06e983b1f61, re-adopted current) | `review/assets/display_controls.js` (a7c6fc34b0cf5839) | 9677c06e983b1f61 | Header note only; supersedes the 2026-10-31 re-derivative that had lost the `searchList(layers,...)` call |
| `hardware/tools/board_display_controls.css` (1513eed25da579101, re-adopted current) | `review/assets/display_controls.css` | 1513eed25da579101 | Header note; `main.board-review-layout` selectors as-is — the page supplies the base `main{display:grid}` rule the sibling carried in its board-page CSS |
| `hardware/tools/board_sidebar_resize.js` (0b22293baab572e9) | `review/assets/resizers.js` (7826c18edc0b5050) | 0b22293baab572e9 | Header note; creates its own `#review-resize-left/right` separators — they must not exist in page markup. 2026-11-04: `document.getElementById` instead of the board viewer's `$` helper (absent on a review without a board, where the throw stopped the release renderer that shares its script block) |
| `hardware/tools/routing_component_context.js` (b759cf978aa2eade) | `review/assets/route_lookup.js` (48f69dc798c30158) | b759cf978aa2eade | Header note + `typeof ROUTE_COMPONENT_CONTEXT!=='undefined'` guard (the blob is optional here) |
| `hardware/tools/component_review_groups.js` (7ae5b4a95b81f3c2) | `review/assets/grouping.js` (a47771d1cf4fbd96) | 7ae5b4a95b81f3c2 | Header note only |
| `hardware/tools/board_finding_labels.js` (658d63092b75b1c5) | `review/assets/findings_labels.js` (887cdcb9ce9a0ce8) | 658d63092b75b1c5 | Header note only |
| `hardware/tools/board_findings.js` (498d9402475763ee, current) | `review/assets/findings_display.js` (ea0328efc54f6bcb) | 498d9402475763ee | Null-tolerance guards: `FINDING_REVIEW=null` must not throw (an unguarded `findingRows`/`counts`/summary deref kills every later module on the page — measured on a preparation where no findings report is bound) — superseded by the re-adopt rows below (2026-11-01) |
| `hardware/tools/review_tasks.py` (c115fccc50de2239, re-adopted current 2026-11-01) | `src/kicad_fusion/review/instructions.py` + `tasks.py` upgrade | c115fccc50de2239 | The instructions channel: finding_instructions/instruction_events tables, `instructions_api_version: 1`, `assign_ai_instructions` (4000-char notes, edit_only refuses user-owned findings, atomic 1000-item batches), the reviewer-Ignore-takes-ownership law on `set_dispositions(...,reviewer=True)`; the DB path stays a required constructor argument (our generalization), the `/api/tasks/instructions` route lives in server.py instead of the source's own server |
| `hardware/tools/review_instruction_dialog.js` (their S59 current) | `review/assets/review_instruction_dialog.js` | (their file) | Verbatim; self-contained dialog DOM, no template markup |
| `hardware/tools/board_findings.js` (e8e73b7456d464f9, re-adopted current 2026-11-01) | `review/assets/findings_display.js` (1c9a7373beee2992) | e8e73b7456d464f9 | Re-based onto their newest (the AI-instruction channel: previews, instructionsReady gate, instruction CSV columns, successor carry) plus our standing deltas: the FINDING_REVIEW=null inert panel guard, the generic `location` contract (bounds/markers/both_faces normalization, rings legend, 3D→2D on focus) |
| `hardware/tools/board_findings.css` (c11151e7d5b2911a) | `review/assets/findings_display.css` | c11151e7d5b2911a | The `.review-instruction-dialog` block appended; otherwise as adopted |
| `hardware/tools/review_choice_transfer.py` (52acd95f5050e104, re-adopted current 2026-11-01) | `review/transfer.py` | 52acd95f5050e104 | Their instruction carry (needs_review on changed evidence) and the two default equivalence fields (gap_basis source_documentation_outline / documentation_gap_mm) as the ported DEFAULT_EQUIVALENCE_RULES;our stable_key/equivalence_rules generalization kept |
| `hardware/tools/release_review.html` assignment panel (their S59 live page) | `review/assets/release_review.html` — `#edit-ai-instructions` button | (live page id check: ours carries every id their S59 page uses) | The instructions entry point beside Assign-to-AI (which now opens the shared dialog) |
| (this repo, on the ported base) registry content-parse + chain-head successor publish | `review/server.py`, `review/tasks.py` (`register_successor_from`, `reconstruct`, findings upsert) | — | Measured the same day: the registry pinned the page's exact embedded bytes and never matched (`/api/tasks` 404 forever, "Assignment unavailable"); it parses by script-block content now. A page whose review is regenerated out of band leaves the pointer's parent a recorded successor behind — the raw edge raised Conflict at server start (whole serve down); publishing walks the successor chain to the living head instead (reconstructed from the store's rows), and the carried finding subset keeps `stable_key` with an upsert so a reconstruction still pairs. Laws in `docs/findings.md`; tests `tests/test_review_task_wire.py` (5, incl. the two-generation chain with state carry) |
| (this repo) live task-flow check | `skills/design-review-page/scripts/review_task_flow_check.mjs` | — | Assignment on the served page through the page's own UI: assign-to-me / assign-AI + instructions / ignore-with-message each survive a full reload; edit-AI-instructions opens prefilled; every touched row restored at the end (queue left as found, ledger keeps history) |

| (adaptation, this repo) findings_display.js `location` contract | (same file) | — | A finding may carry `location = {bounds, side, both_faces?, markers?}` (producer-measured, DATA frame: board mm minus `DATA.origin`, file y-down); normalized once into the geometry the artwork machinery already consumes — bounds drive markers/caption/click-centring/zoom, markers become ring+dot overlays, `both_faces` shows the finding on both faces, 3D mode switches to 2D when a located finding is focused. CDP check: `skills/design-review-page/scripts/review_finding_location_check.mjs` (click ⇒ view inside bounds ⇒ rings ⇒ markers ⇒ no page exception) |
| `hardware/tools/board_findings.css` (ef30a6675a6029d4) | `review/assets/findings_display.css` | ef30a6675a6029d4 | as pinned 2026-10-31 |
| `hardware/tools/finding_work.py` (42c8c1085da2e191) | `src/kicad_fusion/review/finding_work.py` + `tests/test_review_finding_work.py` | 42c8c1085da2e191 | **The ledger without the leash (his word 2026-11-01, task-list §1.4).** Ported the persistent per-finding work ledger (intervals, budgets, outcomes, append-only outbox, frozen-measurements contract) with three deliberate deltas: the one-hour cap REMOVED (that reviewer's own instruction, never their law; a budget binds only where the user passes `budget_seconds` explicitly — no cap means an interval runs any length and the seconds are recorded); their hardcoded `routing_detour` scope exclusion became `excluded_kinds` configuration; their MariaDB event sink became the sink-injected `flush` (the outbox stays durable, retries keep their ids). Kept because they are ledger integrity, not policy: one active interval per review, shared intervals charge each member fully while allocated effort divides equally, outcome requires a closed timer + reason/next-step/evidence, prior unmeasured time stays 'unknown', and the report is publishable only when no timer is open. Task store consulted read-only; read-only `/api/finding-work` surface on the server (no gate impact). CLI: `python -m kicad_fusion.review.finding_work`. |
| `wagniusMotion/.../references/verification-evidence-discipline.md` (7182432d56c2e82d) | `skills/kicad-pcb/references/verification-evidence-discipline.md` (b37a23fb73b693f9, ours) | 7182432d56c2e82d | **Reconciled 2026-11-01 (task-list §2.1): already adopted and ours is the superset.** Their newest copy differs only in line-wrapping and de-referenced wording ("Measured here" → "Measured in practice"); it carries no law ours lacks. Ours additionally holds three laws measured here (the two-representations model law, the finding-count-carries-its-engine law, the pinned-engine law). No churn re-adoption: their wording is not newer truth, only rewrapped text. |
| `wagniusMotion/.../references/routing-practice.md` (293315ccf6534e74, re-adopted current 2026-11-01; older recorded copy a17d91478a790f4c/576 lines) | `skills/kicad-pcb/references/routing-practice.md` (575e2605cb5da89e, transcribed) + `docs/findings.md` law rows | 293315ccf6534e74 | **The routing doctrine, read in full (task-list §2.2).** Transcribed board-neutral for the doctrine layer (their script paths and board revision labels generalized; the two lines whose lesson needs the specific board carry the `provenance: predecessor` marker). The six laws the adoption was judged on carry findings.md rows with re-checks: shell-land corridor barring + whole-network revert; nearest-pair agglomeration; reserve-returns-before-reroute; plane-pour layers never in a signal maze set; fresh-refill recounts (and refill churn is not a regression); blocker inventory before "unroutable". The remaining sections (exchange preservation, filled connectivity as finishing check, bounded shove, manual-revision lessons) stand as the reference and get tier-3 rows as their areas are touched. The old row's deferral ("re-read when synth/route_pcb.py is built") is overtaken by the routing campaign: this board now has its own measured routing practice; the reference informs it. |
| `hardware/tools/audit_pad_anchors.py` (7677698851accf6d) | `src/kicad_fusion/verify/pad_anchors.py` + `verify/copper.py` + `tests/test_verify_connectivity.py` | 7677698851accf6d | **The anchor audit, re-based (task-list §2.3).** Their native-XML copper reader became our KiCad s-expr reader (`verify/copper.py`: name-valued nets, footprint+pad rotation composed by the same formula the J3 anchor was measured with, vias projected per layer, zone-ring fills; curved tracks and curved fill edges refused explicitly, not dropped). Same four honest states; 0.1 µm tolerance. First live run on the board: 84 pads (30 centre-endpoint, 54 pour-fed), 46 via projections (43 centre, 3 untouched — the stitchers' own vias among them). |
| `hardware/tools/audit_routing_endpoints.py` (396679477b8030e8) | `src/kicad_fusion/verify/endpoints.py` | 396679477b8030e8 | Terminal-end audit re-based: shared vertices excluded as internal junctions; membership on the buffered outline, offset reported on the centreline (as their code measured); sole free ends counted, never called open. First live run: 3 `track_edge_overlap` review candidates on the routed board. |
| `hardware/tools/connection_findings.py` (3b70c3951c6d54ff) | `src/kicad_fusion/verify/connection_findings.py` | 3b70c3951c6d54ff | The fill-aware connection review re-based: junction_contact / missed_pad / wire_stub / pad_anchor, `auto_delete_allowed=False` on every finding, redundant-via-tail and on-fill suppressions kept; their EAGLE `contactref` rule replaced by the structural pad-centre anchor skip (an end at the pad centre node is anchored; an end inside the outline still reviews). Zone rings are constructed as their measured reader did (retraced vertices, booleans gated at the operation — an OGC refusal at construct would reject this repo's own board). First live run: 19 wire_stub + 4 junction_contact review candidates, exit 5. CLI: `python -m kicad_fusion.verify.<module>` (exit 5 = findings), per task-list §2.3. |
| `hardware/tools/run_kicad_headless.py` (177a7596c45c7f3d; same pattern as `kicad_api_smoke.py`/`cad_process.py` in their tree) | `src/kicad_fusion/env.py::run_hidden` hardening (`crash_dialogs_suppressed`, `kicad_config_home`, `extra_env`) + `tests/test_env_hardening.py` | 177a7596c45c7f3d | **Task-list §2.4: both flags adopted opt-in, measured against real children.** `SetErrorMode(0x8003)` borrowed for the spawn and restored after (their call set it globally; the leak-free variant is ours); KiCad config/documents isolation per campaign-local dir (their `.tools/kicad-learning` pattern, parameterized); their 50 s timeout stayed theirs. Measured surprise recorded in findings.md: the caller's process tree already carries error-mode bits 1|2 — the "default zero" assumption was unmeasured, and the honest assertion is the delta plus the restore law. |
| `hardware/tools/review_download_guard.js` (957e800be22adb9d) | `review/assets/download_guard.js` (0d5e8e0a1c71bac7) | 957e800be22adb9d | Service name in the `/health` check: `review-server` (this platform), replacing the sibling's own server name; the nonce-recovery row above still applies |
| `hardware/tools/review_header.js` (c08ad855b7b7f116) | `review/assets/review_header.js` (c08ad855b7b7f116) | c08ad855b7b7f116 | Verbatim — hashes equal |
| `hardware/tools/review_header.css` (52d13144df8dfa46) | `review/assets/review_header.css` (52d13144df8dfa46) | 52d13144df8dfa46 | Verbatim — hashes equal |
| `hardware/tools/optimize_review_glb.py` (371edca3bd647ae9) | `review/glb_optimize.py` (ef0437dcc19328b7) | 371edca3bd647ae9 | Header note + import-name adaptation; GLB primitive merger with hash-bound evidence chain |
| `hardware/tools/board3d_loader.js` (8d8c8c2ddc1b7b0b) | `review/assets/viewer3d/loader.js` (8778a078b96e74df) | 8d8c8c2ddc1b7b0b | Header note only; shared background GLB download (fetch priority low, parse in place) |
| (inline) `viewer3d/viewer3d.js` (b20993e2b28fc73a) — model fetch switch | `review/assets/viewer3d/loader.js` + existing viewer3d.js | — | The viewer's direct GLTFLoader.load replaced by the shared loader's buffered `parse`, with a direct-load fallback; progress polls the loader's state machine |
| `hardware/tools/di16do8_release_review.html` (f152bd107ed3faf7) — board-page DOM contract | `review/assets/release_review.html` (99d26e5f38544c06, full rewrite) | f152bd107ed3faf7 | Page heading + review-navigation + theme toggle, body `.note`, artwork toolbar, `#layers`/`#pour-panel` fieldsets, `main` = stage section + `.review-sidebar`, tooltip after main; board workspace grid base rule `body>main{display:grid;...}` mirrors the sibling board page's `main` rule; 2D/3D mode bar and the engine rotation card added from their `review3d.py` attach; dark standing default (their page is dark-first; light only by explicit saved choice) |
| `hardware/tools/di16do8_release_review.html` (f152bd107ed3faf7) — checklist markup, prep- ids applied by `combined_review.merge` | `review/assets/release_checklist.html` (38a38700a9cf7f64) | f152bd107ed3faf7 | The release skeleton as their merge emits it (ids prefixed, their work-update strip removed), including the full `#prep-component-review` control set |
| `hardware/tools/di16do8_release_review.html` (f152bd107ed3faf7) — preparation `<script>` | `review/assets/preparation_renderer.js` (b817c454a4726b05) | f152bd107ed3faf7 | Wrapped as a self-contained IIFE reading `#preparation-data` (their `combined_review.py` wraps it the same way); the release-overview sentence naming their board family replaced by `DATA.context.source_scope` — one product's release notes must not print on another platform's page |
| `hardware/tools/combined_review.py` STYLE strings (lines 6+8) + the S57 page's board3d/mode `<style>` blocks | `review/assets/release_section.css` (7e9c8e6f113f1128) | f152bd107ed3faf7 | Verbatim (dark-first with their `html[data-theme=light]` overrides); literal colors intentional — the tokens in `release_review.html` own the page chrome, these own the release section, as on the sibling page |
| (inline scripts of the S55 prep page, module 14) | `review/assets/board_review_links.js` (fc5c5fa7b72095ec) | — | `data-work-finding` deep links, inert without the buttons |

Adoption-order law the build enforces (also in docs/findings.md): `#top/`
`#bottom` move into `#board-face-controls` only in `findings_labels.js`, and
`display_controls.js` then moves the artwork toolbar in — so findings_labels
must load before display_controls, both inside the board-asset script block,
and the page must carry the pour-panel/toolbar/layers fieldsets for that move
to have something to move. A missing `#pour-nets` does not degrade gracefully:
the pour list build throws and every later module in the same script block
never runs (measured — the adopted workspace came up only after the pour
panel markup existed).

### The rotation card's controller and its server surface (2026-11-01, same session)

| source (wagniusMotion) | here | source sha256-16 | delta |
| --- | --- | --- | --- |
| `hardware/tools/board3d_rotations.js` (read from their checkout; hash above) | `review/assets/viewer3d/rotations.js` | verbatim otherwise | Draft-storage key prefix `review-` instead of `wagnius-`; their `/api/model-rotations` is implemented on this platform's review server (`review/server.py`, revision + binding contract per docs/findings.md) |
| `hardware/tools/board3d_controls.js` | `review/assets/viewer3d/controls.js` | verbatim | Builds the 2D/3D mode bar, retry chip, 3D x-ray + opacity, sidebar 3D visibility lists |
| (adaptation) | `review/assets/viewer3d/viewer3d.js` | — | This build's own calibrated viewer now exposes the same `window.board3D` contract those modules consume (`selectedRefs` as a getter — their `.length` array contract, `applyRotations` rows in degrees with pivot choice, `select`, x-ray, per-bucket visibility groups classified honestly from material/extent, `board3d-picked`/selection/ready events); the viewer's own R-key + preview-POST machinery is retired in favour of the adopted controller |
| (adaptation) | `review/assets/viewer3d/loader.js` | one-instance-per-URL | Later `createBoard3DLoader(url)` joins the existing download and registers a state observer, keeping their controls' `board3DModel` and the viewer on ONE background fetch |
| (data) | `review/page.py::_views3d_html` | — | Emits the section with their attach markup ids, the `BOARD3D_DATA` row set from this build's own boarddata + families sidecar; rows claim only measured things (pivots empty lists — this viewer calibrates), statuses honest (`missing model` for unmapped) |

### The board 3D finalize chain and the shape/orientation repairs (2026-11-01, same session)

The trial's finalize chain (features -> optimize -> mirror) runs on the
bench; the doctrine owns the two measured repairs as checkable code.

| source (wagniusMotion) | here | source sha256-16 | delta |
| --- | --- | --- | --- |
| `hardware/tools/board3d_geometry_features.py` | trial `review/glb_features.py` (verbatim, import-name `glb_optimize` instead of `optimize_review_glb` + provenance header) | (recorded in the trial's copy) | Their substrate naming / mask-bore / fiducial partition step; runs on the exported GLB before the merge pass |
| `hardware/tools/optimize_review_glb.py` | trial `review/glb_optimize.py` (verbatim + header) | 371edca3bd647ae9 | The primitive merger (already recorded above for the review assets row); finalize runs it before the mirror |
| (vendored three.js r147 `examples/js/controls/TrackballControls.js`, jsdelivr r147) | `review/assets/viewer3d/TrackballControls.js` | 68efcc085c076211 | Verbatim vendored file; SOURCES.json row records the URL + sha (the adopted viewer rotates through it and expects `THREE.TrackballControls`) |
| (new, this repo) | `review/derived3d.py` — `dedupe_edge_cuts(tree)` | — | Measured engine failure: a cutout drawn twice on Edge.Cuts (board-level `gr_circle` + the same ring inside its hole footprint) makes `pcb export glb` report a malformed outline and silently export the bounding rectangle. The board-level duplicate is removed; the footprint-carried copy is the design intent. Geometry-keyed match (lines/rects by endpoints, circles by centre+radius, arcs by start/mid/end); unknown shapes left untouched |
| (new, this repo) | `review/derived3d.py` — `mirror_gl_z(path)` | — | The exporter emits glb z = +pcb y while the 2D board svg draws svg-y = -board-y; a mirror cannot be undone by any camera rotation, and the viewer's merge pass flattens vertex data (a root-node scale never reaches the render) — so z is negated in every VEC3 position/normal accessor (+ min/max) and node translation, indices untouched |
| (viewer preset delta) | `review/assets/viewer3d/viewer3d.js` `presets` | — | The adopted viewer's camera presets: top family azimuth +pi/2, bottom family -pi/2 (measured by projecting board axes to screen per preset; with the mirror baked these put +x right and y like the 2D page on both faces) |

### The chain itself, automated (2026-11-01, same session, still)

The chain the bench scripts drove step by step now runs as one producer:
`src/kicad_fusion/review/board3d.py` behind `kfr review board3d --root
<project>` — bound board by contract sha, derive (model injection +
outline dedupe), engine GLB export, features/optimize/mirror, families
sidecar, honest rows for every placed occurrence (modelled ones carrying
their measured glb-space pivots; `missing model` for the rest with empty
pivots), record + review-source input re-pin.  Its two GLB tools are the
sibling's, adopted into the package with the same de-identified headers the
JS assets carry (the source path lives only here):

| source (wagniusMotion) | here | source sha256-16 | delta |
| --- | --- | --- | --- |
| `hardware/tools/optimize_review_glb.py` | `src/kicad_fusion/review/glb_optimize.py` | 371edca3bd647ae9 | Verbatim; package-import only |
| `hardware/tools/board3d_geometry_features.py` | `src/kicad_fusion/review/glb_features.py` | (trial copy's source) | Verbatim; the import renamed to the package's `glb_optimize`. Delta 2026-11-25: when no substrate part is thicker than 0.5 mm (a flex print), `thin_core` takes the one thickest opaque non-metallic part over 0.05 mm; boards over 0.5 mm unchanged |
| (new, this repo) | `src/kicad_fusion/review/board3d.py` + CLI `review board3d` | — | The producer ported from the bench scripts; the mounting-hole measurement places pads absolutely (footprint at + pad at, placed by the clockwise-positive law) and oval/offset drills are refused rather than matched to a ring |

### The general router is Freerouting (2026-11-01, cartridge finish)

Measured on the cartridge trial: the maze campaign (place3) accepted 1 of
4 rounds and stopped (three identical rejections); the sibling platforms
route their general boards through Freerouting's headless CLI (their
`native_autoroute.py` imports a constrained Freerouting trial; their
`.tools/freerouting/freerouting-2.5.0.jar` + a JDK-25 JRE drive it), and
their own routing lessons record maze/solver work as the escape/local
repair tool, not the general router.

**Superseded 2026-11-03:** the two sibling-checkout rows below are history,
not a dependency. This checkout now fetches both tools from their official
releases into `.tools/toolchain/` and re-hashes them before every run
(`toolchain.json`, `python -m kicad_fusion.toolchain fetch|verify`). The
sibling jar's sha256 prefix matches the official release asset in full
(`f6f51bb0…5de3c7`); the sibling JRE was never hashed and is not used.

| asset | here | sha256-16 | use |
| --- | --- | --- | --- |
| `wagniusMotion/.tools/freerouting/freerouting-2.5.0.jar` (their recorded copy of Freerouting v2.5.0) | read-only tool binary, path via `KFR_FREEROUTING_JAR` | f6f51bb02245e8e7 | headless routes: `-de <verified dsn> -do <ses> -mp <passes>` |
| `MotionController_teensy_4.1/.tools/.../jdk-25.0.4.1+1-jre` (their JRE) | read-only runtime, path via `KFR_FREEROUTING_JAVA` | — | runs the jar; no install touched |

| (new, this repo) | `src/kicad_fusion/autoroute/freerouting.py` | — | The headless CLI driver: verified DSN in hand required, session out, engine two-truths gate downstream; no rules re-declared here (the DSN's net classes are the router's rules) |
| `MotionController_teensy_4.1/.tools/autoroute/freerouting-config/freerouting.json` (their recorded headless Freerouting config; read-only) | the headless switches `--gui.enabled=false --api_server.enabled=false --mcp_server.enabled=false --profile.allow_telemetry=false`, the `automatic_neckdown`/`neck_width_um` settings and the `--user_data_path` mechanism | — | `autoroute/freerouting.py` `_CONFIG_JSON`/`_user_data_dir()` carry the general shape (a throwaway config dir with a minimal json; profile id must be a valid UUID string); the file itself stays theirs |
| —, this repo | `src/kicad_fusion/autoroute/dsn_keepouts.py` | — | The measured DSN rule-data repair (edge-cutout inflation about the centroid, outline band as per-edge quads, ground-pad rings, session width floor, keepout-grammar laws) developed on the working board's bench driver and generalized from it |
| `hardware/tools/escape_slot_planner.py` | `src/kicad_fusion/autoroute/escape_slots.py` | `0ece7b320c3b3156` | Ported whole: config fails closed (unknown keys), the candidate model (bounds, exclusions, keepouts, mechanical holes, solderable-land and drill clearances, via clear on every active layer), by-end dedupe to shortest, rejected-by-reason counters, the bounded joint-assignment DFS (max_visits deterministic, deadline_s backstop, best-found-not-proven when budget stops), plan-only default, seeded board COPY behind the retained-geometry referee. Re-based onto the KiCad grammar: copper from `verify/copper.py` (name-valued nets, composed pad rotation — the EAGLE `smd`/`part` row fields map to `PAD` reference/name), keepouts from the board's own keepout zones' not_allowed flags (the EAGLE `<restrictions>` did not come over — a different vocabulary), `clearance_mm`/`trace_mm` REQUIRED in config (the source's EAGLE designrules fallback is a param-table guess this port refuses to make), via `extent` becomes the two span layer names, `--apply` never writes the board it read from. A required pin with an EMPTY candidate list is refused (the source only refused a missing group: an unsatisfiable required pin must not pass silently). Same-net drills are exempt from the drill rule only in the seed referee's re-check, never in planning. |
| `hardware/tools/export_native_fills.py` | `src/kicad_fusion/verify/fills.py` + `verify/fills_worker.py` | `46998f454f12df0f` | The fills-as-artifact exporter: SAVED zone fills -> one JSON of islands (net, layer, outline, holes), read-only, spawn pattern of `autoroute/boards.py`. Deltas, deliberate: board millimetres are the truth (the source re-translated each point into its EAGLE frame with an element-derived offset); every covered copper layer in `GetLayerSet()` exports, not just `GetLayer()` (their zones were single-layer); the binding is the board's own sha256, reported twice (host before spawn, worker after load) with a refused export on disagreeing pair — there is no sidecar vocabulary here. Rule areas skipped, named in the report. The worker never computes a fill (the source's own workflow: build/refill the exact candidate first). |
| `hardware/tools/filled_connectivity.py` | `src/kicad_fusion/verify/net_groups.py` | `60a9291325a45c3f` | The filled terminal groups: copper + saved fill islands partitioned per net by 2 µm touch within a layer, cross-layer members unified (THT pads by reference+name; a via's per-layer projected rows join by position — the KiCad reader's projection law replaces the EAGLE (part,node) id key), ranked pad-count first; `unstitched` reports padless groups as the sibling's plane-island repair candidates (position + area, never a placed via). Deltas: fills come either from the board's own saved polygons or the fills artifact — never both at once (a ValueError; two pour truths is the failure class this family exists to catch, measured live). |
| `hardware/tools/reconcile_production_bom.py`, `build_hardware_release.py`, `map_jlcpcb_bom.py`, `export_shopping_workbook.py` (their real commercial chain; read-only) | `src/kicad_fusion/procurement/` (bom.py, cpl.py, package.py) + `tests/test_procurement_package.py` | `bcfafc7075c8188a`, `6150d34e4a0b3a19`, `9a2b5639b9cddb7a`, `faf22c34973abb1c` | KiCad-native order package (task C.2). Laws carried: unknown ≠ free (blank price = unpriced; a price requires a selection), template columns exact (the full-width JLCPCB header included, UTF-8-BOM), purchase plan carries explicit integers only (reverse checker re-reads the CSV; formulas rejected), order = ceil((required+spare)/pack)×pack with spares summed, references_match_CPL_and_purchase_plan computed and asserted, order_ready from the four gates with every False gate named in the README, quote register (sha-bound), deterministic ZIP + manifest + SHA256SUMS. Deltas: the BOM reads the KiCad board in hand (verify.copper's world; Manufacturer/MPN stay empty unless the CAD carries them — sourcing review is never inferred); board millimetres are the CPL datum (their MNT integer-mil conversion has no analog); own-double values ("X…X" from the import) are de-duplicated for the Comment and RECORDED per group (value_doubling_records), never renamed silently; no stock/price claims ship at all. |
| the 2k-cartridge trial's `review/body_outlines.py` one-shot (the trial trail, not a repo) | `src/kicad_fusion/emit/fab_outlines.py` + `tests/test_emit_fab_outlines.py` | — | The Fab-body outline writer: convert-era boards whose footprints carry zero Fab body graphics get their outlines from the per-family STEP models the 3D chain already trusts. Laws carried: the plan-SHADOW (meshed triangles projected + unioned — Fusion's faceted B-reps refuse both plane-sectioning and polygonization, measured on the M8); the def-frame laws (local y = file's y on bottom, negation on top, x identity); the referee BEFORE anything is written (pins/lands must land on the anchor's copper pads <= 0.05 mm, >= half the pads covered — x-symmetric pad rows prove nothing; thin films off-pad tolerated with a count: they are swept-in fiducial plates, not a frame error); one outline per instance on its own side (F.Fab/B.Fab) through the `fp_poly` text writer with byte-preserving span injection; one-shot by law — an `fab_graphics` check (drawn fp_poly/line/circle/rect on Fab; the fp_text reference is NOT body graphics, every footprint has one) refuses the whole run BEFORE any model work; plan-only default, `--apply` opt-in, exit 0/5/2. Reconciled live: the repo module's referee reproduces the trial's archived verdicts exactly (SACC 4/6, TE 10/12, B10B 12/12 + 2 films, B4B 6/6) and its applied rings match the live board's vertex-for-vertex (0 diffs of 10). Deltas: OCP bindings come from `KFR_OCP_BINDINGS` (never a hard-coded sibling path — test_no_literals caught the first draft), family STEP paths resolve from the family record itself (project-relative, tried beside the board and the record), and a refused run reports per-family reasons instead of dying on the first one; the module is wired into the CLI as the `kfr fab-outlines` row (plan-only by default, exit codes 0/5/2) — the trial's one-shot had none. |
| sibling review tools re-scanned 2026-11-02 (wagniusMotion, 63 commits since 2026-10-23): `model_parity_review.py`, `usb_slots_release_check.py` (+`audit_usb_native_slots.py`, `fusion_plated_slots.py`), `ground_pad_connection.py`, `kicad_fusion_layer_names.py` | doctrine rows, not code ports: `skills/kicad-pcb/references/model-parity-and-qualification.md` (new), `verification-evidence-discipline.md` (production-artifact law), `ground-return.md` (bounded solid connections), `layer-names-and-identity.md` (names ride stable IDs) | `wagniusMotion` read-only copies, hashes on 2026-11-02 | Adopted as law rows because each is a *vocabulary* its tool implements — the tools themselves are sibling-format (EAGLE XML / their release page) or named by a need this trial has not met (the trial board carries zero slots; no Fusion return exists). Freshness sweep: every previously adopted source re-hashed and UNCHANGED (`escape_slot_planner` 0ece7b320c3b3156, `export_native_fills` 46998f454f12df0f, `filled_connectivity` 60a9291325a45c3f, `reconcile_production_bom` bcfafc7075c8188a, `build_hardware_release` 6150d34e4a0b3a19, `map_jlcpcb_bom` 9a2b5639b9cddb7a, `export_shopping_workbook` faf22c34973abb1c).
| sibling review tools re-scanned 2026-11-02: `kicad_review.py` + `kicad_review.js` + `build_kicad_review_project.py` (their KiCad review mode, wagniusMotion e3d92b54/96014061) | `src/kicad_fusion/review/kicad_review.py` (archive contract, verify_doc, open_project) + `review/kicad_package.py` (builder + identity audit) + `review/assets/kicad_review.js` + server rows `/api/kicad`, `/api/kicad/open` + the page panel | read-only copies, hashes on 2026-11-02 | Row 1.6, his launch law end to end: explicit click only; archive self-verification (safe members, one manifest in a prefix dir, member hashes, entrypoints); the package binds the review's source design (board equality required; the schematic either equals the declared input or records `derived_from_schematic_sha256` — an underived mismatch is refused); the live-update identity audit rides the package and a False keeps the page from promising F8 (their measured F8-duplication); the workspace copy is keyed by archive sha under `.tools/kicad-workspaces/` with a marker, never reset on reopen, moved/tampered = refusal; KFR_KICAD_ROOT supplies the exe; config/document homes isolated under the root. Generational proof chains not ported (refused, not guessed). TRIAL LIVE: package built from the review board + the native schema twin, audit measured 17 footprints / 0 path tokens / live_update_paths False (the conversion-defect class, shipped honestly in the panel), ZIP served as a download, `/api/kicad` answering from the served page. Deltas: exe resolved via KFR_KICAD_ROOT (not their hard-coded candidates); fusion_-prefixed names generalized to source/derived_from; the panel takes OUR page tokens.
| the sibling's newest `review_choice_transfer.py` (wagniusMotion, adopted 2026-11-02; our port grew from `0d854ff28a971720`-era to the current branch) | `src/kicad_fusion/review/transfer.py` (row 1.10) + 25 tests in `tests/test_review_transfer.py` | — | Route-stability laws ported: geometric normalization of detour evidence (collinear merge, direction-invariant encoding, artifact attributes dropped, 9-decimal noise floor, arcs never equivalence-inferred), the unique-endpoint-pair fallback for multi-branch nets (no broadcast), incomplete evidence strict except the noise floor. Deltas kept: our `stable_key` identity preference and report-declared `equivalence_rules` remain the generalized supersets; the source's hardcoded gap_basis/document_gap fields ride as DEFAULT_EQUIVALENCE_RULES. |
| the sibling's component_review.html/.js + component_review_groups.js + component_review.py (wagniusMotion, 2026-11-02) | src/kicad_fusion/review/assets/component_review.js (adapted) + component_review_groups.js (verbatim port) + the component_review_const queue synthesis in review/page.py + the section in the template | read-only copies, hashes on 2026-11-02 | Row 1.9. The groups module verbatim (presentation grouping only, task identities per reference). The surface adapted to THIS platform's board rows (reference/value/package/mpn/side/population); the sibling's specification-review columns (sizing screens, orientation, model qualification) exist only where a pipeline measures them — our section renders the honest-empty note instead. The queue-synthesis law adopted: one finding per populated component with the board row attached; assignments/AI/Ignore bind to the registered self-hash identity through the SAME task API. Deltas: the ignore dialog writes through the disposition endpoint's disposition-revision law (measured 409 before it was read); no KiCad mode button (the mode toolbar is row 1.7's producer scope). Suite 904 OK. |
| the sibling's rendered-model coverage requirement (their 2e079997 "require rendered model coverage" + rendered_model_review, wagniusMotion) | the coverage block surfed in `review/assets/viewer3d/controls.js` (placement rows modelled/missing → the public numbers + the flat-render note) + the coverage dict riding `prepare.py`'s views3d payload | read-only copies, hashes on 2026-11-02 | Row 1.7's coverage law: the honest N/M headline + the missing named per row (family + quality). Deltas: computed client-side from the bound rows (no new fetch); the numbers state "never with lookalikes"; the record's own coverage dict carried verbatim. The rest of their viewer upgrades measured as already-adopted (function-set equality, x-ray/mode-bar/preload/retargeting present) — the remaining producer items (solid Edge.Cuts geometry, selectable fiducials) re-queued as producer scope.


## Generalized saved-project exchange and STEP verification (2026-11-02)

Source: `wagniusMotion`, HEAD `a7b44e40bdcab2b8dc74ba681efce29456ecb6e9`.
Read-only working-tree snapshot: the merge/store and projection-overlay sources
include uncommitted work, so the file hashes below, not HEAD alone, identify the
port. No sibling CAD, Git state or review service is modified by the adoption.

| Source under `hardware/tools/` | Destination under `src/kicad_fusion/` unless noted | Source sha256 |
|---|---|---|
| `kicad_readback.py` | `roundtrip/readback.py; roundtrip/tokens.py` | `1e27ec5c8140a6ef41a594c938e478beba3c0fa97e443c3c1235c1d8a690c4e6` |
| `kicad_projection_changes.py` | `roundtrip/overlays.py` | `72042944fbca946bf88a27c4ee418573e4e700259b497b1a82704295e6822c88` |
| `kicad_fusion_merge.py` | `roundtrip/merge.py; roundtrip/policy.py` | `5f78ecd238cfcb4e1af8b310bf100628f4c11d9f9dc820c4dee2d06e72db1992` |
| `kicad_readback_store.py` | `roundtrip/intake.py (contract reimplementation)` | `390bbbe3f0b68818ef6df2a7d5a6defd1012261ccadf2f8df16f6397cc1f698a` |
| `board_step_export.py` | `fab/step.py (contract reimplementation)` | `9d2d20ea72ed34ce81d6777834ad47a649e26785486068e2cdfc47d64ea8e05e` |
| `verify_board_step.py` | `fab/step_worker.py` | `7bf344dd15c125b05ef9f8d9e84f844073fd59db08181e65a6e53a6462410ca6` |
| `build_kicad_review_project.py` | `review/project_links.py (path repair law)` | `c2276b82f4b055fc4474ce7f32fe964c084ab7f12f6653b556491348fd0fa9bd` |
| `test_kicad_readback.py` | `tests/test_roundtrip_readback.py (adapted)` | `01630a81589c0020c4828ce56d63fb68e362f55d2251ed9284d6612b9a7f4ffc` |
| `test_kicad_return_overlays.py` | `tests/test_roundtrip_overlays.py (adapted)` | `25a474f853eb77bdb94a247af4c455561f2943ac271c3db9b6a0d700ffc4e0dc` |

Adaptations: the existing parser supplies JSON-safe quoted tokens; coded and inline
net references are resolved before semantic comparison. No remembered project
defaults are silently excluded. Layer IDs, native via extent, drill and annular
minimums are explicit policy inputs, never imported board constants. Intakes
retain saved bytes and the original native archive; candidate preparation rechecks
both and never advances a review pointer. Unknown changes block the whole merge.
STEP readback uses optional OCP bindings selected through the environment; export
inputs/model dependencies and the expectations are hash-bound. Full hierarchical
path auditing replaces suffix-only auditing; repair writes a new board from
engine-exported netlist paths. Native editor update, Fusion/cloud acceptance and
manufacturing qualification are not claimed by these portable mechanisms.

Follow-up during the port: the source working tree grew the independent via-layer
regression. Adopted `hardware/tools/kicad_via_layers.py` into
`roundtrip/via_layers.py` (sha256 `6cb2990cd60a49196d774e211ce4b04c23930237488fc2df4fb6f1a28348eeea`),
and the strict padstack validation from `kicad_fusion_merge.py` (source sha256
`5f78ecd238cfcb4e1af8b310bf100628f4c11d9f9dc820c4dee2d06e72db1992`).
The refreshed overlay test source is `f36adfbc12e84092acc93d4a180adb6b543ecd593481892d1071b60887bc1735`.
Only the unit conversion helper from `fusion_rule_contract.py` is reproduced;
its source sha256 is `934a16bcbe5c3e4ba8908a2aa84c0e8185ad900d24b13d4f22e75859ca715a70`.
The native useDiameter profile is checked explicitly; unknown profiles refuse
rather than assuming the outer diameter also describes the inner ring.


## Data-only trial repair and tooling retirement (2026-11-02)

Trial: `E:/Projects/2k-cartridge-trial-20261031`. Its 32 local Python sources
and 10 cached bytecode files are preserved verbatim in
`vendor/trial-tooling-20261102.zip`. The embedded manifest identifies each
original relative path, size and full SHA256; the archive SHA256 is
`04e0aa9b28ed6e1c0f9a7215e2c8e170cf9ac136048346b3043f08e5aae68658`.
The archive is historical evidence, never an import path or runnable dependency.

| Retired local capability | Repository path / disposition |
|---|---|
| `review/build_views3d.py`, `finalize_board3d.py`, `glb_features.py`, `glb_optimize.py` | `review/board3d.py`, `glb_features.py`, `glb_optimize.py`, `derived3d.py` |
| `review/body_outlines.py` | `emit/fab_outlines.py` |
| `review/build_review_findings.py`, `place3/finding_locations.py` | `review/native_evidence.py`; project grouping remains JSON data |
| `place*/route_nets.py`, bulk/stitch/escape scripts | `autoroute/` APIs; retained routed board is input data |
| `place3/freeroute_bulk.py` (SHA256 `4188032817b9a29c4e5176d17558206531f0f4deda62a7ec00c365cadb53e9a1`) | `autoroute/campaign.py` + `kfr autoroute`: the same step order and two-truths gate; its hardcoded clearances, via shape, power-net table and jar/JRE paths became project-file reads, a routing-profile JSON and environment variables; its fixed 0.4 mm ground-ring margin became the pour-derived spoke corridor (thermal_gap + min_thickness + clearance) |
| `place3/stitch_via.py` (SHA256 `366073d24e4e0da0fa9e91b95243382a28929607c460f7737ba98c707b7ee8fb`) | `autoroute/contact_via.py` + `kfr stitch-islands`: the one-contact-via island law, gated like a routing pass; its hardcoded island coordinates, via shape, clearances and shapely site model became the engine's own refilled fills, the project rules and a per-island best-margin site search (`worker.op_contact_via_sites`) |
| `place3/enc_link.py` (SHA256 `6b43065b93b49705da860271776f540659d9892e9bce0d85ec4db845b5da035b`) | `autoroute/links.py` + `kfr close-links`: the single-link maze closer generalized from one named net to every open DRC row, seeding through-hole pads on both faces then a finer grid, each link gated like a routing pass |
| `MotionController_teensy_4.1/hardware/tools/pns_probe/pns_route_probe.cpp` @ `ad63dcae` (SHA256 `74648912495e1d6ab6304fc56b7c7d58d51a8d51771f2d82416e6955cf608216`, the adapter the sibling built and measured; GPL-3.0-or-later) | `native/pns/pns_route_probe.cpp`, verbatim; built here from the pinned KiCad 10.0.6 source (`toolchain.json` `kicad_source`) by `autoroute/pns.py`, never the sibling binary |
| `MotionController_teensy_4.1/hardware/tools/pns_probe/attach.cmake`, `prepare_build.py`, `run_probes.py` @ `ad63dcae` | `native/pns/attach.cmake` (same CMake, own comment) and `autoroute/pns.py` `build`/`route`/`close`: the WSL/Xvfb invocation and source attach generalized; acceptance is this repo's two-truths gate instead of the sibling's case verifier |
| `MotionController_teensy_4.1/hardware/tools/routing_experiment/campaign.py` @ `cac8d83a` (SHA256 `d29e0412b1a80e18f997c6395c8c448093db86788694d479c74fccf4e582f906`) `requests()` | `autoroute/pns.py` `_variants`: both directions, then a main-layer run with via escapes a few millimetres from the other-face end; generalized to let a through-hole end start on either face, with distances 3/6/10/16 mm and the gate as judge |
| `wagniusMotion/hardware/tools/routing_findings.py` @ `5d1d28f7` (SHA256 `665bc4d6d72704972ef1919e523a5803cc7cf49f3a96663258b622df31927cc0`) | `verify/route_quality.py` + `review/playground.route_quality_findings`: the per-net copper graph, fixed-node paths and the obstacle-free 45-degree reference re-based onto `verify/copper.py` (KiCad), its `routing_detour` finding contract kept; added the redundant-loop (cycle) measure |
| `MotionController_teensy_4.1/hardware/tools/routing_experiment/native_checks.py` @ `cac8d83a` (SHA256 `3412207906e2b41acf070fcf0b8bbd91991d4b9c2c731f382b0fb8e8521707e8`) `english_environment` | `env.english_kicad_config`: `system.language = "English"` in the private KiCad profile only, applied to every engine run with a private config home and to the review's KiCad launch; the user's own KiCad and Windows language are untouched |
| STEP extraction, pose probes, colour probes and routing experiments | Archived diagnostics. Calibrated STEP models, reports and original inputs remain data; no active command imports these scripts |

The footprint-normalization procedure comes from
`MotionController_teensy_4.1/hardware/tools/link_kicad_project.py`, SHA256
`9b3e8bb9f7958f14735d41fe384000c172b2e0d8e501afc2519c81c7ebd74dfc`.
Its catalog operation is generalized in `emit/footprint_library_worker.py`:
one template per reference, configurable library, environment-selected engine,
no board save or net rename in the worker. The historical root-UUID-prefixed
linker is NOT copied; `review/project_links.py` uses the measured root-excluded
path law. `emit/linked_import.py` composes this with source-terminal parity,
physical-terminal parity, geometry-preserving circle repairs, fresh fills,
DRC/ERC and unchanged project bytes.

Converter repair stays in `emit/legacy_sch.py`: hidden supply annotations lose
only their electrical hide flag, retaining power_in and hidden name/number
artwork. Package-less source devices become schematic-only. KiCad XML is the
parity oracle because its PCB-oriented s-expression netlist omits excluded
annotations (24 terminals in this trial); all 88 source terminals remain checked.
Frozen converter files were not edited.

## Component review consolidation, 2026-11-03

The richer component UI is merged into the shared renderer; the duplicate
release-checklist implementation is removed. Canonical component IDs remain,
initialization waits for the registered task identity, and rows come from the
shared evidence adapter. Keyboard selection, AI instruction editing, ignore
message editing and scoped component focus share the existing task API.

| Source | SHA256 | Destination |
| --- | --- | --- |
| `wagniusMotion/hardware/tools/component_review.html` | `5fe134c1d33164c9bf06811385eb7f466bae947fcb7f2dd4574ba875cb0ef7dd` | merged into `review/assets/component_review.html` |
| `wagniusMotion/hardware/tools/component_review.js` | `18d14ed8bb157ee31733b6611556f5779e344c48b2be33b65ef13e5334624b23` | merged into `review/assets/component_review.js` |
| `wagniusMotion/hardware/tools/component_review_groups.js` | `ad861403b06e4116693da203b30224580ade538a0a0a0212c20d9ec627ce51f5` | merged into `review/assets/component_review_groups.js` |

## Work outcomes and component decisions, 2026-11-03

Merged optional, source-bound work outcomes and component decision groups into
the shared preparation pipeline. Existing gate/findings evidence stays intact;
work outcomes cannot approve a release or waive failures. The predecessor
one-hour timing-report contract is deliberately excluded: the shared finding-work
ledger owns timing without that project-specific stop policy.

| Source | SHA256 | Destination |
| --- | --- | --- |
| `wagniusMotion/hardware/tools/review_work_update.py` | `6c77d17787a0b6df2bd0251f44ed92ae214c71f1f9dcb1ef2a61e4191c4708b2` | `review/work_update.py` |
| `wagniusMotion/hardware/tools/component_decisions.py` | `93c2f1bbb7e219852edc939e7bfa4084d2d948d621146a379b4e2c29951abe77` | `review/component_decisions.py` |

## Native-project view parity, 2026-11-03

Merged the missing 2D/3D/KiCad switch from `wagniusMotion/hardware/tools/board3d_controls.js`
(SHA256 `d4bf15038789e244a818cef27095d8c7b5f7c43bcd48555c3cd3c95ecd86f232`). The shared
coverage reporting is retained; native panel visibility and pressed states now
follow the selected mode. Selecting KiCad mode never launches an application;
opening remains a separate package-bound user action.

## Durable checklist and review activity, 2026-11-03

Merged the reference checklist store, three-way draft/conflict synchronization
and activity reader into the shared server. The checklist schema comes from
the shared renderer, not a named product. Publication-specific helper/CLI paths
are omitted from this first shared module; activity GET is read-only and reports
the latest 200 events with the full total. Task, checklist and native-launch
events share the explicit task-store database.

| Source | SHA256 | Destination |
| --- | --- | --- |
| `wagniusMotion/hardware/tools/review_checklist.py` | `48e9c6dd212b5251542c43c69fde20e5f882a40e72f60456935e5684c3a0e02e` | `review/checklist.py` |
| `wagniusMotion/hardware/tools/review_checklist_sync.js` | `d89b869bd5c9d116fc353f81b32850e05d366c8976ede0ab6531204d42eb0322` | `review/assets/review_checklist_sync.js` |
| `wagniusMotion/hardware/tools/review_activity.py` | `85d3e6d5a46a9aed4fdca500ca9c1ea61439a37127dc7280658df68c5b0ec400` | `review/activity.py` |

- `review/work_report.py`: merged `hardware/tools/finding_work_report.py` from the reference sibling; source SHA256 `20d83ff12f15d8337ed1a14559348e9a33881771ead4702106bad69934ffd415`. Budget is explicit positive finite report data; removed local viewer URL. Frozen measurements remain separate from live timing policy.

- `review/assets/kicad_readback_ui.js`: merged sibling `hardware/tools/kicad_readback_ui.js`, SHA256 `c4d91542e3464a875ecce1f1738deb424923c04b8d588e715c2cb8222fb7ed96`. Retains explicit scan/prepare/apply controls and polling; capability reasons shown. Shared saved-file intake is connected; common-source prepare/apply remains disabled pending a qualified binding/adapter.

- `roundtrip/fusion_return.py`: scoped native comparison from `wagniusMotion/hardware/tools/fusion_routing_return.py`, SHA256 `0b92414233f1edba8ccfd6a3da96d4b4d1fcb85f6698393be5042418db62bd20`. Project-specific source paths and publication removed; shared canonical XML and JSON encoding used.

## Generalized common-source workflow

`roundtrip/workflow.py` adapts the predecessor capture/prepare/publish protocol into the existing shared delivery pointer. Product paths, revision labels, native artifact producers and electrical checks become a local recipe contract, not hard-coded components. The workflow does not claim the product-specific producers have all been ported. Source working-tree pins:

- `wagniusMotion/hardware/tools/kicad_roundtrip.py`: `d02e04514277054d9d5d40a7970cca7a6595ac81a8b5b7420250917c0db36633`.
- `wagniusMotion/hardware/tools/kicad_readback_store.py`: `36e28325e36b8967b345078799f1b7db85441b603ea5dcc65dcd19cfc83276ef`.
- `wagniusMotion/hardware/tools/kicad_readback_jobs.py`: `02e72fb84a3f853de577e5b11774ff2478028e2c9be4a0a52e5be92550b024e7`.

Fusion comparison also rejects duplicate references/nets and independent annotation movement; these are additional preservation guards rather than silently accepted projection changes.

## Native return projection references

`ir/fusion_native.py` independently implements the native polygon/aperture and
technology-table projection described by the inspected sibling
`MotionController_teensy_4.1/hardware/tools/fusion_native_io.py`, SHA256
`911c3dd5f46962e3490a5283e20b0252ceda56cd38ff8cd15186bf346b12571f`.
No sibling executable is imported or copied into trial projects. Managed-library
XML caches are hash-bound design inputs, not repository source code.
The plotted-coordinate wire splitter is a local adapter around the unchanged
vendored schematic exporter; its regression checks interior pin endpoints.

## Shared review skin adopted on 2026-11-20

`MotionController_teensy_4.1/hardware/tools/review_theme.css`, SHA256
`8cf25df4b2e0d998c0401f348dc72e80e6dec5137fcd63f8daf488b51298cc14`,
was adopted into `src/kicad_fusion/review/assets/review_theme.css`. The palette and control rules are retained. The light selector uses :root to
match the existing token specificity; panel-token aliases and legacy board-panel
surface overrides were added, preserving finding severity accents. Both combined and dedicated schematic renderers inline this
owned asset. No source JavaScript, browser storage keys, layout replacements,
project data or runtime dependency on the sibling checkout were adopted.

## OpenCascade bindings as an owned tool (2026-11-20)

Not taken from another project. The STEP readers (`fab/step_worker.py`,
`emit/fab_outlines.py`, `review/step3d.py`, `review/assembly_models.py`,
`verify/model_fit.py`) import `OCP`; until this date the only way to supply it was a
bindings directory named through `KFR_OCP_BINDINGS`, and a docstring described that
directory as another checkout's. That wording is removed and the dependency is now
recorded in `toolchain.json` as `ocp_bindings`:

| asset | upstream | sha256 | here |
| --- | --- | --- | --- |
| `cadquery_ocp_novtk-7.9.3.1-cp311-cp311-win_amd64.whl` (OpenCascade 7.9.3 Python bindings, built without VTK; 46 109 252 bytes) | PyPI project `cadquery-ocp-novtk`, release 7.9.3.1, the file URL recorded in `toolchain.json` | `cbd88d73f779fc3c6c0c151c63d0ffee3c73d740c6af9f41299606c14c20854b`, equal to the digest PyPI publishes for that file (re-read from `https://pypi.org/pypi/cadquery-ocp-novtk/7.9.3.1/json` on 2026-11-20) | unpacked by `python -m kicad_fusion.toolchain fetch ocp_bindings` into `.tools/toolchain/`; the wheel's own `RECORD` is pinned by `install_sha256`, and `kicad_fusion.ocp` re-hashes every file `RECORD` names (and refuses a file it does not name) before `OCP` is imported |

One wheel is the whole dependency. The `novtk` build was chosen over `cadquery-ocp`
because the latter requires the `vtk` wheel and nothing here uses VTK; the declared
requirement `cadquery-ocp-proxy` is a version-tracking package whose code importing
`OCP` does not use. `KFR_OCP_BINDINGS` remains as an explicit override only: it is
used as given, is not hash-checked, and `kicad_fusion.ocp.describe()` reports it as
such. The interpreter that runs the STEP code is the system CPython 3.11 on Windows
x64 (KiCad's bundled interpreter is also 3.11); for any other interpreter the record
says which tags it was built for and the STEP clause is `not_verified` (exit 6).

## Packaged converter adoption (2026-11-29)

The following frozen files were adopted into the runtime package. The archive is
unchanged and no longer required for normal execution. Project defaults and the
standalone project-specific CLI were removed; imports are package-relative, and
frame graphics resolve their library from the source sheet.

| Frozen source | Packaged destination | Frozen SHA256 |
|---|---|---|
| `vendor/legacy/kicad_schematic_export.py` | `src/kicad_fusion/emit/_legacy_core.py` | `6738bb909cd017ce218c38b0533176be68c5a30a6e249742573fc5579318173f` |
| `vendor/legacy/schematic_geometry.py` | `src/kicad_fusion/emit/_legacy_geometry.py` | `b3f64a929b9b7f31681d65dc0ee8fc44a6af69b817484ac54ff3a0682b17da7d` |
| `vendor/legacy/validate_kicad_hierarchy.py` | `src/kicad_fusion/emit/_legacy_hierarchy.py` | `30aa7f0215e1bc3b4ac2aee2e47f8ee2881a38cf6b0dc26bca92c9012c9621dc` |

Changed after adoption (2026-11-29): `_legacy_core.py` reads a symbol circle's radius from
EAGLE's `radius` attribute (it read `r`, which made every circle radius 0) and writes a
circle of width 0 filled, as EAGLE draws it; filled shapes use KiCad's `outline` fill, since a
symbol library holding `(fill (type solid))` does not load in KiCad 10. The frozen source keeps
the original.
