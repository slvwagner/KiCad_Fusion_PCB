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

## A 196-ball fanout: the land's body belongs on the outside of the ring

The first board that is not a toy.  `boards/rt1062/rt1062.yaml` brings every ball of an
NXP MIMXRT1062DVJ6B (196 pins, eleven units) out to its own test land, the lands on a
ring around the part.  `kfr synth sch` on it: **KiCad's netlister agrees with the spec on
all 392 terminals**, and 196 of 196 nets route.  Getting there cost three bugs, one of
which took a measurement to tell apart from congestion.

### The rotation of a ring land is the opposite of the obvious one

Symptom: 16 of 196 nets came back unroutable, every one of them failing from a hub pin
on the part's **right and bottom** edges, and every failure reported as coming from the
*escape cell* of the hub pin -- the far end of its launch -- rather than from the land.

Every one of those 16 nets **routed perfectly well on its own**.  That is the whole
diagnosis: congestion and geometry are indistinguishable from the router's message, so
the experiment that separates them is to route the failing net alone and see whether it
still fails.

With the failure reproduced at the moment it happens (`wire.route` over the first
127 nets only, then read the occupancy back), the corridor was clear except for five
cells:

    nets occupying the straight corridor (x 288..332, y 155 +-1):
       GPIO_SD_B1_04   3 cells  e.g. [(326, 154), (326, 155), (326, 156)]
       ... 16 more, one column each, marching 311..326 ...
       VSS_G7         25 cells  e.g. [(288, 155), (289, 155), ...]
    blocked (part bodies) on the corridor: [(327,155) .. (331,155)]

The marching column is **harmless** -- those are wires crossing the corridor, and a
crossing is legal in KiCad.  The five blocked cells are not: they are the **land's own
body**, sitting between its pin and the part.  `x = 332` is the land's pin, so its body
covered `327..332`, walling off the last five cells of the only approach, and the land's
own launch path ran out the far side.

Why.  A pin's lead leaves in the direction **away from its body**, so `OUTWARD[angle]` is
the way out of the symbol.  The ring code chose each land's rotation from the direction
its wire should leave in -- outward, away from the part -- which puts the body **inward**,
on top of the corridor its own wire has to arrive by.  Turning the land the other way
round (the lead points back *toward* the part, the body sits outward) makes every wire a
straight run to a free corridor.  All 196 route.

    -            angle = 270 if px < 0 else 90      (right column, left column)
    -            angle = 180 if py < 0 else 0       (top row, bottom row)
    +            angle = 270 if px > 0 else 90
    +            angle = 180 if py > 0 else 0

**Generalisation.** The land is not special; this is the ordinary "which way is out"
error, and it is invisible because the sheet still loads, still netlists, and still
routes *most* nets.  A ring layout that puts bodies inward is the same mistake as a
decoupling cap drawn with its body over the wire, and the router's refusal to route is
the only symptom either way.

### Merging units must also un-hide the pins it draws

A library hides the balls it expects to be wired by convention rather than drawn: the
RT1062 hides **31 of its 32 ground balls**.  `merge_units` repositions pins but used to
copy every child of the source pin node, `(hide yes)` included.  ERC then reported, for
each of them, `ground_pin_not_ground` -- and the report said `Hidden pin N5`, which is
how the flag was found.

Taking the flag off is not cosmetic.  A hidden pin is one KiCad connects **by name**,
not by the wire the sheet draws to it -- which is exactly the silent-net-merge hazard
`docs/plan.md` warns about, except that the pinned stock libraries contain none of them
and this project library contains 31.  The name and number `(hide yes)` inside the pin's
`(effects ...)` are stripped with it: a fanout whose pin numbers are invisible is a
fanout nobody can check by eye.

Measured after the change, same run otherwise: the ERC item text goes from
`Symbol U1 Hidden pin N5 [VSS, Power output, Line]` to `Symbol U1 Pin N5 [VSS, Power
output, Line]`, and the warning count is unchanged -- see below for what it really was.

### Nets are grouped by pin name, because 196 balls are 164 nodes

The symbol declares 196 balls under **164 distinct names**.  Every duplicate is a supply
or ground ball: 19 `VSS`, 9 `VDD_SOC_IN`, 3 `NVCC_GPIO`, and five pairs.  Those balls are
one node inside the package, so a fanout that gives each its own net is asserting a
topology the part cannot have.

Two measurements settled how to write the grouped net list:

- **KiCad's ground rule matches a name pattern, and `VSS` is not in it.**  Renaming one
  offending net from `VSS_N5` to `GND` removed exactly that one warning; renaming it to
  `VSS` did not.  So `GND` is the name, not the ball's own function name.
- The names it *does* accept include `DCDC_GND`, which is left alone and is accepted.

The placer then has to pair each of a net's lands with one of that net's balls.  It does
so **in the order both were declared**, which is free: the spec numbers its lands in the
symbol's own pin order, so pairing in that order puts every land radially outward from
the ball it serves and the wires stay straight.  Which ball serves which land is
otherwise a free choice -- ground being ground.

`boards/rt1062/make_spec.py` writes the spec from the symbol, which is the only way a
196-land list should exist.  It was not in the repository before; the file header used to
point at a `README.md` that did not exist.

### Open, and for a human: `power_out` on a ground ball

The RT1062's library types **every one of its 48 supply balls `power_out`**, hidden, and
the extraction is faithful -- the source blob hashes the same at both the recorded
commit and the sibling's current HEAD.

With the ground balls honestly on one net, ERC reports **31 `pin_to_pin` violations** --
62 items, since KiCad names both pins of each and each is a place a reader has to look:
"Pins of type Power output and Power output are connected".  The per-ball alternative
reports **19 `ground_pin_not_ground` warnings** instead.  No net name satisfies both,
because the two rules are about the same mis-typing from opposite ends: a ground ball is
not a power *output* -- a chip consumes its ground, it does not drive it, and KiCad's own
stock libraries type a chip's supply pins `power_in`.

**The board is built grouped**, because grouping states a truth and the per-ball split
states a falsehood.  Re-typing the part's supply balls to `passive` would clear all 31
violations and is a one-line change to a board file -- and it is deliberately **not**
made here.  Editing the thing under test until the check goes green is what `AGENTS.md`
forbids, and whether this part's supply balls should be `passive`, `power_in`, or left
alone is a decision about the vendor's library that a human makes.  The finding is
recorded so the decision is made rather than inherited.

`tests/test_fanout_slice.py` pins the whole ERC surface for exactly this reason: not
"ERC is clean", which it is not and would be a lie, but the exact set of findings, so the
board can drift neither into more (a regression) nor into fewer without somebody
noticing and saying so.

**There is a precedent, and it went the same way.**  The sibling checkout's accepted MCU
page reaches the same 164 by collapsing the duplicate balls *in the symbol* rather than
in the net list -- "164 logical pins representing all 196 physical balls, including 42
separately identified, unconnected pins" -- and shipped with **119 ERC findings against
135 in its baseline**, recording that "rules were not disabled to obtain a pass".  Two
independent routes to the same node count, and the same refusal to make the count
clean by editing something.  Which of the two mechanisms is better is an open question:
theirs changes the part, ours changes only the drawing.

### The emitted project carries the libraries it names

`lib_symbol_issues`: "The current configuration does not include the symbol library
'rt1062'".  The sheet embeds every symbol it draws, so it loads, netlists and
ERC-checks with no library present -- but a project that names a library it does not
hold is a project nobody can edit, and KiCad says so.  `write_project` now copies each
`libs:` entry into the output directory and writes the `sym-lib-table` that registers
its nickname under `${KIPRJMOD}`.

That turns one warning into another, and the second is the more honest of the two:
`lib_symbol_mismatch` -- "Symbol 'NXP_MIMXRT1062DVJ6B' doesn't match copy in library
'rt1062'".  It is true.  The sheet draws the part **redrawn**, one unit instead of
eleven, so the embedded copy genuinely differs from the library's.  A reader who wants
the vendor's eleven-unit original is told where it is, and is told that updating the
symbol from it would replace the merged drawing.

### The routing no longer depends on the order the spec lists its nets in

The 16 failures were *caused* by greedy order, so the obvious next move was to make the
order better -- the sibling's PCB fanout doctrine says exactly that ("route difficult
ports before easier interconnects; a greedy rejoin pass closed previously available
corridors").  Before building it, the premise was measured: the same 164 nets were routed
under eleven orders -- as listed, reversed, alphabetical, widest-span-first,
narrowest-span-first, most-terminals-first, and five shuffled seeds.

    as the spec lists them     routed= 164 unrouted=  0
    reversed                   routed= 164 unrouted=  0
    shuffled (seed 0..4)       routed= 164 unrouted=  0     (all five)

**Every order routes all 164.**  The rotation fix did not merely rescue 16 nets; it left
the annulus with enough slack that no greedy order can close a corridor, and the result
is a property of the design rather than of the file's line order.  So the reordering pass
is **not built**: it would be machinery with no demonstrated need, guarding a dependency
that measurement says is not there.

That is worth stating as a pattern, because the tempting inference was the wrong one.
"Sixteen nets failed, so improve the order" reads as a diagnosis and is only a symptom --
the same symptom a land's own body in the corridor produces.  `tests/test_fanout_slice.py`
now asks the question on purpose, by rebuilding the board with the net order reversed and
requiring the same routed count, so the answer cannot quietly change back.

### What the drawing is, and what it is not

A2 sheet; 197 parts; 164 nets; 658 wires; 196 labels; 197 embedded symbols.  196 lands
on the ring, one per ball, each wired to the ball it serves.  Deterministic: same spec
and libraries, same bytes.

**Reading it, after reading it wrong the first time.**  The first drawing was a smear,
and the first explanation offered for that was a guess: that 196 named lands cannot fit
at any legible pitch on any sheet, so nothing could be done.  Both halves of that were
wrong, and the second half was wrong in the direction that costs work -- it argued for
stopping.

What settled it was building the measurement instead of arguing about it.
`verify/legibility.py` reads the **emitted sheet**, not the model that produced it, so it
cannot drift from what KiCad is handed: it turns every drawn string into a rectangle from
its own anchor, justification, rotation and font size, and counts how many strings lie
across another.

    string(s) drawn              first drawing      after the fix
    label + reference + value    551 of 558         552 of 558
    label + reference            332 of 361         333 of 361
    label only                    88 of 164           0 of 164

**Every one of the 88 was in a row, none in a column.**  A ring puts 49 lands along each
edge at the part's own 2.54 mm pin pitch.  On the left and right the lands are spread
*across* the direction their names run, and 1.27 mm of text height against a 2.54 mm gap
is clear.  On the top and bottom they are spread *along* it, and 13 mm of text against
2.54 mm is not.  The fix is the sibling doctrine's own rule -- "use 90-degree
counterclockwise text where vertical space makes it more readable than a horizontal
label" -- applied as one rule: **write a name along its own wire, and never past
upright**, so a vertical wire gives 90 and a horizontal one gives 0.  Turning it the
other way instead, to point away from the part like the land itself, reads right-to-left
on the left-hand column.

Verified by plot rather than assumed, because that same doc says to confirm the visible
counterclockwise direction after the CAD-to-screen conversion, and it is easy to get
backwards.  The plotted rows read bottom-to-top, in their own columns.

**The widths are an estimate, and the module says so in its own report.**  Measuring
glyphs would mean shipping KiCad's stroke font, so a string's width is a fixed advance
per character, and the value is not ours: two sibling preview tools use 0.70 and 0.72 of
the font size, and the larger is taken because a width that is too small under-reports
collisions.  Where the text *is* is read rather than estimated.  One correction is worth
recording, because the guess had been load-bearing: a fifteen-character name is about
**13 mm**, not the 19 mm guessed above -- and the guess is what the "cannot be made
legible" conclusion was built on.

The detector is not vacuous on a tidy board either: on `boards/blink.yaml` it reports 6
of 20 strings overlapping, and reading the boxes shows a net label lying across a
capacitor's value text and a `#FLG` reference across its own label.  Small, real, and
invisible to everything else in the pipeline.

**What is left is the fields, and they are the open question.**  With the names clear,
the remaining overlaps are the lands' own `Reference` and `Value` text, which the emitter
centres below each symbol and which is still written horizontally: measured alone, 98 of
197 references overlap -- again exactly the two rows.  The value is the same `TestPoint`
on all 196 and carries nothing; the net label cannot be dropped, because KiCad would
auto-name the net and parity would fail.  Which of the three survives, and whether a
land's fields should turn with it, is a presentation decision of the same shape as the
pin typing above -- one a human makes, not one the pipeline makes quietly.  The
measurement now exists to price it: `legibility.measure` takes the set of kinds to draw.

**It is reported and never a clause.**  `kfr synth sch` prints the line and writes
`legibility.json`; nothing about it can change an exit code.  A crowded sheet is a sheet
nobody can check by eye, which is a weaker complaint than a wrong design, and
`docs/plan.md` puts readability outside the correctness path deliberately.  It is not
silent any more, though, and that was the actual defect: a named failure mode with no
detector at all.

Two options remain untried, and are now priced rather than argued: spreading the lands
along the ring at 5.08 mm (L-shaped wires instead of straight ones, which halves the
field overlap and would reintroduce the bend-collision problem the straight radial
layout was chosen to avoid), and giving 196 lands sheets of their own (a hierarchy, which
is Phase 6).

---

## A git worktree does not carry the toolchain, because the toolchain is gitignored

`git worktree add` checks out **tracked** files only. A gitignored dependency directory -- the
`sys.path` fallback holding `shapely`/`numpy`/`pymupdf`, a venv, a vendored solver -- is simply
absent, so the pipeline the docs describe is unavailable in the worktree even though the branch
is identical. Measured twice in one session: one agent correctly reported the routing pipeline
unavailable and stopped rather than faking progress; a second solved it by copying the untracked
directory in itself.

Copy the toolchain into the worktree, or point `PYTHONPATH` and the interpreter at the live
tree's copy, which is read-only use. Do the same for any solver a build chain imports.

Re-check:

```bash
git worktree add /tmp/wt HEAD
ls /tmp/wt/<path-to-gitignored-deps>     # absent
```

## EAGLE writes SMD lands as `<smd>`, not `<pad>`

An EAGLE reader that collects package lands with `package.iter("pad")` finds **nothing** on a
board of SMD parts, because those lands are `<smd>` elements. Through-hole boards hide the bug,
since their packages really do use `<pad>`. The symptom is not an error but a silent zero: every
pad lookup returns nothing.

Measured on the bank-1 fixture: `iter("pad")` alone resolved **0 of 8** open pads; adding
`iter("smd")` resolved **8 of 8** and then reproduced the board's own copper count exactly
(550 lines, 113 vias), which is what proved the parse was finally right.

Re-check:

```bash
python -c "import xml.etree.ElementTree as ET; r=ET.parse('<board>.brd').getroot(); \
print('pad', len(list(r.iter('pad'))), 'smd', len(list(r.iter('smd'))))"
```

## A model-injection marker in an expression position blanks the whole page

A generated review page whose template reads `const D=<marker>{...default...}` renders **empty**
after substitution. The replacement leaves two adjacent objects, the script dies with a syntax
error, and the DOM still looks structurally correct -- headings present, every panel empty. The
console reports one exception whose message is **blank**, which is the only clue it gives.

Make the marker a whole line, replaced by a complete statement, so the injection point can never
be a partial expression. A generated page that shows a title and no panels is this bug, and it is
the reason the review page is asserted by element count rather than by eye.

Re-check: open the page, assert an expected element count, and treat any exception as failure --
including one with no message.

## A capped unconnected report is not a total, and it reorders

The native DRC `unconnected_items` list is **capped**, and it reorders when any connection
changes. A count that sits at exactly 499 before and after a real reconnection is the cap
showing, not an unchanged design, so it is unusable as a per-net delta.

Use an independent measure for per-net progress: filled-connectivity group counts. Routing the
DI16DO8 BiSS termination took `BISS_DATA_P` and `BISS_DATA_N` from 3 groups to 2 each, while the
capped native count stayed at 499 and the DRC violation count stayed at 412.

Re-check: perform the join and compare group counts, not the capped list length.

## A predicate that can never return true is a bug in the check

A negative result is only evidence if the instrument can say yes. Measured in a sibling
workstream, on the same board: a component-move legality gate judged a **zero-displacement** move
illegal -- a move of (0, 0) changes nothing, so it cannot be -- and a maze router failed to
return a path for its own trivially routable control net. Every "no legal move" and
`no_grid_path` verdict those two had produced was worthless until they were fixed, and the
conclusions drawn from them had to be withdrawn.

Put a positive control through every feasibility predicate -- a case you know is good -- and
report what it returned, before trusting any zero. See
`skills/kicad-pcb/references/verification-evidence-discipline.md`.

Re-check: run the predicate against a known-good case and require a positive.

## `subprocess(text=True)` decodes with the platform locale

Capturing a diff with `subprocess.run(..., text=True)` decodes using the platform's **locale**
encoding, not UTF-8. On Windows that is cp1252, so em-dashes and arrows in a document come back
mangled; writing the rebuilt patch back as UTF-8 changes those bytes, the context no longer
matches, and `git apply` fails with a bare `patch does not apply` and no hint why.

Handle patch data as **bytes** end to end. The corruption is invisible until the apply, and it
cost three attempts to find.

Re-check: rebuild a patch containing a non-ASCII line and apply it.
