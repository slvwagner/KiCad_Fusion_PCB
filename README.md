# KiCad_Fusion_routing

Generate correct, fabrication-ready KiCad schematics and PCB layouts from a spec,
with an agent doing the work and KiCad itself doing the judging.

Generalized from `MotionController_teensy_4.1`, which produced a real six-layer
board but whose own documentation marks its output **"not for fabrication"**.
This project exists to close that gap honestly: to make "fabrication-ready" a
gate with named clauses, where anything we cannot actually verify is reported as
`not_verified` rather than quietly assumed.

## Status

**Working today:**

- `kfr synth sch` — **a spec goes in, a schematic KiCad vouches for comes out.**
  `boards/blink.yaml` names six parts by manufacturer part number and no library
  symbol at all; the resolver finds the symbols, the synthesizer places them and
  routes a wire tree per net, and KiCad judges the result: its own netlist export is
  the exact multiset of terminals the spec asked for, and
  `sch erc --exit-code-violations` exits 0. Regenerating gives byte-identical output.
  A net the router refuses is connected by a name label instead of a wire, so it is
  drawn worse rather than connected wrong. See "the acceptance slice" in
  `docs/findings.md`.
- `boards/rt1062/` — **the fanout.** A 196-ball NXP MIMXRT1062DVJ6B with every ball
  brought out to its own test land, the 196 lands on a ring around the part, each wired
  to the ball it serves. KiCad's netlister agrees with the spec on all 392 terminals and
  196 of 196 nets route. Generated from the symbol by `boards/rt1062/make_spec.py`.
  ERC is **not** clean here, and deliberately: the part's library types all 48 of its
  supply balls `power_out`, so grouping them onto the one node they physically are
  makes KiCad report `pin_to_pin` 31 times. See "A 196-ball fanout" in `docs/findings.md`
  for why that is left for a human rather than edited away.
- `kfr resolve` — resolve a spec's parts to KiCad library symbols, reporting every
  candidate it rejected and why. 23,892 symbols across 223 libraries, `extends`
  chains followed.
- `kfr convert` — read a Fusion `.f3z` and write a KiCad project. The schematic
  path is complete and verified: on a real six-layer board it converts 28
  hierarchical sheets and proves **every sheet's netlist matches the source**.
- `ir/sexpr.py` — a real s-expression reader/writer, conformance-tested against
  all 223 KiCad global symbol libraries (222 MB) and the footprint libraries
- `verify/parity.py` — the netlist oracle, proven on real full-scale artifacts
- `verify/erc.py` — KiCad's electrical rule check as a second, independent verdict
- `evidence.py` — hash-binding with torn-read detection
- `io.py` — atomic Windows-safe writes
- `cli.py` — `kfr` with the exit-code contract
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

Not yet built: board synthesis at **scale**. `synth/board.py` is the single-row, two-layer
slice, so beyond it a spec is schematic-only — `kfr route boards/rt1062/rt1062.yaml` refuses
the 196-land fanout (`no pads to frame an outline around`) rather than drawing a board it
cannot route, which is why `kfr gate fab` on that spec reports no clauses at all. The board
path (Phase 3) and the gate (Phase 4) have landed; what remains is hierarchy, plane pours,
BGA escape and 4/6-layer stackups (Phase 6). Placement readability has had its first pass —
cell sizing, paper wrapping and connectivity-ordered placement, the faults found by plotting
the sheet rather than by reasoning it out (see "Reading the sheet, not just the netlist" in
`docs/findings.md`); scale is still open. See the phase plan in `docs/plan.md`.

## Setup

Nothing is installed by default and **no path is hardcoded anywhere**. Point the
package at a KiCad installation:

```bash
export KFR_KICAD_ROOT='E:\<your>\KiCad'   # PowerShell: $env:KFR_KICAD_ROOT='...'
```

Optional overrides: `KFR_KICAD_CLI`, `KFR_KICAD_PYTHON`, `KFR_KICAD_SYMBOLS`,
`KFR_KICAD_FOOTPRINTS`. See `src/kicad_fusion/env.py`.

KiCad 10.0.6 is the pinned target — one engine for `kicad-cli`, `pcbnew` and the
editor, so whatever writes an artifact is what later judges it. The source project
mixed 9.0.7 `pcbnew` with a KiCad 10 CLI on the same artifact, recording which
engine produced a result nowhere — the version now goes into every manifest.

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
```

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

# with the library corpus and real fixtures: ~70 s
KFR_KICAD_ROOT='<your>\KiCad\10.0' PYTHONPATH=src python -m unittest discover -s tests
```

## Layout

```
src/kicad_fusion/
  ir/       format readers and writers; no design decisions
  libs/     spec component -> KiCad symbol and footprint
  synth/    partition, design, place, quantize, connect, wire
  emit/     write design objects out as KiCad files
  verify/   prove things using KiCad's own tools
  fab/      export and gate the fabrication-ready claim
checks/     registry.yaml -- machine-readable failure modes and their detectors
vendor/     provenance for everything taken from the source project
```

`fab/` and `skills/` both exist now. What is still partial is `skills/`: `kicad-pcb/references/`
carries the board-independent doctrine and `kicad-design/` is the review-and-presentation
skill, but the full `kicad-pcb` port is still to come.

Nothing in `src/` imports from `vendor/`.

## Two rules worth knowing up front

**The oracle is KiCad, not us.** Correctness is asserted by comparing the spec's
intended connectivity against a netlist KiCad produced by reading our output —
never by our own reader agreeing with our own writer. The source project's manual
puts it plainly: *"Do not call agreement between two tools using the same
transform independent validation."*

**No clause is satisfied by weakening a rule.** The source project's most-repeated
doctrine is *"Do not relax clearances, hole sizes or other board constraints just
to obtain a passing result."* The fabrication gate enforces that mechanically, by
diffing the rule set against the previous run.
