# Provenance

Where the code and knowledge in this repository came from.

Everything listed here originates in `D:\Projects\MotionController_teensy_4.1`
(the "source project"). Recorded against:

    commit  7eec3d5613295ff6317772a0f9c9436221224a6e
    date    2026-10-10T17:57:56+02:00

Hashes are the first 16 hex characters of the sha256 of each source file at that
commit. Re-check before trusting a row:

    sha256sum <path>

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
