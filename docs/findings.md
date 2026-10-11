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

## The lib-space -> sheet transform: settled by fixture

A pin at lib `(px, py)` lands on the sheet at **`(X + px, Y - py)`**, taken at the
pin's own `at` coordinate — sheet y inverted, as expected.  This is now **proven**,
not fitted.

Before the fixture existed, three attempts to settle it by fitting against real
sheets failed as *instruments* rather than as hypotheses, which is why the fixture
was necessary at all:

| Measurement | Result |
|---|---|
| All 825 template pin landings | 616 fit `Y - py`, 592 fit `Y + py` -- a 3% margin, useless |
| Discriminating subset (`py != 0`) | 36 vs 12, with 452 matching **both** and 181 matching neither |
| Against netlist truth (739 connected / 86 not) | both signs "explain" **all 86** pins KiCad says are *not* connected |

A hypothesis that accounts for pins which are provably unconnected is not
measuring anything.  Template sheets are dense and symmetric: on a 2.54 mm grid a
coincidental hit is common, so a match is not evidence.

**The fixture that settled it:** two `Device:R` at known grid-aligned origins, one
wire per net laid at the landing each hypothesis predicts, a label on each wire,
judged by `kicad-cli sch export netlist`.  Four candidates, one run:

| Hypothesis | Netlist result |
|---|---|
| `Y - py`, wire at the pin's `at` | `/A = [R1.1, R2.1]` -- **correct** |
| `Y + py`, wire at the pin's `at` | `/A = [R1.2, R2.2]` -- mirrored pin |
| `Y - py`, wire at the pin's far end | nothing connected |
| `Y + py`, wire at the pin's far end | nothing connected |

There is nothing else in the file to produce an accidental hit, so one candidate
wins for the right reason.  The clean seed — grid-aligned, both nets wired — is a
4,709-byte hand-written sheet that loads at exit 0, reproduces its intended
connectivity exactly, and passes ERC with **zero violations**.

**Doctrine worth keeping**, from the sibling BGA work below: its router passes
`terminal_centres=True`, which completes *both* ends of a route to real terminal
centres and **rejects the whole route if it cannot** — "rather than leaving a
visually near hit".  A wire that misses its pin by a hair is the same class of
failure, and the netlist oracle is what catches it.

### Four things the fixture also proved, which it was not built for

1. **A sheet we wrote loads in KiCad 10.**  Until now only KiCad's own shipped
   sheets had been proven to load; ours had never been submitted.
2. **A 10-grammar library symbol embeds cleanly inside a `20250114` sheet.**  With
   `Device:R` as-is, `show_name`, `do_not_autoplace`, `in_pos_files` and
   `duplicate_pin_numbers_are_jumpers` all load.  Note what this does and does not
   license: it shows KiCad 10 is *lenient*, not that those tags belong in a
   `20250114` sheet.  The emitter drops the ones no KiCad-authored sheet has
   anyway — see "which library tags a sheet will take" below.
3. **A local label `A` netlists as the net `/A`** — with a leading slash.  The spec
   says `VIN`; the netlist says `/VIN`.  Parity must account for that leading slash or
   every net mismatches.  (The source project's `kicad_node_norm` does the same for
   the same reason.)  The emitter prefixes the spec's net names with `/` rather than
   stripping the slash off KiCad's: a single-sheet design has exactly one sheet path,
   so the prefix is exact, while stripping could hide a genuine cross-sheet collision.
4. **ERC enforces the connection grid.**  Placing an origin at 100 mm produced
   `endpoint_off_grid` warnings, because 100 is not a multiple of 1.27.  This is the
   quantize requirement stated by KiCad itself.

One emitter detail the fixture exposed: `101.6 - 3.81` emits as `97.78999999999999`.
KiCad tolerates it, but coordinates should be rounded before writing — the vendored
exporter's `mm()` did exactly that for the same reason.

## A unit's body styles are all part of that unit, and losing one loses pins

Found late, and only because a supply flag needed a one-pin symbol.  This is the
sharpest of the resolver's traps so far, because nothing about it looks wrong.

A symbol's sub-symbols are named `<Name>_<unit>_<style>`.  Unit 0 is the part common to
every unit; units 1..N are the individual units.  The **style** is the part that was
being dropped: `_<unit>_0` holds what is common to every drawing of that unit, `_1`
the default drawing, `_2` the De Morgan alternate.  Keying units by the unit index
alone keeps whichever style came last, and style 1 comes after style 0.

`power:PWR_FLAG` is exactly that shape — its single pin is in `PWR_FLAG_0_0`, its
arrow is in `PWR_FLAG_0_1` — so it resolved to **zero pins**.  A symbol with no pins
resolves, netlists, and passes every check that does not involve its pins.

Scale of the damage, measured over the pinned libraries:

| | Before | After |
|---|---|---|
| Symbols resolving with **no pins at all** | **1,035** of 23,892 | **40** of 23,892 |
| Unit indices carrying more than one style | 1,788 | — |
| Symbols where any unit has >1 style | 1,444 | — |
| Pins appearing in two styles of the same unit | **0** | — |

The last row is what makes keeping all of them safe: no pin number ever occurs in two
styles of one unit, so nothing is double-counted by keeping the whole set.

The remaining 40 are legitimate — `Graphic:Logo_*`, `Auxiliary_Items:MountingScrew`,
`Auxiliary_Items:Jumper_Shunt`.  Both guards are now in
`tests/test_grammar_corpus.py`: the pinless count is bounded and named, and for every
non-inheriting symbol the number of unit sub-symbols the index returns is compared
against the number the library declares.

Re-check: `tests/test_grammar_corpus.py::SymbolResolverCorpusTest`, or rerun the
measurement in the corpus table below.

## A supply net with nothing to drive it fails ERC, and the netlist cannot say so

Measured by running the pipeline, not predicted from documentation.  The first
`kfr synth sch boards/blink.yaml` passed netlist parity with **zero** differences and
then failed ERC with two `power_pin_not_driven` errors:

```
error: power_pin_not_driven: Input Power pin not driven by any Output Power pins
   item: Symbol U1 Pin 1 [VI, Power input, Line]
error: power_pin_not_driven: Input Power pin not driven by any Output Power pins
   item: Symbol U1 Pin 2 [GND, Power input, Line]
```

Exactly the hazard `docs/plan.md` predicted, and it is worth stating why netlist
parity could not have caught it: a `power_in` pin with nothing driving it is connected
*precisely as specified*.  The netlist is right.  The design is wrong.

The rule the pipeline implements, driven by the spec's own `supply: true`:

- A net the spec calls a supply and that carries **no `power_out` pin** gets a
  `power:PWR_FLAG`.  For `blink` that is `VIN` and `GND`.
- A net that already carries a `power_out` gets nothing.  `+5V` is driven by the
  regulator's `VO`, so it must **not** be flagged — and this is asserted, in both
  directions, by `test_the_flags_are_only_where_nothing_else_drives_the_net`.
- Whether a net is driven is read off the pins actually on it, never inferred from
  its name.

One consequence worth knowing: **KiCad omits virtual symbols from the netlist**.  A
`#FLG` reference has no land and does not appear in `sch export netlist`, so the two
flags drive the nets electrically while the netlist stays exactly the 13 terminals
the spec names.  The parity expectation therefore needs no allowance for them — which
is why this is a fix to the design and not a weakening of the oracle.

## Which library tags a sheet will take

The libraries are `(version 20251024)`; the sheets we emit are `(version 20250114)`.
Embedding a library symbol means re-serializing it into the older dialect, so the
question "which tags may appear?" is a measurement, not an opinion.

Counting every tag under `lib_symbols` across the 19 shipped template sheets, against
every tag in the 223 pinned libraries:

| Corpus | Distinct tags | Tags absent from the other |
|---|---|---|
| Template sheets (`lib_symbols` and below) | 36 | 1: `do_not_autoplace` |
| Pinned libraries (whole files) | 53 | 17, incl. `in_pos_files`, `duplicate_pin_numbers_are_jumpers`, `show_name`, `body_styles` |

Four of the library-only tags are dropped by `emit/kicad_sch.py`:
`in_pos_files`, `duplicate_pin_numbers_are_jumpers`, `show_name`, `body_styles`.  The
rest are kept, including `do_not_autoplace` and the font modifiers — inventing a drop
rule for tags that do appear in real `20250114` files would be guessing, and the
whole point of measuring was to avoid that.

That the drop list is *necessary* is not established: KiCad 10 accepted all four when
the emitter was still letting them through, and the slice passed.  It is applied
anyway because leniency is not a contract — a reader that implements `20250114`
properly would reject them, and emitting the older dialect is the whole reason this
is portable.  `test_the_embedded_symbols_carry_no_ten_dialect_tag` keeps it honest.

A related emitter bug the same tests caught: the strip pass filtered *children*, so
the top-level `in_pos_files` sailed straight through while the module docstring
claimed it was dropped.  The code now has its own top-level guard; this is exactly the
class of thing a test asserting "the docstring is true" is for.

## The acceptance slice

`kfr synth sch boards/blink.yaml` — six parts identified by MPN and **no `symbol:`
line anywhere in the spec** — runs end to end:

```
spec       blink  8 part(s), 4 net(s), 13 terminal(s)
synth      38 wire(s), 4 label(s), 8 embedded symbol(s)
parity     KiCad netlists exactly the 13 terminal(s) the spec names
erc        ERC clean: no violations
```

exit 0.  Regenerating produces byte-identical output.  All five clauses are asserted
in `tests/test_vertical_slice.py`, including the two that only KiCad can answer (its
netlist multiset and its ERC exit code) and the one that stops the first clause from
being true by construction (`selectors_of(component) == ['mpn']`).

Two decisions in the emitter that the slice depends on:

- **Every net is routed, and a net that cannot be routed is *named* instead.**  KiCad
  merges same-named labels on a sheet, so one labelled stub per pin is a complete
  connection that cannot be got geometrically wrong.  The router is the primary path;
  the labelled stub is the fallback, per net.  That ordering is what makes a routing
  bug able to produce an ugly sheet but not a silently disconnected one.
- **`synth/connect.py` reads back its own drawing** and refuses two nets that share a
  point where a wire ends.  Crossing is harmless; overlap is a short.

### Reading the sheet, not just the netlist

Parity and ERC were both clean while the sheet was still unreadable, which is the trap
in judging a drawing by its netlist.  The way to see it is to plot it:

```bash
kicad-cli sch export svg -o build/blink/svg build/blink/blink.kicad_sch
kicad-cli sch export pdf -o build/blink/pdf/blink.pdf build/blink/blink.kicad_sch
```

Three faults, in the order they mattered, each found by looking rather than by
reasoning:

1. **Text over the neighbouring part.**  At 25.4 mm pitch, a part's Reference and Value
   ran into the part in the next column and every pin's label landed on its neighbour's.
   A cell has to hold the symbol *and* the text around it, and text sets the size: a
   part with two pins still prints two fields and a name on each stub.  Cell is now
   50.8 x 38.1 mm.
2. **One row of columns and a 70%-empty page.**  The layout now runs across the paper and
   wraps, and reports its capacity, so the refusal to fit can be argued with.
3. **Everything crammed top-left with the two `#FLG`s holding the first cells** — because
   `'#'` sorts below every letter.  Annotation symbols are laid out last now.

And one invisible one: parts were ordered **alphabetically**, so the parts that actually
connect were scattered.  Ordering by connectivity — each part next to whichever placed
part it shares the most nets with, ties broken by name — costs nothing and is what makes
the wires short enough to read.  It cannot affect correctness, because nothing in
placement is an input to connectivity.

The router is ported from the sibling project's `native_schematic.py`
(`sha256 a547d7387d3f2f5f`), with four deliberate departures — see
`vendor/PROVENANCE.md`.  Two of those four exist because the faithful copy produced
sheets that KiCad rejected, and it is worth recording how:

| What the port did | What KiCad said |
|---|---|
| Seeded the routing tree with *every* pin's launch, so no search ever ran | 10 nodes missing, 10 extra — the second version of this same bug |
| Left searched-path interiors out of the occupancy map | `two nets meet at (20, 44)` — a real short, caught before emission |
| Split trees only at the first pin's launch | 10 nodes missing — the first version |
| Counted every bend and pin as a junction | 36 junctions on a four-net sheet; ERC flagged the dangling stubs |
| Let a pin's launch stand as a dead-end spur | `unconnected_wire_endpoint: Vertical Wire, length 0.0381 mm` |

Every one of those was caught by KiCad's netlist or ERC, not by inspection — which is
the argument for building the oracle before building the thing it judges.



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
| Symbols resolving to >=1 pin once `extends` is followed | 23,852 |
| Symbols resolving to **no** pins (logos, screws, shunts) | 40 |
| Libraries using `extends` / `extends` symbols | 170 / 13,293 |
| Symbols where a unit carries more than one body style | 1,444 |
| Pins appearing in two styles of one unit | **0** |
| Libraries using `alternate` pin names / libraries with unit >= 2 | 48 / 62 |
| Largest unit index / symbols with a gap in unit numbering | 27 / **0** |
| `power_in` pins / of which hidden | 150,324 / **0** |

The `power_in` count moved from 111,673 to 150,324 when the body-style bug was fixed —
it was undercounting for the same reason the pinless symbols were pinless.  Any
earlier figure of ours for that row is a pre-fix number.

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
