# Findings

Verified facts that cost real work to establish, each with the command that
re-checks it.  The contract is the same as everywhere else in this repository:
**if a finding here is wrong, the command says so.**  Nothing in this file is a
claim we cannot re-derive in a minute or two.

Numbers are quoted because they were measured, not because they are stable.  A
KiCad upgrade or a new library set can move any of them; that is what the
commands are for.

Set `KFR_KICAD_ROOT` to the pinned install before running anything below.

---

## The sheet grammar moved between KiCad 9 and 10; the shipped templates did not

This one is easy to get backwards, and we did.

`share/kicad/template/**/*.kicad_sch` is byte-identical between the 9.0.7 and
10.0.6 installs — 19 files, no differences.  That looks like proof the sheet
grammar is frozen, and it was taken as such.  It is not: those templates are
stale *assets* shipped unchanged, and the format moved underneath them.

```
kicad-cli sch upgrade <copy-of-a-template>.kicad_sch
  (version 20250114) -> (version 20260306)     335 differing lines
```

Tag vocabulary 56 -> 61.  The five tags present only in the native format are
`body_style`, `do_not_autoplace`, `duplicate_pin_numbers_are_jumpers`,
`in_pos_files`, `show_name`.  **Nothing is removed**, so the native format is a
strict superset — which is why emitting the older one still works.

Decision, on that evidence: emit `(version 20250114)` with `(generator_version
"9.0")`.  Not because the grammar is unchanged, but because KiCad 10 provably
loads it (a 246-byte template sheet netlists at exit 0), the 9-era grammar
already has a proven emitter in `vendor/legacy/` that reached per-sheet parity
on a real 28-sheet board, and the newer format adds only optional metadata.
`sch upgrade` is the sanctioned lossless forward migration for anyone who wants
the native format.

Re-check:

```bash
cp "$KFR_KICAD_ROOT/share/kicad/template/Arduino_Uno/Arduino_Uno.kicad_sch" /tmp/u.kicad_sch
"$KFR_KICAD_ROOT/bin/kicad-cli" sch upgrade /tmp/u.kicad_sch
head -3 /tmp/u.kicad_sch          # version line
```

## There is no Eeschema IPC API before KiCad 11

Worth writing down so nobody spends a day on it again.

- The IPC API covers **only the PCB editor** in KiCad 9 and 10.  The schematic
  editor gains plugin support in KiCad 11.
- The 10.0 branch of `schematic_commands.proto` defines **zero commands**, so
  `kipy`'s schematic wrappers raise `ImportError` against 10.0-era protobufs.
  Regenerating the protos does not help; there is no handler behind them.
- `kipy` (`kicad-python`) is **not bundled** with either install; it is a
  separate package.  Neither bundled Python can `import kipy`.
- Headless mode is also KiCad 11 (`kicad-cli` background server), not 10.

Consequence for us: driving Eeschema to place symbols and report pin positions
is the clean way to eliminate the coordinate-transform problem below, and it is
**not available yet**.  Revisit when KiCad 11 ships.

Sources: [kicad-python schematic docs](https://docs.kicad.org/kicad-python/schematic.html) ·
[IPC API for add-on developers](https://dev-docs.kicad.org/en/apis-and-binding/ipc-api/for-addon-developers/) ·
[KiCad dev list, API status](https://groups.google.com/a/kicad.org/g/devlist/c/3e8OU0FiEHc)

## A pin's landing is its `at`, not the far end of the pin

Calibrating the lib-space -> sheet transform against all 19 template schematics,
using wire endpoints as the oracle for where pins must have landed: the two
hypotheses that put the landing at `at + length * direction` explain **0 of 739**
pins that KiCad's own netlist says are connected.  That question is settled.

## The lib-space -> sheet transform is NOT yet settled, and endpoint-matching cannot settle it

The pin at lib `(px, py)` appears on the sheet at `(X + px, Y - py)` -- standard
KiCad, sheet y inverted -- but this has **not** been proven, and three attempts
to prove it by fitting against real sheets all failed as *instruments*, not as
hypotheses:

| Measurement | Result |
|---|---|
| All 825 template pin landings | 616 fit `Y - py`, 592 fit `Y + py` -- a 3% margin, useless |
| Discriminating subset (`py != 0`) | 36 vs 12, with 452 matching **both** and 181 matching neither |
| Against netlist truth (739 connected / 86 not) | both signs "explain" **all 86** pins KiCad says are *not* connected |

A hypothesis that accounts for pins which are provably unconnected is not
measuring anything.  Template sheets are dense and symmetric: on a 2.54 mm grid
a coincidental hit is common, so a match is not evidence.  Fitting against those
files is the wrong method -- and it is the trap the source project's
`calibrate_transform` fell into, whose own docstring records that it fitted
against a mirrored oracle and picked a candidate that put 8 nodes on the wrong
nets.

**The method that will settle it** is a purpose-built fixture, not statistics:
one symbol at a known origin, one wire to one known pin, evaluated by
`kicad-cli sch export netlist`.  Two trials, no coincidence, and the verdict
comes from KiCad rather than from us.

**Doctrine to adopt while doing it**, from the sibling BGA work below: the router
there passes `terminal_centres=True`, which completes *both* ends of a route to
real terminal centres and **rejects the whole route if it cannot** -- "rather
than leaving a visually near hit".  A wire that misses its pin by a hair is the
same class of failure, and the netlist oracle is what catches it.

Re-check the calibration with the four-hypothesis script described above; the
numbers here are reproducible from `share/kicad/template/**/*.kicad_sch` plus
`kicad-cli sch export netlist --format kicadxml`.

## The ERC surface

- `kicad-cli sch erc --exit-code-violations --format json` exits **5** when
  violations exist, matching our `EXIT_FINDINGS`.
- JSON shape: top level `$schema, coordinate_units, date, ignored_checks,
  included_severities, kicad_version, sheets, source`.  Violations live under
  **`sheets[].violations[]`**, each `{description, items[{description,pos,uuid}],
  severity, type}`.  There is no top-level `violations` array.
- KiCad's **own** shipped template produces 26 ERC violations, the first being
  `power_pin_not_driven` ("Input Power pin not driven by any Output Power pins").
  Independent confirmation that a supply net driven only by passives needs an
  explicit `PWR_FLAG`.

## Corpus measurements, so they need not be re-derived

Against the pinned 10.0.6 libraries.  These are what the resolver's tests assert.

| Quantity | Value |
|---|---|
| Symbol libraries / top-level symbols | 223 / 23,892 |
| Symbols declaring pins of their own | 10,559 |
| Symbols resolving to >=1 pin once `extends` is followed | 22,857 |
| Libraries using `extends` / `extends` symbols | 170 / 13,293 |
| Symbols with 0 pins despite `extends` (legitimate) | 753 |
| Libraries using `alternate` pin names / libraries with unit >= 2 | 48 / 63 |
| Largest unit count / symbols with a gap in unit numbering | 27 / **0** |
| `power_in` pins / of which hidden | 111,673 / **0** |

The 0 hidden `power_in` pins **corrects `docs/plan.md`**, which names that as a
live hazard.  The mechanism (a hidden supply pin silently merging a net) is real
KiCad behaviour, but it does not occur in the stock libraries.  The guard stays as
cheap insurance against an imported library, not as a load-bearing mitigation.

`ir/sexpr.py` parses all 223 libraries with zero failures in ~21 s.

## The BGA escape work in the sibling projects (independently verified)

Two repositories, deliberately kept apart:

- `MotionController_teensy_4.1/hardware/tools/` holds the **solver**:
  `route_supply_fanouts.py` (the `Router`, exact Shapely clearance checks) and
  `grid_multilayer_routes.py` (the multilayer A\* that drives it, ~280 lines).
- `wagniusMotion` holds the **application**:
  `hardware/internal/di16do8-c9-bga-fanout-2026-10-11/`, with per-ball audits,
  hash-bound snapshots, an immutable CAD bundle, and board-independent doctrine
  at `hardware/skills/bga-fanout/` (SKILL.md + a staged escape strategy).

Result on a real 6-layer board (196-ball RT1062, 0.8 mm pitch, rules untouched):
109 used signals to exterior vias, 23 spares to vias plus exposed test pads,
57 supply/ground/clock through local circuits, 7 manufacturer no-connects left
disconnected — **zero failed balls in the per-ball audit**.

Independently checked here, against `routed-final.brd` rather than the report:
23 `MCU_SPARE_*` signals present; **132 of 132** signal and spare rows have a
listed endpoint that exists as real copper in that signal; all 7 no-connects have
no signal at all.  The audit is a faithful description of that board.

**Reading hazard, learned the hard way:** `checked/native-check.kicad_pcb` is
bound by its `source.json` to `fanout-01.brd` — a *stage-one* artifact — while
`ball-audit.csv` describes the *final* `routed-final.brd`.  Only the `source.json`
says which stage a file belongs to.  Comparing the two produced a total mismatch
that was entirely an instrument error.  The stages are separately hash-bound, so
the evidence is auditable; the directory name just does not tell you the stage.

**Why it is trustworthy** — the discipline, not the numbers: acceptance is
per-ball *connected-component* access rather than aggregate counts (a same-net
via elsewhere in the file proves nothing); staged checkpoints each with their own
source hashes; the grid proposes and exact geometry disposes, with every rejected
route carrying a named reason; and honest limits (the USB pair has escapes but no
coupled differential routing, impedance or skew; supply current, EMC and powered
operation unqualified).

**Reusable ideas, in the order they matter to us:**

1. `terminal_centres` — never accept a near hit; reject the candidate.  Directly
   applicable to the transform problem above.
2. Grid search with exact-geometry acceptance.  A cheap search is fine *provided*
   the accept step is exact and rejects rather than trims.
3. Via walls: minimum via-to-via clearance alone can block every layer.  A
   straight channel between equal round vias needs centre spacing of at least
   `via diameter + trace width + 2 x clearance` plus margin — minimum clearance is
   not routability.
4. Freeze borrowed code by hash instead of importing another agent's live files.
   `routing_adapter/provenance.json` records exactly that.
5. Soft obstacles priced rather than blocking, and bounded searches that record
   `expanded_nodes`, elapsed time and an explicit failure reason.

### Provenance for reuse

Both solver files are candidates for `synth/` (Phase 6, BGA escape).  If either is
taken, `AGENTS.md` requires a provenance row, and the sibling repository already
records the hashes, so they are checkable:

| Source | sha256 |
|---|---|
| `hardware/tools/grid_multilayer_routes.py` | `96fb15a333781f14902f557de89cb8b16e643412ad1e43314ffca308eb6025bb` |
| `hardware/tools/route_supply_fanouts.py` | `b190c1cc99d602eda95577cd20c4e1ff510e7ce5b288b0692aa638946be158de` |
