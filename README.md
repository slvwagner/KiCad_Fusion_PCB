# KiCad_Fusion_routing

Generate correct, fabrication-ready KiCad schematics and PCB layouts from a spec,
with an agent doing the work and KiCad itself doing the judging.

What this project is really about is the honesty of "fabrication-ready". It is a
gate with named clauses, where anything we cannot actually verify is reported as
`not_verified` rather than quietly assumed.

## Status

**Working today:**

- Saved-project exchange: `kfr exchange scan/capture/prepare/verify-copper`,
  full hierarchical identity auditing/repair with `kfr project-links`, and
  independently checked assembled STEP exports with `kfr step`. The return
  adapter creates bounded, hash-bound candidates; native Fusion qualification
  remains `not_verified`. See [the reusable exchange workflow](docs/exchange.md)
  for commands, explicit policy inputs and verification scope.
- `kfr synth sch` — **a spec goes in, a schematic KiCad vouches for comes out.**
  `boards/blink.yaml` names six parts by manufacturer part number and no library
  symbol at all; the resolver finds the symbols, the synthesizer places them and
  routes a wire tree per net, and KiCad judges the result: its own netlist export is
  the exact multiset of terminals the spec asked for, and
  `sch erc --exit-code-violations` exits 0. Regenerating gives byte-identical output.
  A net the router refuses is connected by a name label instead of a wire, so it is
  drawn worse rather than connected wrong. See "the acceptance slice" in
  `docs/findings.md`.
- `kfr resolve` — resolve a spec's parts to KiCad library symbols, reporting every
  candidate it rejected and why. 23,892 symbols across 223 libraries, `extends`
  chains followed.
- `kfr route` — **a spec goes in, a routed two-layer board comes out.** `boards/blink.yaml`
  places six footprints and routes 33 tracks across `F.Cu` and `B.Cu`, and KiCad's own DRC
  returns **zero violations and zero unconnected items**. A net that crosses another drops
  to the back layer through vias, so the routing does not depend on a placement order that
  happens to be planar. Clearance is never relaxed to make a route fit: a net that will not
  route at the declared clearance and width fails the build rather than nudging the rule
  down. This is the board half of the **vertical slice** only — one row of footprints at a
  fixed pitch — and it refuses a spec beyond that instead of drawing one that is wrong.
- `kfr gate fab` — **the fabrication gate**, the definition of done. Re-runs the schematic
  half (netlist parity + ERC), then the board half — DRC clean, export set complete, closed
  outline, drill PTH/NPTH, PnP rows == placed refs, fresh fills — and reports impedance,
  ampacity, thermal, assembly DFM and mechanical fit as `not_verified` until a human waives
  them with a reason, an `authorized_by` and a date. On `boards/blink.yaml` it is
  **11 pass / 5 not_verified**, `fabrication_ready: false`, exit `6`; waiving the five
  estimates flips it `true`, while a waiver on a hard clause is refused outright. It also
  diffs the design rule set against the previous run, so a clearance, hole size or netclass
  relaxed between runs is a finding rather than a pass.
- `kfr convert` — read a Fusion `.f3z` and write a KiCad project, one sheet per
  hierarchical sheet, proving each sheet's netlist against the source. The conversion
  driver is the one vendored component; see `vendor/PROVENANCE.md`.
- `ir/sexpr.py` — a real s-expression reader/writer, conformance-tested against
  all 223 KiCad global symbol libraries (222 MB) and the footprint libraries
- `verify/parity.py` — the netlist oracle: two netlists compared as multisets of
  terminals. Its real-scale and cross-engine tests read a corpus from outside the
  repository, through `KFR_PARITY_CORPUS`
- `verify/erc.py` — KiCad's electrical rule check as a second, independent verdict
- `evidence.py` — hash-binding with torn-read detection
- `io.py` — atomic Windows-safe writes
- `cli.py` — `kfr` with the exit-code contract

Not yet built: board synthesis at **scale**. `synth/board.py` is the single-row,
two-layer slice, so beyond it a spec is schematic-only and the router refuses rather
than drawing a board it cannot route. The board path (Phase 3) and the gate (Phase 4)
have landed; what remains is hierarchy, plane pours, BGA escape and 4/6-layer stackups
(Phase 6). Placement readability has had its first pass — cell sizing, paper wrapping
and connectivity-ordered placement, the faults found by plotting the sheet rather than
by reasoning it out (see "Reading the sheet, not just the netlist" in
`docs/findings.md`); scale is still open. See the roadmap in `docs/plan.md`.

## Setup

Nothing is installed by default and **no path is hardcoded anywhere**. Point the
package at a KiCad installation:

```bash
export KFR_KICAD_ROOT='<root-of-a-KiCad-install>'   # PowerShell: $env:KFR_KICAD_ROOT='...'
```

Optional overrides: `KFR_KICAD_CLI`, `KFR_KICAD_PYTHON`, `KFR_KICAD_SYMBOLS`,
`KFR_KICAD_FOOTPRINTS`. See `src/kicad_fusion/env.py`.

KiCad 10.0.6 is the pinned target — one engine for `kicad-cli`, `pcbnew` and the
editor, so whatever writes an artifact is what later judges it. Mixing two engine
versions on one artifact, with no record of which produced a result, is a latent
correctness hazard; the version now goes into every manifest.

## Usage

```bash
PYTHONPATH=src python -m kicad_fusion.cli env
PYTHONPATH=src python -m kicad_fusion.cli parity <expected.xml> <actual.xml>
PYTHONPATH=src python -m kicad_fusion.cli evidence <root> <manifest.json>

# Fusion archive -> KiCad project, and prove every sheet's netlist
PYTHONPATH=src python -m kicad_fusion.cli convert <archive.f3z> --outdir <dir> --parity

# The board half: synthesize a two-layer board from a spec, and let DRC judge it
PYTHONPATH=src python -m kicad_fusion.cli route boards/blink.yaml --outdir <dir>

# The fabrication gate: prove a design is fabrication-ready, or say it is not
PYTHONPATH=src python -m kicad_fusion.cli gate fab <spec.yaml> --outdir <dir>

# Derive a data-only review playground from an electronics project, and
# optionally strip every track, via and pour for a routing trial.  The target
# holds inputs and generated evidence only; the tooling stays in this checkout.
PYTHONPATH=src python -m kicad_fusion.cli review playground \
    --root <new-playground> --project <kicad-project> \
    [--fusion <archive.f3z>] [--strip-copper] [--no-publish]
```

### Routing a placed board

For the generated review controls, native DRC findings, and verification commands,
see [board review](docs/board-review.md). The [schematic review guide](docs/schematic-review.md)
covers the schematic workspace, selection shared with PCB/3D and its remaining
integration gaps. The [STEP assembly builder](docs/board-review.md#supplied-step-assembly)
binds supplied component geometry without adding project-local tools.

Every pass below is gated (opens strictly fall or stay, no new non-silkscreen
DRC object, no net's copper splits), never writes its input, and takes
`--publish-root <playground>` to republish the review when it writes a board.
Tools are fetched and hash-checked by `python -m kicad_fusion.toolchain fetch`;
KiCad's own push-and-shove router is built once with
`python -m kicad_fusion.autoroute.pns build` (WSL, pinned KiCad source).
On Windows it can also be built natively (Visual Studio with C++, about 75 min
and 10 GB the first time): set `KFR_NATIVE_ROOT` to a drive with room and run
`python -m kicad_fusion.autoroute.pns_windows all`. With `KFR_NATIVE_ROOT` set
and the build recorded in `toolchain.json`, trials use it instead of WSL;
`KFR_PNS_BACKEND=wsl|windows` chooses explicitly.
The same build makes `kfr_native_ops` (headless KiCad operations, starting with zone
fill: `python -m kicad_fusion.autoroute.native_ops fill <board> <out>`).
Differential pairs route as pairs, with width and gap from the board's rules:
`python -m kicad_fusion.autoroute.diffpair <board> <work> <out_board> [--net NAME]`.
A routed pair's two lengths are matched with meanders (KiCad's own tuner):
`python -m kicad_fusion.autoroute.tuning <board> <work> <out_board> --max-skew-mm X [--net NAME] [--max-coupled-span-mm Y]`.
`route-board` does both when its profile asks: `"diff_pairs": {"nets": [...]}` routes
those pairs first and protects them from every later pass, and
`"length_match": {"max_skew_mm": X}` matches them last. Its exit code then also covers
the pairs (5 when one is not routed as a pair or not matched, 6 when a length could not
be confirmed).

```bash
kfr() { PYTHONPATH=src python -m kicad_fusion.cli "$@"; }

kfr route-board <board> --profile <profile.json> --work <dir>   # the whole chain in one command
python -m kicad_fusion.autoroute.groups <board> [profile] [--through-series]  # signal groups, by connectivity
python -m kicad_fusion.autoroute.bundle <board> <profile> <work> <out>  # route each group as a parallel bundle
python -m kicad_fusion.autoroute.cage <board> <REF.PAD> [--radius 5]  # is a pin caged? names the walls, tests a corridor
python -m kicad_fusion.autoroute.pns inner-trial <board> <work> <layer>  # can the native router use that layer?
kfr autoroute <board> --profile <profile.json> --work <dir> --out <board>  # one general-router pass
kfr pns-links <board> --profile <p> --work <dir> --out <board>  # KiCad's router, link by link
kfr pns-ripup <board> --net <net> --profile <p> --work <dir> --out <board>  # rip one blocker
kfr stitch-islands <board> --net GND --work <dir> --out <board> # contact vias for pour islands
kfr pns-shorten <board> --profile <p> --work <dir> --out <board> # re-route detours, vias allowed
kfr remove-loops <board> --work <dir> --out <board>             # delete redundant loop branches

# Look before you judge (skills/kicad-pcb/references/see-the-route.md)
python -m kicad_fusion.review.snapshot <board> <out.svg> both && node tests/browser/svg_to_png.mjs <out.svg> <out.png>
python -m kicad_fusion.verify.route_quality <board> [<reference-board>]
```

Design rules come from the project and are changed only by a person. Named fabrication
profiles (`src/kicad_fusion/rule_profiles.json`: `high_bga`, `low_cost`) are applied with a
record and checked against it; applying never lowers a stricter project rule, and an
unconfirmed value keeps `check` at exit 6:

```bash
python -m kicad_fusion.rules list
python -m kicad_fusion.rules apply <project.kicad_pro> high_bga --authorized-by NAME --date YYYY-MM-DD
python -m kicad_fusion.rules check <project.kicad_pro>
```

A board's thickness is a board constraint, and is set the same way: by a person, into a
new board file, with a record beside it. A spec states it as `board_thickness_mm`; a
spec that states none still builds, with the engine default written out and reported
`not_verified` (gate clause `F11_board_thickness`, exit 6). An imported board carries the
importer's default whatever its source says, and the import says so. `set` scales nothing:
a detailed stackup that sums to another total is refused (exit 5) until a
`--dielectric-plan` says which dielectric layers change.

The spec key and `set` read the value with one reader: a plain decimal in millimetres
(`1.0`, not `1_0`, `1e0`, `+1.0` or `1.0mm`) inside an accepted range of 0.1 to 10 mm,
and `--date` is a real calendar date; anything else is exit 2 and nothing is written.
The range is a guard against a slipped key, not a fabrication rule: a board outside it
states its own (`--min-mm` / `--max-mm`, or `board_thickness_range_mm: [low, high]` in
a spec), and the record carries the range that was used.

`check` passes only for a decision: a record that names a person and a date and is bound
to exactly these board bytes. A number that merely equals the board's is not one, since
the engine default equals itself. Work on the board after the decision moves its hash, and
that is exit 5 until a person binds the record to the board again; `bind` refuses when
the thickness itself changed.

```bash
python -m kicad_fusion.board_thickness show <board.kicad_pcb>      # what the file declares
python -m kicad_fusion.board_thickness source <board.brd>          # what a source document states
python -m kicad_fusion.board_thickness set <board.kicad_pcb> 1.0 --out <new.kicad_pcb> \
    --authorized-by NAME --date YYYY-MM-DD [--dielectric-plan plan.json] [--min-mm MM] [--max-mm MM]
python -m kicad_fusion.board_thickness check <new.kicad_pcb>       # 0 decided and bound, 5 differs or other bytes, 6 no decision
python -m kicad_fusion.board_thickness bind <new.kicad_pcb> --authorized-by NAME --date YYYY-MM-DD
python -m kicad_fusion.review.thickness3d <board.kicad_pcb> --out <new dir> [--compare <other.kicad_pcb>]
                                                                   # 5 when a board states two thicknesses
```

The routing profile (JSON) carries preferences, never board rules: power nets
and width, ground nets, pass schedule, and `autoroute_settings` with layer
directions named `top`/`bottom`. `route-board` routes signal groups as bundles
first ([signal-group bundles](skills/kicad-pcb/references/signal-group-bundles.md));
`"bundle": false` turns that off. Measured results and pitfalls behind these
commands are in [`docs/findings.md`](docs/findings.md).

Exit codes are the interface:

| Code | Meaning |
|---|---|
| `0` | everything in scope passed |
| `5` | findings present — a violation or a mismatch, not a crash |
| `6` | a clause could not be verified and has not been waived |
| `2` | tooling failure: bad input, missing KiCad, a hash that moved |

`5` and `6` are never folded into `0`.

## Testing

```bash
# default suite: milliseconds, no KiCad needed
PYTHONPATH=src python -m unittest discover -s tests

# with the library corpus and the KiCad-dependent tests: a few minutes
KFR_KICAD_ROOT='<root-of-a-KiCad-install>' PYTHONPATH=src python -m unittest discover -s tests

# the oracle's real-scale and cross-engine tests, against a corpus kept outside the tree
KFR_PARITY_CORPUS='<dir with netlist-*.xml>' PYTHONPATH=src python -m unittest tests.test_parity
```

## Layout

External trial projects contain data only. All automation is run from this
repository; see [data-only project operations](docs/data-only-projects.md) for
the audit, recoverable script retirement and complete linked-import workflow.

```
src/kicad_fusion/
  ir/       format readers and writers; no design decisions
  libs/     spec component -> KiCad symbol and footprint
  synth/    partition, design, place, quantize, connect, wire
  emit/     write design objects out as KiCad files
  verify/   prove things using KiCad's own tools
  autoroute/ the external-autorouter bridge: DSN/SES surgery and measurement
  fab/      export and gate the fabrication-ready claim
checks/     registry.yaml -- machine-readable failure modes and their detectors
skills/     board-independent doctrine, kept in the repo so it travels with it
vendor/     the frozen predecessor code, hash-bound -- see PROVENANCE.md
tools/      supporting tools (the engineering event log)
```

`vendor/` is the one deliberate exception to the rest of this repository: it is a
**provenance vault**, frozen and hash-bound, and naming where its code came from is
the entire purpose of the file that describes it. Nothing else here names a board, a
product or another checkout — `tests/test_no_literals.py` enforces that for `src/`
and `tests/test_doctrine_generic.py` enforces it for the doctrine.

Only `emit/legacy_sch.py` may reach `vendor/`; it is the sanctioned adapter for
`kfr convert`. No other module in `src/` imports from `vendor/`.

## Two rules worth knowing up front

**The oracle is KiCad, not us.** Correctness is asserted by comparing the spec's
intended connectivity against a netlist KiCad produced by reading our output —
never by our own reader agreeing with our own writer. Do not call agreement between
two tools using the same transform independent validation.

**No clause is satisfied by weakening a rule.** Do not relax clearances, hole sizes
or other board constraints just to obtain a passing result. The fabrication gate
enforces that mechanically, by diffing the rule set against the previous run.
