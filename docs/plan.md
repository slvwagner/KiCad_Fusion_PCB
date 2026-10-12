# KiCad_Fusion_routing — agent-driven schematic & PCB generation

## Context

`MotionController_teensy_4.1` (190 commits) contains ~2,900 lines of hard-won KiCad
field manual, ~15 genuinely reusable engine modules, and a 60-file test suite.
We want to generalize it into a system where an agent starts from a **spec** and
produces **correct, fabrication-ready** schematics and PCB layouts.

Two findings reframe the work:

1. **KiCad was never the deliverable there.** Fusion/EAGLE-XML was authoritative;
   KiCad 9.0.7 was a headless *verification engine*. The repo's own docs mark its
   output **"not for fabrication."**
2. **There is no netlist→schematic synthesizer.** The old project built a
   schematic *renderer* (re-presents an existing `.sch`) and a wire *router*
   (orthogonal A* on a 1.27 mm grid), plus complete KiCad sheet/symbol emitters —
   but no symbol resolution and no placement. That missing upstream half is the
   core new work.

### Decisions locked (user)

| Decision | Choice |
|---|---|
| Target CAD | Both directions, but **KiCad-native first**; Fusion round-trip sequenced after |
| Input | **Spec / netlist** → synthesized schematic (not conversion of an existing design) |
| Done means | **Fabrication-ready** — gate must verify: exports+DRC, stackup, ampacity, impedance |
| Part libraries | **KiCad stock global libraries** (223 symbol libs, 155 footprint libs installed) |

## What is reusable (the answer to "what can we use")

**Copy verbatim** — `cad_io.py` (atomic Windows-safe write), `connectivity_regressions.py`
(partition-superset check; 28 lines, best idea in the repo), `pcb_cpsat_backend.py`,
`run_kicad_headless.py` (parameterize config paths), `escape_slot_planner.py`.

**Refactor behind an interface** — `native_geometry.py` → split EAGLE reader vs
IR-agnostic geometry; `filled_connectivity.py` → pluggable object source;
`kicad_schematic_export.py` (1478 lines) → split three ways into `emit/kicad_sch.py`
(the reverse-engineered sheet grammar — highest-value artifact), `ir/eagle_compat.py`,
and `verify/parity.py` (the correctness oracle). Router cost model from
`native_schematic.py`.

**Reimplement** — `build_native_drc_copy.py`, `link_kicad_project.py` (version-locked,
EAGLE-shaped). Carry over two good ideas: content-fingerprinted footprint cataloging,
and the post-hoc geometry-unchanged assertion.

**Do NOT port** — the ~290 `apply_*/diagnose_*/finish_*/_2026*` one-off scripts. They
encode one board's topology and are the reason the old repo is hard to generalize.

**Knowledge layer** — `hardware/skills/kicad-pcb/` (SKILL.md + 9 references) ports
nearly verbatim; it is board-independent doctrine.

## Architecture

Library + CLI. The old repo's dominant liability is 297 module-level-constant
`__main__` scripts that cannot be imported.

```
src/kicad_fusion/
  ir/       sexpr.py (real parser) · spec.py · fusion.py · eagle_compat.py · kicad.py
  libs/     symbol_index.py · footprint_index.py · resolve.py     ← NEW, highest risk
  synth/    partition.py · design.py · place.py · quantize.py · connect.py · wire.py
  emit/     kicad_sch.py · kicad_pcb.py · legacy_sch.py           ← NEW inverse
  verify/   parity.py · drc.py · erc.py · geometry.py · regressions.py
  fab/      export.py · stackup.py · derate.py · gate.py          ← NEW
  roundtrip/  snapshot.py · cli.py
vendor/     verbatim old code + PROVENANCE.md (source commit + sha256 per file)
skills/     kicad-pcb/ (ported) · kicad-design/ (new)
checks/     registry.yaml  ← machine-readable failure modes
boards/     specs (tracked) · generated output (gitignored)
tests/      unittest, no KiCad · tests/integration/ (needs KiCad, opt-in)
```

**Boundary rule:** nothing in `src/` imports from `vendor/`. Adapters only.

**Pin one KiCad version: 10.0.6.** The old repo mixes 9.0.7 pcbnew with a KiCad 10
CLI on the same artifacts — a latent correctness hazard. Record the version in every
manifest. (Verified: KiCad 10 `.kicad_sym` is `(version 20251024)` vs 9's `20241209`,
so the symbol-library grammars genuinely differ. But every `.kicad_sch` — including
the 19 shipped inside KiCad 10's own `template/` tree — still declares
`(version 20250114)`, byte-identical across both installs. The sheet grammar did not
move between 9 and 10, which is what makes emitting it safe.)

**Exit codes:** `0` pass · `5` findings present (not a crash) · `6` a clause is
`not_verified` and unwaived · `2` tooling failure. 5 and 6 must never collapse to 0.

**No literals in `src/`** — no paths, dimensions, net names, or hashes. Enforced by a test.

## Phases

**Phase 0 — Skeleton + oracle.** Package layout, CLI shell, `vendor/` + provenance,
`ir/sexpr.py` + corpus conformance test against all 223 global libs, `verify/parity.py`
extracted, hash-binding/snapshot utilities, no-literals test.
→ *Deliverable: the oracle works on the existing real KiCad project, zero synth code.*

**Phase 1 — Board import, EAGLE→KiCad, on real data.** `build_native_drc_copy` ideas
against the real 5.7 MB board, KiCad 10 pinned, hash-bound `pcb drc`.
→ *Exercises read/emit/verify spine with least new logic.*

**Phase 2 — Emit + oracle, direction B, schematic.** EAGLE `.sch` → KiCad sheets with
`parity()` as acceptance on the old 34-sheet schematic. Proves the sheet grammar on a
large real input.

**Phase 3 — THE VERTICAL SLICE (keystone).** `libs/` resolver + `synth/` for the
two-layer, one-sheet, ≤10-component case + `boards/blink.yaml`.
→ *Smallest end-to-end path: spec → schematic → KiCad-verified netlist → board → clean
DRC. Everything before is infrastructure; everything after is scale.*

**Phase 4 — Fab gate.** `fab/export.py` + `gate.py` + `stackup.py`, manifest, clauses,
waiver mechanism. Run on `blink`.

**Phase 5 — Round-trip, content-verified.** R1 KiCad board → EAGLE (real files, not
fixtures); R2 the new KiCad→EAGLE schematic inverse. Contract is **electrical-content
equality**, not file equality.

**Phase 6 — Scale.** Multi-sheet hierarchy, plane pours, >100 nets, BGA escape, CP-SAT
placement, 4/6-layer stackups.

**Phase 7 — Fab qualification.** Ampacity, impedance, thermal into named clauses.

## The killer gap: spec → schematic

> **Built, 2026-10-11.** `kfr synth sch boards/blink.yaml` runs the whole path and
> exits 0: KiCad loads the sheet, its netlister returns exactly the terminals the
> spec names, ERC reports zero violations, and regeneration is byte-identical.
> Two things below changed on the evidence — see `docs/findings.md` for each.
> **(a)** `synth/wire.py` was ported after all, and is the primary path: every net is
> routed, and a net that will not route falls back to a labelled stub per pin, so a
> routing bug produces an ugly sheet rather than a disconnected one. **(b)** the
> hidden-`power_in` instruction below is aimed at a hazard the pinned libraries do not
> contain (0 of 150,324 `power_in` pins are hidden), but the opposite problem is live:
> an undriven `power_in` pin passes netlist parity and fails ERC, so a supply net with
> no `power_out` gets a `PWR_FLAG`.

> **Scaled, 2026-10-12.** `boards/rt1062/` — 196 balls, 196 lands, 197 parts, 164 nets
> — runs the same path: KiCad's netlister agrees on all 392 terminals and 196 of 196
> nets route. Three things had to be learned to get there, all in `docs/findings.md`
> under "A 196-ball fanout": a ring land's rotation is the opposite of the obvious one
> (point its lead *back* at the part, or its own body walls off its connection point,
> which reads exactly like congestion); `merge_units` must take the `hide` flag off the
> pins it draws, because a hidden pin is one KiCad connects by name rather than by the
> wire; and nets group by **pin name**, not by ball, because 196 balls are 164 nodes.
> ERC here is deliberately not clean — the part's library types all 48 supply balls
> `power_out`, so an honest netlist makes KiCad report `pin_to_pin` 31 times, and
> re-typing the part to clear that would be editing the thing under test.

**Resolver** (`libs/symbol_index.py`): index 223 global `.kicad_sym` + project libs;
parse with `ir/sexpr.py`; **chase `extends` chains** — verified 170 of 223 libraries
use them, and a resolver that ignores `extends` reports *zero pins* for three-quarters
of the library set. Also handle 48 libs with `alternate` pin names, multi-unit parts
(quad op-amps), non-numeric pins (`EP`, `SHIELD`), and hidden `power_in` pins (which
silently merge nets — **do not emit them**; only explicit power symbols create supplies).
And keep **every body style** of a unit, not one per unit index: 1,444 symbols have a
unit drawn in more than one style, and keeping one silently costs 1,035 of 23,892
symbols their pins.

Resolution precedence: explicit `symbol:` lib_id → `mpn:` via a project `mpn-map.yaml`
→ `hint:` search that **reports all candidates and picks none if >1 match**. Never guess.
Footprint resolution asserts symbol pin numbers ⊆ footprint pad numbers.

**Placement** (`synth/place.py`): deterministic shelf/skyline packer at 1.27 mm pitch,
with `near:` hints satisfied by construction. Invariant: **placement never affects
correctness** — netlist parity is placement-independent, so bad placement yields an
ugly sheet, not a wrong one.

**Quantize**: snap *pin landings*, not symbol origins; report unresolvable pins rather
than silently shifting them.

**Wire**: reuse the extracted A* router (turn cost 2, foreign-net crossing 12, junction
splitting). Then mandatorily run the oracle: `kicad-cli sch export netlist` multiset
== spec. This is KiCad's own netlister agreeing with the spec — genuinely independent,
not our code agreeing with our code.

*As built:* `synth/wire.py` is that router, ported with four departures recorded in
`vendor/PROVENANCE.md`. `synth/connect.py` runs it per net and falls back to a labelled
stub for any net it refuses, so the oracle has to agree either way.

## Fabrication gate

`kfr gate fab` → `fabrication_manifest.json`. **Hard clauses** (all must pass):
netlist parity · ERC clean · DRC clean (`violations == 0`, `unconnected_items == 0`) ·
fresh fills · export set complete + sha256'd · closed outline · drill table classified
PTH/NPTH · PnP rows == placed refs · fab-notes.md present · geometry audits recorded
with checked-item counts. **`not_verified` clauses** (each needs an explicit human
waiver or `fabrication_ready` stays `false`): impedance, ampacity, thermal, assembly DFM,
mechanical fit.

Free via `kicad-cli pcb export` (verified subcommands): `gerbers`, `drill`, `pos`,
`step`, `ipcd356`, `odb`, `ipc2581`, `gencad`, `stats`. This is orchestration, not
research. Impedance/ampacity/stackup need real new work and land as labelled estimates.

**Doctrine clause, enforced mechanically:** no clause may be satisfied by editing a
rule, clearance, or hole size. The gate diffs `.kicad_dru` and netclass settings against
the previous run; an unexplained relaxation that changes a DRC outcome is a `fail`.
Prose does not enforce — this does.

## Verification

Port the five durable properties: hash-binding (re-verify hashes before *and* after a
check) · partition-superset comparison (a lost connection is a regression **even when
open count improves**) · exit-code 0/5 discipline · atomic snapshots with a `current.json`
pointer · two test tiers (default suite needs no KiCad; integration opt-in via env var).

Add: the **oracle test** (assert against `kicad-cli`, never our own IR) · **grammar
corpus conformance** · **negative load tests** (emit the constructs that kill a whole
sheet load — `(fill none)`, `(pin bidi …)`, `:` in a symbol name — and assert KiCad
*rejects* them, so the guards are proven to have teeth) · no-literals test · determinism
test (same spec+seed ⇒ byte-identical output).

**First acceptance test — `boards/blink.yaml`** (J1, U1 LM7805, C1 100 n `near: U1`,
C2 10 µ, R1 470 Ω, D1 LED; 6 nets, one sheet, two layers):
1. `kfr resolve` resolves every part with no hand-supplied lib_id
2. `kfr synth sch` emits sheets KiCad *loads*
3. `kicad-cli sch export netlist` multiset == spec (0 missing, 0 extra)
4. `sch erc --exit-code-violations` exits 0
5. `kfr route` → `pcb drc` 0 violations, 0 unconnected
6. `kfr roundtrip --to eagle` and back reproduces content() exactly
7. `kfr gate fab` → F-clauses pass, F9* `not_verified` with named reasons,
   `fabrication_ready: false`; granting waivers flips it `true`

## Agent-facing design

**Skills explain, the registry enforces.** Port `skills/kicad-pcb/` pruned of
MotionController specifics; add `skills/kicad-design/` for the new pipeline. Encode
every named failure mode in `checks/registry.yaml` with a **runnable detector** — an
entry with no detector is a bug, it belongs in prose. Integrate via: exit codes and the
gate (primary), a `PostToolUse` hook on `*.kicad_sch|*.kicad_pcb|*.kicad_sym|*.kicad_dru`
running fast structural checks at edit time, a one-page root `AGENTS.md` that *points*
rather than contains, and the resolution report + evidence manifest as the
anti-plausibility device.

**Stated rule:** the agent may not satisfy a clause by editing the clause, the rule set,
the spec's waivers, or the registry. Waivers require `authorized_by` + date and are
human-only.

## Top risks

1. **Symbol resolver** across 223 third-party libraries with `extends`/`alternate`/
   multi-unit/hidden pins — where the schedule will go. Mitigated by the oracle + a
   resolution report that names every rejected candidate.
2. **Synthesized-sheet grammar** — the old emitter was validated on one project's
   output; a synthesizer emits a wider surface.
3. **A* router at scale** — built for hand-grouped readable sheets; 300-net behaviour
   unknown.
4. **Round-trip content preservation** — expect ref renames and mirror-ordering issues;
   content equality will find them, which is the point.
5. **"Correct but unusable"** — placement and partitioning decide whether an engineer
   accepts the sheet. Deliberately outside the correctness path.

## Explicitly descoped / labelled

- **Fusion-native `.f3z` bridge** — cannot be qualified without Fusion. Ship
  `experimental`, gate behind exit 6. The old return tool is fixture-tested only and
  never run on real files; do not describe it as working.
- **Panelization, thermal analysis, assembly DFM** — no verification signal available
  here; `not_verified` clauses only.
- **No second DRC engine** — KiCad's DRC is the authority; Shapely is only for the
  checks DRC does not perform (same-net via/SMD physical spacing, pad *centre*
  termination vs edge-touch, body interference).
- **No claim that DRC-clean implies fabrication-ready** — the gate forbids it structurally.

## Critical files

Extract from `D:\Projects\MotionController_teensy_4.1\`:
`hardware/tools/kicad_schematic_export.py` (sheet grammar + oracle) ·
`hardware/tools/native_geometry.py`, `filled_connectivity.py`,
`connectivity_regressions.py` · `hardware/tools/cad_io.py`, `check_native_drc.py`,
`run_kicad_headless.py` · `hardware/tools/native_schematic.py` (A* router) ·
`hardware/skills/kicad-pcb/SKILL.md` (doctrine seed)

Create first in `D:\Projects\KiCad_Fusion_routing\`:
`src/kicad_fusion/verify/parity.py` (oracle, before anything else) ·
`src/kicad_fusion/libs/symbol_index.py` (highest risk) ·
`src/kicad_fusion/fab/gate.py` (definition of done) ·
`boards/blink.yaml` + `tests/integration/test_vertical_slice.py` (acceptance)
