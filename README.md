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

- `kfr convert` — read a Fusion `.f3z` and write a KiCad project. The schematic
  path is complete and verified: on a real six-layer board it converts 28
  hierarchical sheets and proves **every sheet's netlist matches the source**.
- `ir/sexpr.py` — a real s-expression reader/writer, conformance-tested against
  all 223 KiCad global symbol libraries (222 MB) and the footprint libraries
- `verify/parity.py` — the netlist oracle, proven on real full-scale artifacts
- `evidence.py` — hash-binding with torn-read detection
- `io.py` — atomic Windows-safe writes
- `cli.py` — `kfr` with the exit-code contract

Not yet built: the board path (`.brd` → `.kicad_pcb`), the symbol resolver, the
synthesizer, the fab gate. See the phase plan in `docs/plan.md`.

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
  libs/     spec component -> KiCad symbol and footprint          (phase 3)
  synth/    partition, place, quantize, wire                      (phase 3)
  emit/     write design objects out as KiCad files               (phase 2)
  verify/   prove things using KiCad's own tools
  fab/      export and gate the fabrication-ready claim           (phase 4)
vendor/     provenance for everything taken from the source project
skills/     the field manual, for the agent
```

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
