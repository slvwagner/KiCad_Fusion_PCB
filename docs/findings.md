# Findings

Verified facts that cost real work to establish, each with the command that
re-checks it.  The contract is the same as everywhere else in this repository:
**if a finding here is wrong, the command says so.**  Nothing in this file is a
claim we cannot re-derive in a minute or two.

Numbers are quoted because they were measured, not because they are stable.  A
KiCad upgrade or a new library set can move any of them; that is what the
commands are for.

Set `KFR_KICAD_ROOT` to the pinned install before running anything below.

Schematic-to-PCB review work has a separate, executable-evidence handoff:
[schematic/PCB review findings](schematic-pcb-review-findings.md). It covers
power-symbol consistency, refill net membership, footprint cutouts, 3D transforms,
review behavior and the unresolved Fusion/hardware qualification boundaries.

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

## Multi-layer escape: the discipline, not the numbers

A part too dense to escape on one layer needs a solver, and what is worth copying from
such work is the discipline rather than the results.

**Accept per terminal, not in aggregate.** Acceptance is per-terminal
*connected-component* access: a same-net via elsewhere in the file proves nothing about
this terminal. In one such audit, **132 of 132** signal and spare rows had a listed
endpoint that really was copper in that signal, and every manufacturer no-connect had no
signal at all. Counting successes is not evidence; showing each one is reachable is.

**Staged artifacts are hash-bound for a reason.** A checked board was bound by its
`source.json` to a *stage-one* artifact while the audit described the *final* board. Only
the `source.json` said which stage a file belonged to, and comparing the two produced a
total mismatch that was entirely an instrument error. A directory name does not tell you
the stage; the recorded source does.

**Reusable ideas, in the order they matter:**

1. Complete both ends of a route to real terminal centres, and reject the candidate
   rather than accepting a near hit.
2. A cheap grid search is fine *provided* the accept step is exact and rejects rather
   than trims.
3. Via walls: minimum via-to-via clearance alone can block every layer. A straight
   channel between equal round vias needs centre spacing of at least
   `via diameter + trace width + 2 x clearance` plus margin -- minimum clearance is not
   routability.
4. Freeze borrowed code by hash instead of importing another agent's live files.
5. Price soft obstacles rather than blocking, and bound the search -- recording
   `expanded_nodes`, elapsed time and an explicit failure reason.

Adopting a solver from elsewhere is a provenance change: `AGENTS.md` requires the row, and
`vendor/PROVENANCE.md` is where a source hash belongs.

## Bringing every ball of a fine-pitch part out to a ring of lands

A part with hundreds of pins, most of them supply or ground, brought out to its own land
on a ring around it. KiCad's netlister must agree with the spec on every terminal, and
every net must route. The rules below each came from a symptom that looked like something
else.

### The land's body belongs on the outside of the ring

A pin's lead leaves in the direction **away from its body**, so the obvious way to point a
land's wire is outward, away from the part. That puts the land's *body* inward, on top of
the corridor its own wire has to arrive by, and the router then reports the net as
unroutable -- reporting it from the escape cell of the hub pin, which reads exactly like
congestion.

Turning each land so its lead points back *toward* the part puts the body outward and makes
every wire a straight run to a free corridor. Every net routed.

**Generalisation.** Nothing here is special to a ring. This is the ordinary "which way is
out" error, and it is invisible because the sheet still loads, still netlists, and still
routes *most* nets. A ring layout that puts bodies inward is the same mistake as a
decoupling cap drawn with its body over the wire.

**Congestion and geometry are indistinguishable from the router's message.** The
experiment that separates them is to route the failing net *alone*: if it still fails, it
was never congestion.

### Merging units must also un-hide the pins it draws

A library hides the pins it expects to be wired by convention rather than drawn -- a part
with many ground balls typically hides most of them. A unit-merging pass repositions pins,
so if it copies every child of the source pin node it copies `(hide yes)` too, and ERC then
reports an ungrounded-ground warning naming a *hidden* pin, which is how the flag is found.

Taking the flag off is not cosmetic. A hidden pin is one KiCad connects **by name**, not by
the wire the sheet draws to it -- the silent-net-merge hazard, in a symbol that contains
hidden pins. The `(hide yes)` inside the pin's `(effects ...)` goes with it: a fanout whose
pin numbers are invisible is a fanout nobody can check by eye.

### Nets group by pin name, not by pin

A part's duplicate supply and ground pins are **one node inside the package**, so a fanout
that gives each its own net asserts a topology the part cannot have. Group by name, and
count *names* rather than pins to know how many nets there are.

Two things that had to be measured rather than assumed:

- **KiCad's ground rule matches a name pattern, and a bare supply-net name is not in it.**
  Renaming the offending net to `GND` removed exactly one warning; renaming it to the pin's
  own function name did not.
- The names it does accept include forms like `DCDC_GND`, which are left alone.

The placer then pairs each net's lands with that net's pins. Doing so **in the order both
were declared** is free: if the spec numbers its lands in the symbol's own pin order, that
pairing puts every land radially outward from the pin it serves and the wires stay straight.

**Write a large land list from the symbol.** A hand-written list of hundreds of lands is a
list that cannot be kept true.

### A mis-typed supply pin: report it, do not edit the part

A part's library may type every supply pin `power_out`. Put the ground pins honestly on one
net and ERC reports `pin_to_pin` for each pair; split them per-pin instead and it reports
`ground_pin_not_ground` for each. **No net name satisfies both**, because the two rules are
the same mis-typing seen from opposite ends: a ground pin is not a power *output* -- a chip
consumes its ground, it does not drive it.

Re-typing the part's supply pins to `passive` would clear every violation and is a one-line
change to a board file. It is deliberately **not** made: editing the thing under test until
the check goes green is what `AGENTS.md` forbids, and how a vendor's library types its
supply pins is a human's decision about that library.

A test that pins the *exact set* of findings -- not "ERC is clean", which would be a lie --
lets the design drift neither into more (a regression) nor into fewer without somebody
having to say so.

### An emitted project should carry the libraries it names

Embedding every symbol means the sheet loads, netlists and ERC-checks with no library
present -- but a project that names a library it does not hold is a project nobody can
edit, and KiCad says so. Copying each declared library into the output directory and
registering its nickname turns that warning into a different and more honest one: the
embedded symbol genuinely differs from the library's, because the sheet draws the part
redrawn. A reader who wants the vendor's original is told where it is, and told that
updating from it would replace the merged drawing.

### Routing must not depend on the order the spec lists its nets in

When nets fail to route, "improve the order" reads as a diagnosis and is only a symptom --
the same symptom a land's own body in the corridor produces. So measure the premise before
building the machinery: route the same nets under many orders -- as listed, reversed,
alphabetical, span-ordered, shuffled seeds.

If every order routes every net, the reordering pass is **not built**: it would be
machinery with no demonstrated need, guarding a dependency measurement says is not there.
Keep a test that rebuilds the design with the net order reversed and requires the same
routed count, so the answer cannot quietly change back.

### Read the drawing, not just the netlist

Parity and ERC were both clean while the sheet was still unreadable. That is the trap in
judging a drawing by its netlist, and the way to see it is to plot it and measure.

A detector that reads the **emitted sheet** -- not the model that produced it, which can
drift from what KiCad is handed -- turns every drawn string into a rectangle from its own
anchor, justification, rotation and font size, and counts how many lie across another.

Three faults it found, each by looking rather than by reasoning:

1. **Text over the neighbouring part.** A cell has to hold the symbol *and* the text around
   it, and the text sets the size. Widen the cell until a part's reference, value and pin
   names fit.
2. **One row of columns and a mostly-empty page.** Lay out across the paper and wrap, and
   *report the capacity* so a refusal to fit can be argued with.
3. **Annotation symbols holding the first cells**, because their reference designator sorts
   below every letter. Lay those out last.

And one invisible fault: parts ordered alphabetically put the parts that actually connect
far apart. Ordering by connectivity -- each part next to whichever placed part it shares the
most nets with, ties broken by name -- costs nothing and is what makes the wires short
enough to read. It cannot affect correctness, because nothing in placement is an input to
connectivity.

**A name goes along its own wire, and never past upright.** Text spread *along* its own
direction collides where text spread *across* it does not: on a ring's left and right the
names spread across the direction they run and are clear, while on the top and bottom they
spread along it and are not. Writing a name along its wire and never past upright -- 90
degrees for a vertical wire, 0 for a horizontal one -- fixed every one of them. Verify the
direction by plotting; it is easy to get backwards.

**The widths are an estimate, and the module says so in its own report.** Measuring glyphs
would mean shipping KiCad's stroke font, so a string's width is a fixed advance per
character, and a width that is too small under-reports collisions. Where the text *is* is
read rather than estimated.

**It is reported and never a clause.** A crowded sheet is a sheet nobody can check by eye,
which is a weaker complaint than a wrong design, and readability is deliberately outside the
correctness path. Not being silent about it is the point: a named failure mode with no
detector at all was the actual defect.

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

Measured on a real board: `iter("pad")` alone resolved **0** of its open pads; adding
`iter("smd")` resolved all of them and then reproduced the board's own copper count exactly,
which is what proved the parse was finally right.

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

The caps are pin-in-source, not just measured: `pcbnew/drc/drc_engine.cpp` (tag 10.0.6)
defines `ERROR_LIMIT 199` / `EXTENDED_ERROR_LIMIT 499`, gives the extended limit only to
`DRCE_CLEARANCE` and `DRCE_UNCONNECTED_ITEMS`, and drops markers past their type's limit
(the comment says the cap exists for wxListBox performance -- and it leaks into the CLI
JSON). `--all-track-errors` does not move them. So every per-type count is a lower bound:
199 for all types except clearance (499), unconnected (499). The gate flags exactly these
in `parse_drc_report` (`types_at_cap`, `unconnected_at_cap`).

Use an independent measure for per-net progress: filled-connectivity group counts. Joining
one such net took its group count down while the capped native count and the DRC violation
count both stayed exactly where they were.

## Accepting a route is two truths, and stale fills fake both

Adopting a candidate route only because the engine's unconnected count fell is not enough,
and measuring that count against **stale pours** lies in both directions: fills computed
from pre-route connectivity call joined copper open, and pours cleared around new copper
call open copper joined. Measured on a real batch: stale-fill acceptance claimed
194 → 187 where the refilled truth was worse than the start.

The full adoption check, matching what the trial's own passes did:

1. refill pours *after* rebuilding connectivity, then measure -- `ZONE_FILLER` fed stale
   connectivity fabricates violations *and* fake joins;
2. the DRC object count must not rise past baseline -- a route that connects by crossing
   a foreign pad must be rejected, not kept (we kept exactly one before this rule);
3. **footprint-local keepout zones are obstacles too** -- a model that reads only
   board-level zones will place a via straight through a footprint's private keepout;
4. **the `.kicad_pro` travels with the output board** -- a board DRC'd without its
   project is judged by default constraints, which is a different design (we saw a
   swarm of phantom `via_diameter`/`drill_out_of_range` items appear purely because the
   renamed output had no project beside it).

In-editor DRC via `WriteDRCReport` pops the headless assert dialog; the engine-side step
is refill+count via `pcbnew`, the DRC count via `kicad-cli pcb drc`, composed in
`autoroute.boards.verify`.

## Converted boards: inline net names, coded writes, and what is a layer


A board that came through a foreign-tool import can carry **no net table at all**: every
copper item and pad references its net inline, `(net "NAME")`. Three traps then, each
found by loading our own output with KiCad and having it refuse:

- written copper must use *codes*, and a code needs a table entry **before** the segment
  or via that references it. Appending the declaration after the referencing copper makes
  the board unloadable (the loader asserts) even though the names match everywhere.
- **Routable layers are declared copper only** -- the `(layers)` table's signal/power
  entries. Pad side-layers (`*.Paste`, `*.Mask`) and a zone's `*.Cu` wildcard scope are
  not layers; a segment written on one is a file KiCad will not open.
- A **pour is copper for connectivity**, and that cuts both ways: a route ending inside a
  pour joins it, but stitching two islands that hold no pads moves the unconnected-pad
  count not at all -- plane stitching is plane repair, not routing, and no pathfinder
  can make it count. Pad positions are given in the footprint frame: rotate the pad's
  local offset by the footprint's own angle, or rotated parts land mirrored off-target
  (measured: 2.3 mm off on a 180-degree part).


Re-check: perform the join and compare group counts, not the capped list length.

## A DRC baseline is engine-version-specific

The same unchanged board yields a different finding count under each engine version: **412 under
KiCad 9.0.7, 450 under 10.0.6.** The 38 extra are 36 `silk_over_copper` ("Silkscreen clipped by
solder mask") and 2 `hole_clearance`; the 15 `silk_overlap` items keep their count while their
message changes from "Silkscreen overlap" to "Silkscreen clearance", so a comparison of counts by
type reports no change where the text did.

A *delta* is not portable either. One rearrangement of one board measured **+151** against a 9.0.7
baseline and **+217** against a 10.0.6 one, and the disagreement was not confined to the class the
engines differ on: 10.0.6 also reported 5 more `shorting_items` and 1 more `clearance` on that
state.

A delta measured on the same board with the same engine reproduced exactly, by contrast: a
placement change that added 42 findings added 42 under each version, type for type. So the
version, not the board, is what a reused baseline gets wrong.

**An engine you no longer have takes its baselines with it.** The 9.0.7 figures above were taken
from what was the last 9.0.7 installation on this machine; it has since been removed, so the 412
baseline cannot now be re-derived at all — only quoted from stored reports. That is the argument
for pinning one version and re-baselining onto it: a number whose instrument is gone is a number
nobody can check.

Re-check: run `kicad-cli pcb drc` on both engines over one board file and compare the
`(type, description)` multisets rather than the totals. See
`skills/kicad-pcb/references/verification-evidence-discipline.md`.

## A predicate that can never return true is a bug in the check

A negative result is only evidence if the instrument can say yes. Measured on one board, in a
workstream of its own: a component-move legality gate judged a **zero-displacement** move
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

## A shove repairs a fault, not an open connection

A bounded copper shove moves existing copper to clear a violation. Measured on the board it
was built for, it repaired **one** clearance finding (14 → 13) and closed **no** connection
(terminal joins 18 → 18); one of three displaced chains changed materially, in a 4 × 4 mm
window. Measured on a second board, in search-only form, moving each foreign via within
0.8 mm of the corridor by 0.15–0.45 mm opened **none of the eight** open pairs whose corridor
was blocked by tracks and vias only, and removing one blocker net inside a 5 mm window and
re-routing both nets opened none either.

The useful question is what is left: two pieces of copper too close is a fault a push can
repair; two islands with no path is a routing or placement problem a push cannot create
copper for. See `skills/kicad-pcb/references/push-shove-and-open-connections.md`.

Re-check: build the fault the tool exists for (a via 0.1 mm inside a neighbour's clearance)
and require the violation count to fall with every other invariant equal; then run the same
push on an open pair and require "no bounded candidate".

## A rotated pad's frame rotates the point by minus its orientation

Modelling a rotated pad by rotating the point through **+θ** produces the pad's mirror image.
It agrees for symmetric pads, which is why it survives review. On a 0.4 × 0.45 roundrect at
−69.8° the mirrored model put a via at 0.374 mm from the pad and DRC measured **0.3028 mm**;
the mirrored model cleared it, and the board carried a 0.1028 mm clearance violation and a
hole-clearance violation from it. Correcting the sign to `x·cos − y·sin` reproduces DRC's
0.3028 exactly.

Re-check: pick one rotated pad and one via on a board with a known violation, and require your
distance function to reproduce the `actual` clearance in DRC's message to three decimals.

Re-check (sibling rule, same reference): an SMD land has no hole, so a hole-clearance term
must not inflate it. Applying one inflated every land of a 0.8 mm-pitch BGA to 0.3125 mm
instead of 0.1875 mm — wider than the 0.4 mm gap the pitch leaves — and the whole ball field
read as solid.

## Two collinear segments are not intersecting

The orientation product test (`o1·o2 <= 0 and o3·o4 <= 0`) reports collinear **disjoint**
segments as crossing, because every cross product is zero. Every parallel track continuing the
same line was rejected as a collision. Use strict sign changes and fall back to the four
endpoint distances.

Re-check: place two collinear, disjoint tracks on one line and require "not intersecting"; then
cross them and require "intersecting".

## 3D model placement: rotation is clockwise-positive, offset y is negated

Calibrating a manufacturer STEP onto a converted footprint needed exact laws,
not the conventions one assumes.  Measured on 10.0.6 by building probe boards
(one footprint, known transform), exporting GLB and composing the glTF node
transforms back against the STEP's native bounding boxes:

- The footprint `(at x y THETA)` rotation applies **clockwise** in board
  coordinates: file 90 maps local (x,y) to (y,-x) at the anchor, file 270 and
  file -90 are the same transform.  Math-positive (CCW) reasoning mirrors the
  result along the anchor axis; it is invisible on rotation-symmetric bodies,
  so it survives until a long edge connector goes on sideways.
- Inside `(model ...)`, `(rotate xyz)` applies about the model's own origin
  first, then `(offset xyz)` shifts in the footprint frame.  Offset x and z
  apply as written; **offset y is negated** (write -9.9 to move +9.9).
- Board axes in engine glTF exports: glb-x = board x, glb-z = board y,
  glb-y is up; units are metres; the top surface of a 1.6 mm board sits at
  +1.595 mm; mesh coordinates are native (metres) under identity child nodes
  while references carry the placement in their TRS.

With those laws a calibrated transform is verifiable to 0.01 mm against the
footprint's silk/fab body box through an actual export, no eyeballing.

Re-check: build a one-footprint probe board with a markedly asymmetric model
at rotations 0/90/180/270, `kicad-cli pcb export glb` it, and require the
composed node-chain bounding boxes to land where the clockwise law predicts.

## An OCCT STEP assembly keeps colour only on its component reference labels

Writing a colour-carrying STEP out of XCAF has four traps, each found by a
two-box repro (two solids, red/blue, written and `grep`-ed for `COLOUR_RGB`)
before touching real models (2026-10-31, cutting Fusion-exported component
bodies into the placement trial):

- **Colours must sit on the component *reference* labels** (via
  `GetComponents` on the assembly root). The same colours set on the referred
  shape labels are dropped **silently** by `STEPCAFControl_Writer`: a
  multi-component assembly writes with zero `COLOUR_RGB` entities and no
  error. A one-component assembly degenerates to the plain-shape path and
  keeps them -- which is how a single-solid file can look fine while every
  multi-solid one loses colour.
- `ShapeTool.NewShape()` labels are **not registered free shapes**: an
  assembly built only on one writes a valid but **empty** file (a few dozen
  entities, no geometry). Build the compound with `BRep_Builder` first and
  take the root from `AddShape(comp, True)`.
- `AddShape(comp, True)` **already creates one component per compound
  sub-shape**; calling `AddComponent` on top doubles them (26 vs 13
  measured). Components follow compound sub-shape order but match them to
  parts by `IsSame` rather than trusting order.
- `Quantity_Color(..., TOC_sRGB)` darkens on the store round trip (sRGB
  `35654d` read back as `092113`); `TOC_RGB` stores the raw channels, so the
  hex written into any accompanying record is what the file carries.

The same measure answered a rendering question: the source Fusion export
carries **no colour at all** on 7 of 8 extracted component products (probed
at product, solid and face level), so `kicad-cli pcb export glb` renders
those bodies white. Colours must be *assigned* at extraction time; a sensible
default is two-tone (largest-volume solid = dark body, everything else =
metal) plus a lid rule (a solid covering ≥80% of the body footprint within
0.15 of the family top is a lid, not a lead -- measured on a BGA whose
full-area top plate had the highest volume share that still read white).
Under the review page's studio lighting (irradiance ~2.3× an unlit PBR
scene) an 0.2-albedo body renders near-white (`sRGB ~200`), so body values
need calibrating against *rendered pixels*, not hex intent.

Re-check:

```bash
python <trial>/review/import_fusion_step.py extract <fusion-board-3d.step>
grep -c COLOUR_RGB <trial>/review/models3d/fusion/*.step   # 7 or 8 files, >=4 each
python <trial>/review/import_fusion_step.py recolor <any-uncoloured.step> x <out.step>
```

and, for the repro itself: write the two-box assembly with colours on
referred vs reference labels and count `COLOUR_RGB` in the bytes (0 vs 4).

## three.js r147 calls it `mergeBufferGeometries`, not `mergeGeometries`

The vendored runtime is pinned at **r147 (last UMD)**, where the merge
function is `mergeBufferGeometries`; the `mergeGeometries` name is an r151+
rename. A merge guard written for the modern name therefore fails its
precondition, returns, and the viewer **silently renders ~50k unmerged draw
calls** -- the page still works, just slower, so nothing appears wrong. A
merge utility that *accepts either name* stays correct across a runtime
bump; a merge failure must never be silent in both directions at once.

Re-check:

```bash
grep -o 'mergeBufferGeometries\|mergeGeometries' \
  src/kicad_fusion/review/assets/viewer3d/BufferGeometryUtils.js | sort -u
```

## The glTF mask paints silkscreen out unless transparents are pinned to draw orders

The engine's GLB carries silkscreen as 1,650 **isolated-white translucent**
meshes that render complete when isolated, and are **erased in the full
scene**: three.js sorts transparent meshes per object by view depth, and a
full-face mask sheet's sorting origin often sits nearer the camera than a
silk item's, so the ~0.83-coverage mask composites **over** the ink. No data
is missing; no z-fight occurs; the fix is display-only -- pin any flat
translucent white sheet (the ink) above any large translucent coloured sheet
(the mask) by `renderOrder` in the viewer, then verify by isolating the
layer in the live scene and reading it rendered.

The same instrument caught the second half: **the interactive export has no
opaque FR4 slab face -- the translucent mask sheet is the visible board
surface -- and each face showed both silk layers**. The opposite face's
legend reads mirrored through the board (measured over U3: "C18"/"R37"
reversed on a top view, 2026-10-31). A translucent mask with
`depthWrite: false` occludes nothing, so making the mask sheet **write
depth** (renderOrder 1, depth-early) makes the far face's ink fail the
depth test: each face displays only its own silk, as a soldered board does.
Bodies are opaque and draw first, so they keep occluding via the depth
buffer.

Re-check:

```bash
node tests/browser/probe_silk_iso.mjs http://127.0.0.1:8793/
node tests/browser/probe_silk_attribution.mjs <url> <camera-x> <camera-y> <camera-z> <target-x> <target-y> <target-z>
```

The attribution probe takes both camera position and look-at target in metres;
neither defaults to coordinates from a particular board. For component-table
diagnostics, use `node tests/browser/probe_2d_state.mjs <url> <reference>`.
The reference is quoted for the browser expression; browser evaluation exceptions
make this probe exit 2 instead of silently omitting a result and exiting 0.

Silk isolated (1,650 meshes, legends readable) versus silk in the full
scene, and the attribution pair (hide bottom ink: mirrored legends vanish
from the top face) are the before/after pairs this was measured with.

## Component bodies separate from board layers at 34% vs 80% of the board extent

The interactive GLB's top-level nodes mix placement instances with the
board's layer sheets, and they must not bucket together: a materials-shared
merge would weld a component body into the board's geometry, and a bodies
toggle needs the two groups separable. Measured over the exported GLB
(2026-10-31, 582 top nodes): exactly **6 nodes reach >=80% of the board
extent** (pads, both silks, both masks, edge) while the **biggest component
tops out at 34%** (a 32.5 mm connector on the 95 mm board) -- so "a
top-level node spanning >=80% of the node set's max extent is a board
layer" separates them with a 2.4x margin. The viewer merges per
(group, material): component models keep a per-instance identity only
pre-merge, so anything that needs to address one instance must run against
the unmerged tree (the merge replaces node names with buckets).

The standing light on the live viewer is **dusk** (measured preference,
2026-10-31: dark bodies read best there; studio/bright remain on the
buttons, exposure measured 0.7/0.95/1.25), and a Components button toggles
the merged `bodies` group's single `visible` flag.

**Loading takes real time and the page must say so -- and stay O(n).** The
~26 MB GLB plus a ~50k-primitive merge pass took **86 s on loopback in the
display probe** -- long enough that a bare "Loading…" reads as a broken
page, which is exactly what a reviewer reported ("no 3D model"). The status
line carries the three real phases (download percent from GLTFLoader
progress events; "building the scene" around the synchronous merge; the
finished state naming the model loaded) and the browser harness **asserts
the finished state**, so a stalled load fails the check instead of sitting
on a spinner.

Two load-time killers, both found by measuring the same probe afterwards:

- **A per-mesh classification is O(n^2).** The split-aware merge first
  called `Box3.setFromObject(topNode)` per *mesh* -- every call re-walked
  the subtree -- and the load exploded (the "86 s" above is that version).
  Classify each top node once, keep membership in a Set.
- **Do not flatten blindly.** `toNonIndexed()` triples indexed vertex data
  per geometry. When a bucket is uniformly indexed, merge it in place
  (mergeFn offsets per-geometry indices); only transformed geometries need
  the flatten+applyMatrix4 path, and they merge together regardless of
  vertex counts, so their bucket key must *not* include the count.

With both fixes the full soup-to-nuts probe (Chrome start, page, 25.8 MB
download, parse, merge, first frames) runs **14.6 s** -- the merge work that
remains is real, but the quadratic term is gone.

## Per-instance identity must survive the merge or nothing can be selected

Selecting a component in the viewer failed once for a structural reason:
the first split-aware merge bucketed by *material across all instances*, so
C84's triangles lived inside one shared mesh with a hundred other parts and
no instance boundary survived (measured 2026-10-31 -- "which component did I
click" became unanswerable post-merge). The fix reverses the granularity:
each component instance keeps its own `THREE.Group` (named by the GLB node's
footprint reference) with only its child meshes merged *relative to that
node*; only the board's layer sheets still merge into one bucket. Measured
cost of the finer grouping: ~1,500 draw calls instead of ~36, and the
soup-to-nuts probe stayed fast (**12.0 s vs 14.6 s** -- the draw-call delta
is noise; the O(n) discipline, not the bucket count, was the whole story).
Two display consequences follow:

- **Materials are shared across instances; a highlight may not touch
  them.** Tinting would light up every unrelated part welded to the same
  material. Selection draws a `Box3Helper` outline on the picked instance
  and names the reference in the status line instead.
- **Kinship comes from a hash-bound sidecar.** The GLB names nodes by
  reference only (`U57`, `C84`; 568 named instances; plus 9 "None" layer
  nodes); which instances share a 3D model lives in `model-map.json` being
  family-keyed. `build_views3d` therefore emits `board3d-families.json`
  (`{ref: family}`, envelope verified against the GLB's sha256), the
  preparation hash-binds it, and the page embeds it as a raw
  `<script type="application/json">` map -- an inline embed, not a fetch,
  so kin needs no extra server surface. Contract mismatch lesson: prepare
  unwraps the sidecar to the raw map; the first serving bound the *envelope*
  and the kin map stayed silently empty.

## The rotation preview pivots at the pin-pair centre, not the model origin

A wrong orientation is a design-intent defect, so the fix must land in the
pipeline, not the page. The viewer's "R" turns the selected instance and
every instance of its family 90 degrees about the board normal. First
attempt (2026-10-31, reviewer-caught): pivot at the **model origin**,
because that is where the engine's `rotate` triple acts (read from
`pcbnew/exporters/step/step_pcb_model.cpp::getModelLocation` at 10.0.6:
orientation applied `-Z*-Y*-X`, then offset, then bottom flip, then
footprint rotation) -- proven live on J8 (a Degson connector whose origin
sits 31.5 mm off the body's horizontal centre): the node origin stayed
fixed at 90 and 180 while the bbox centre mirrored about it exactly. That
proof was about the wrong pivot: the reviewer then rotated the radial
elcos and **the pins would not fit**. They were right. The engine-pivot is
not the user-pivot: several stock models carry their origin off the pin
pair -- the CP_Radial elco's origin sits ON LEAD 1 (its own map
calibration note says so; the bytes agree, can centre measured 2.5 mm
from the node origin in GLB-local space) -- so a 180-degree turn about the
origin swings can and second lead up to 5 mm off the copper. The preview
was a faithful render of the rebuild; the rebuild was a wrong board.

The pivot the intent needs is the **pin-pair centre** (the footprint's pad
centroid): turning the assembled part there keeps pins on their copper.
The pipeline computes it -- per instance, in board millimetres, alongside
the placed model origin -- and both ride the families sidecar into the
page. The viewer calibrates the in-plane board->GLB map by least squares
over the origins' correspondence with the real GLB node positions, so no
axis convention and no rotation sign is trusted that the bytes have not
confirmed, and falls back to origin pivots with
`window.views3d.pivotCal.ok === false` when the solve is bad.

The board->fp laws, both MEASURED against the GLB's own node positions
(the GLB carries every instance's placed origin -- the ground truth was
already on disk; a rebuild is not needed to arbitrate a frame law):

- **Top face:** pad centroid and the engine-applied offset
  (file `(ox, oy, oz)` lands as `(ox, -oy, oz)`, the measured
  y-negation law), both rotated by the clockwise-positive footprint
  theta.
- **Bottom face:** the fp frame mirrors about its x axis -- local
  `(px, py)` enters as `(px, -py)` -- and the engine inserts `Rx(pi)`
  between footprint rotation and offset (source law,
  `step_pcb_model.cpp::getModelLocation`: *"Bottom ? Rotate on X axis*
  ... *then rotate on +Z"*), so the offset enters as `(-ox, +oy)`.
  Measured: 324/324 real bottom refs agree with the GLB nodes to
  < 0.5 mm; only footprints with no reference at all were excluded, and
  those turned out not to exist -- see below.

Two data traps inside that measurement, both resolved by reading the data
rather than adjusting the law: (1) nine DNP footprints carry the **literal
reference `"None"`** (`(property "Reference" "None")` on e.g. a
`"DNP 120R"` placeholder), so they collide on one sidecar key -- rows are
per-ref lists and the viewer pairs by occurrence order; (2) the engine's
GLB writer deduplicates same-named nodes with a `_1, _2...` suffix (the
nine export as `"None"`, `"None_1"`.."None_8"`), so the build emits the
suffixed rows too. End state: **576/576 placements in kin, each with a
pivot, calibration `n=576, maxResidual 0.0 mm`** (the earlier 244-pair and
0.07 um figures were the top-face-only predecessor of this gate). Two
instrument bugs surfaced under this: a probe fetched `kin.get(fam)[0]`
and reported one family's four instances at a single node position, and
the 2x2 normal-equation solve wrote `sum(ex*dz)` where `sum(ez*dx)`
belongs -- the data was already perfect while the solver claimed 91 mm.

Persistence is a two-sided contract:

- **Viewer -> server -> file (no paperwork).** Each "R" steps a family counter,
  surfaces the accumulated edits with an explicit *preview, not applied*
  label, and **POSTs them to the review server** (`/api/rotations`,
  same-origin loopback) the moment they are made -- the applying round reads
  `review/rotations-posted.json` (with an append-only `.log` per press for
  the history) instead of asking anyone to ferry a file.  The payload is the
  same record the download link offers (`{rotations: {family: k}}`, signed
  90-degree units (+ = CCW seen from the top face)) and is **bound to the
  sha256 of the currently served model**: the server refuses a post made
  against another GLB (409), so a stale preview can never impersonate fresh
  intent.  The channel is loopback+Origin gated in place of the task API's
  CSRF token; the same-origin served viewer carries no token.  The download
  link stays as the offline path, and from `file://` the POST degrades to
  it.  The preview itself survives a reload via `localStorage` and is
  re-announced to the server on load.
- **JSON -> model-map (the durable copy).** The applying round reads the
  server-posted record (`rotations-posted.json`; a reviewer-made file works
  identically -- same schema) and composes
  the steps into each family's `rotate` triple -- one entry, all instances,
  exactly the family semantics: `z -= 90*k` for a top-side family,
  `z += 90*k` for a bottom-side one (the `Rx(pi)` flip reverses the
  normal); x and y never move. **And it folds the pin-centred pivot into
  the offset**, because the file's `rotate` alone still pivots at the model
  origin and would walk the pins off the copper:
  `off_new = (I - Rz(d)) @ P + Rz(d) @ off_old` in the local frame (d = the
  frame's angle of the turn; bottom parts work in the mirrored frame and
  the result is un-mirrored on write), written as
  `(off_new.x, -off_new.y, off_new.z)` per the file's y-negation law.
  Dry-run on the elco family (+180): z 0 -> 180 AND offset
  `[-2.5,0,0] -> [2.5,0,0]` -- the model origin migrates to the far lead
  while can and pins stay put. A family with instances on BOTH faces is
  refused (one file triple cannot express per-face rotations); bottom-only
  families compose (`B-side +90 deg`). Both sides check the model sha256:
  edits made against one GLB cannot apply to another. The sign rule itself
  is still ELCO-discipline -- verified against rendered pixels on the
  first rebuild that uses it.

**The 3D hash-binding has a moving part: the GLB export is not
byte-deterministic.** Identical inputs (derived board, models, model-map)
produced different sha256 across rebuilds on 2026-10-31 (7f723e83... then
6076364a... with only display-side code changed between) -- the engine's
GLB writer embeds something of the run, so "same inputs" does not imply
"same bytes" here. Consequences, both now load-bearing: the viewer's
preview persistence and post binding key on the model sha, so a rebuild
orphans older previews and demands fresh adjustments (the sha-bound post
refusal turns that from a silent hazard into a loud 409); and any pipeline
step that must recognise "the model did not change" needs a different
signal than the GLB's sha -- compare the derived board and model-pins
records instead.

Display evidence itself is pixel-level: the model is "displayed" only when
the canvas region shows colour diversity and edges (15k/17k colours, ~3.9k
edges measured across the software- and hardware-GL paths -- 2026-10-31);
`readPixels` after the frame is useless (cleared buffer) and returning
0-luma is a sign the instrument has no display evidence at all.

Re-check:

```bash
node tests/browser/probe_v3d_controls.mjs http://127.0.0.1:8793/
# boot: exposure 0.7, dusk marked active, bodies/board groups 30/6 meshes;
# toggle off: bodies.visible false; toggle on: true.
```

## The 2D board view draws the real artwork -- and its outline gate caught a real board defect

The review page's 2D view used simplified stand-in geometry (empty silkscreen
group, bounding-rect substrate, pad-lands standing in for the mask, rect
bodies, rect pads, pad drills only). The upgrade draws what the board is:
native silk graphics + visible text (291 texts / 1088 paths on this board's
top face), true mask apertures under their declared solder-mask margins,
closed Edge.Cuts substrate with even-odd cutouts, real pad shapes
(circle/oval/roundrect/trapezoid/custom), the full drill set (1156 via holes
plus their copper annuli restored into the route groups -- a first pass of
this upgrade dropped them and the contract test caught it), THT drills on
both faces, oval slots as capsule paths, and a fidelity `verification` record
in the DATA (sources + disclosed approximations + counts), sibling-style.

**The outline hard gate refused to build on the live trial board**: its
right-edge Edge.Cuts line ran 139.71 -> 44.71 while all three neighbouring
corners sit at *.805 -- a 0.095 mm corner gap on BOTH right corners,
introduced somewhere along the board's rework passes (the user confirmed the
outline used to close). The pre-upgrade view silently papered over it with a
bounding rectangle; the sibling renderer's doctrine -- refuse rather than
invent a rectangle -- is adopted and earned its keep on the first real run.
The user confirmed the damage was ours to repair; the two coordinate values
were corrected on the one edge line. Re-running the engine DRC on the
corrected board: **1030 -> 1028 violations** (the two outline-related hits
disappear with the closed corners), 188 unconnected unchanged. Lesson twice
over: a rendering gate that refuses to invent geometry is a *board* checker,
not a display detail; and a renderer that silently substitutes bounds for
profile hides exactly the defects a review exists to catch.

**Instrument note (repeated failure mode this session):** three times in
this round the first written version of new code contained nonsense
placeholders or wrong test arithmetic (garbled capsule/roundrect branches,
an undefined helper, duplicated declarations, wrong shifted coordinates in
test expectations). All were caught before or by the tests -- the discipline
that worked: write small, re-read what you wrote, and let the contract
tests arbitrate rather than the confident prose around them.

**Visual-parity pass (sibling artwork look), final state of this round.**
The palette was *measured*, not guessed: a pixel census of the sibling's
top-level render gives substrate green `#153b2d` (55.9 % of pixels), body
grey-green `#374d44` (20.3 %), aperture gold `#b9a56a` (5.7 %), outline
`#8bb6a1`; the layer label is 'Pad / mask openings' and x-ray defaults OFF.
Three defects the first parity run exposed, each instructive:

- *The gold was hidden by the viewer's own CSS, not by the data*: the upgrade
  emitted apertures as `<rect>`/`<circle>` while the mask stylesheet rule
  still only matched `polygon` — the sibling look existed in the DATA but
  died at the selector. Generalization: **a stylesheet must enumerate every
  shape a producer may emit**, or the new shape renders unstyled/silently
  hidden.
- *Fallback bodies are false evidence*: 612 of 612 top-face "bodies" were
  bounding-rect stand-ins spanning each part's OWN pads (only 2 of 272 parts
  carry real Fab/Courtyard graphics) — they hid the gold and invented body
  outlines for parts that have none. Bounding boxes are now never drawn as
  bodies; `verification.body_coverage` states the rule openly.
- *Round objects stay round by construction*: pads emit as native SVG
  primitives (circle; stadium as `<rect rx=min(w,h)/2>`; roundrect with its
  true `rx` from `roundrect_rratio`), so a round pad is a `<circle>` at any
  zoom, not a segmented rect. The parse trap that motivated this: the pad
  SHAPE token is index 3 (`pad NUMBER smd rect ...`), index 2 is the pad
  type — reading index 2 silently rendered every pad as an `rx=0` rect.
  Browser census on the served page after the parity pass: mask rects 1105,
  mask circles 1198, fallback body rects 0, real body polygons 2
  (probe `tests/browser/probe_2d_upgrade.mjs`).

**The board blob carries its own display gate -- and a probe that mutates
the DOM hid the failure.** The review page's shell unhides `#board-view`
only when `DATA.schema_version === 1`; while untangling the broken return
dict of this round (unclosed brace + a stray duplicate key), the duplicate
was deleted -- but it was the *only* top-level `schema_version`, so the
shell read `undefined !== 1` and left the whole 2D section `hidden` while
every count and test above stayed green. It reached the user first. Two
lessons, both worth the words: (1) a data blob's schema key is load-bearing
presentation state -- its absence is a contract break, so
`test_blob_declares_schema_version` now pins it; (2) my close-up capture
probe "worked" all along because it **force-unhid `#board` and its
ancestors before measuring** -- an instrument that changes the page under
test reports exactly the defect it masks. The fix was only *verified* by
`tests/browser/probe_2d_visibility.mjs`, which loads a fresh URL and
asserts the unhidden state without touching anything.

**The 2D rotation law was the engine's inverse -- the user saw it as
"connectors' silkscreen rotated".** Every rotated-footprint point in the 2D
blob (pad centres, pad corners, silk graphics, bodies) went through one
helper that rotated with the mathematical CCW matrix
(`x' = x*cos - y*sin ; y' = x*sin + y*cos`), while the engine rotates
file-frame points with `x' = x*cos + y*sin ; y' = -x*sin + y*cos`
(`libs/kimath/src/trigo.cpp::RotatePoint`, blob b63e304 at tag 10.0.6:
y-down coordinates, positive angle reads counter-clockwise on the board).
The two differ everywhere except 0 and 180 degrees -- 90/270-degree
footprints drew with the complementary orientation, and the terminal-block
connectors sitting at -90 along the board edge were the visible symptom.
Why nothing earlier caught it: the contract test's rotated-pad expectation
was derived from the same helper (self-consistent, not engine-consistent),
and the engine-verified trials never re-checked the *renderer's* point
math against the engine. Adjudicated two ways, both required: the source
formula above, AND a geometry diff against the original Fusion .brd --
J2's silk rectangle lands at board (52.522, 115.03) under the Eagle-chain
(compose Eagle's y-up R270 with the measured board transform
`x+53.9224, y -> 139.805 - y`), exactly where the fixed pipeline puts it,
while the old matrix put it 180 degrees off. Lesson: for any coordinate
convention, cite the engine source AND diff one real landmark against the
design's original bytes before trusting a renderer -- 0- and 180-degree
symmetry hides a wrong sign from every eyeball but the rotated parts.

**The BGA drew as rounded squares -- two compounding ratio laws.** The
reviewer read the MCU's (U3, 196-ball 0.8 mm BGA) gold mask apertures as
squares although "this is a BGA and the pads are circular". The footprint
DATA was already faithful (audit: 2051 pad pairs original-Fusion vs trial
board, zero real shape/size mismatches; the original's
`roundness="100"` == KiCad `roundrect_rratio 0.5`, verified board-wide
0 -> none, 20 -> 0.1, 50 -> 0.25, 100 -> 0.5); two render-stage errors
stacked: `_pad_shapes` computed the roundrect radius as `(min/2)*ratio`
where the engine's law is `radius = min(size)*ratio`
(`PADSTACK::RoundRectRadius`, `pcbnew/padstack.cpp`, tag 10.0.6) -- a 2x
under-round that stopped the fully-round collapse -- AND the mask growth
added `2*margin` to the extents without growing the radius, so even a
correctly-round land became a rounded square once grown. Both fixed in one
pass: radius = ratio * min (clipped [0, 0.5] as the engine clamps), growth
raises r by the margin and caps at min(w',h')/2, and emission collapses a
fully-round square aperture to a true `<circle>`. Served census: mask
circles 1198 -> 1394 (+196 = the whole BGA field), rects 1105 -> 909. The
durable audit lives with the trial (`review/audit_footprints_vs_fusion.py`):
it reads the f3z's authoritative PCB-document asset (the one
ExternalEagleDocument inside the fbrd -- the fprj carries no outlines),
compares name-paired pads and returns the repo's exit 5 on any real
mismatch.

**Component bodies in 2D: the sibling's `body_records` doctrine, carried
over with measured sources.** The sibling renderer's nice body look is not
extra data: it polygonizes each element's CLOSED outline on the Eagle
documentation layer 51 (tDocu), with a five-name reviewed proxy list
(closed silk outlines for packages that lack a 51 drawing) and a
pin-marker rule (circles under 0.785 mm^2 are not bodies), then renders
one filled union per side and uses the body shape as the part's hit
region. Ours measures the mirror of it on the live trial: **73 of 77
packages carry tDocu-closed body drawings**, and the import mapped them to
F.Fab/B.Fab as *closed fp_line loops* (1091 top / 1364 bottom lines) --
the earlier round counted only `fp_poly` nodes and concluded "only 2 of
272 parts carry Fab graphics", which hid this: **a closed loop of lines
IS the body drawing**; the two bodies that existed were CrtYd stands-in,
now demoted (a courtyard is an assembly clearance zone, not a body, per
the same doctrine). boarddata now chains each footprint's Fab lines into
closed loops (duplicate-edge tolerant), takes Fab rects/polys and
circles >= 0.785 mm^2, applies silk/doc proxies only for the four named
packages measured without Fab drawings (SOD123, DO214AA_SMB,
CETUS_J1B1211CCD, VO617A_OPTION8 -- the sibling's own fallback list) and
hits become the body polygon where a body exists. Served census:
body_graphics 2 -> 609 (267 of 272 top parts covered), open body loops 0.
Lesson: when a surveyor reports absence, check what the surveyor could
see -- the missing bodies were never missing, the counter just did not
look at line loops.

## A symmetric-lead package hides a 180-deg orientation flip from pins-in-holes

The placement checks cannot see a rotational defect of the **body** when the
lead pattern is symmetric: an electrolytic's two leads land on either pad
under a 180-deg turn, so 576/576 pins-in-holes held while the part's printed
band and text faced the wrong radial side. The signal chain that found it:
the schematic's pin name (`Net-(C84-PIN2(+))` -- the engine's netlist carries
polarity where footprints do not), the solid census of the extracted body
(stripe plate and text strips all at one radial side, def x = +3.27), and
finally the user's eyes on the page. The calibration point is the
model-map's `rotate` field (same as any pose fix); composed-GLB verification
measured the stripe at local x -3.07 after the flip. Generalization: for
extracted bodies of symmetric-lead packages, orientation rests on *marking*
evidence, never on the pins; record it in the map note with the net name
that proves the terminal side.

Re-check: `grep -A2 ELCO_AXIAL <trial>/review/model-map.json` (rotate 0 0
180 + the polarity note), and
`python <trial>/review/check_views3d.py board` (must stay 576/576).

## A hash-bound review page must be served by the review server, never a static stand-in

The page's download guard answers its status from `/health`
(`download_contract_version`, `review_pages`, `download_hashes`), and all
"download" links are `HEAD`-verified against `X-Content-SHA256` before
serving a byte -- a plain file server has none of this, and shows the
offline banner. The *sharp* failure is worse: a static server answers `/`
with a **200 and no cache control**, which Chrome treats as freshly cached
for ~10% of the page age (hours). The guard then runs *on the cached page*,
which never reaches the real server again: its recovery link points back at
the still-cached `/`, so "Open current review" re-loads the same stale page
and the superseded banner repeats -- a recovery loop that no further click
can escape. Reproduced deliberately: poison a throwaway profile from a
stand-in server, then swap in the real review server; three clicks, three
banners, the URL never leaves `/`.

The review server (`review serve`) is the only correct host: `no-store` on
every reply, `/` = 302 to the published pointer's page, saved-older
preparation paths answer 302 (via aliases) or 410 with a recovery link, and
every served byte is re-hashed. The guard's recovery click additionally
navigates a fresh `?open=<nonce>` URL, so even a poisoned `/` entry cannot
be reused.

Re-check:

```bash
curl -s http://127.0.0.1:8793/health | python -c "import json,sys; h=json.load(sys.stdin); \
  assert h['download_contract_version']==1 and h['review_pages'], h"
# the loop, on a poisoned profile (PROFILE persists the cache between runs):
PROFILE=<dir> node tests/browser/probe_superseded.mjs http://127.0.0.1:8795/   # banner loops (repro)
PROFILE=<same> node tests/browser/probe_superseded.mjs "http://127.0.0.1:8795/?open=1"  # lands quiet
```

## Extracted 3D models compose by a measured engine law -- probe it, never derive it

A family model extracted from a Fusion STEP must be written in the def frame the
3D engine expects, and the engine's compose law is not the obvious one. A
controlled probe (three boxes with mutually distinct coordinate ranges, each
mounted on one top and one bottom footprint in a minimal board with no slab,
exported and read back -- `review/probe_compose.py` in the 20261031 trail)
measures it exactly, per axis:

* **top** (model node rotation none, origin parked at up = the F.Cu face,
  1.595 on a thickness-1.6 stack): `composed = (t_x + mx, t_y + mz, t_z − my)`
  -- file x is identity into board x, file z is identity into the up axis, and
  file y negates into board y;
* **bottom** (model node rotation Rx(pi), origin parked at up = −0.085, the
  B.Cu underside): `composed = (t_x + mx, t_y − mz, t_z + my)` -- file x still
  identity, file z negates, file y keeps sign.

The consequence for a source solid sitting at world `(x_s, −y_s, z_s)` with the
footprint anchor `(ax, ay)`:

```
top:    def = (x_s − ax,  y_s + ay,  z_s − 1.595)     # pure translation
bottom: def = (x_s − ax, −y_s − ay, −z_s − 0.085)      # Rx(pi), then translate
```

Three OCCT traps sit on the path (each cost a full re-extract/rebuild cycle):
`gp_Trsf.Multiplied(T)` composes **this ∘ T** -- T applies FIRST, so the order
`translation.Multiplied(rotation)` is the one that rotates then translates;
`SetMirror(gp_Ax1(...))` is a pi-**rotation about the axis line**, not a plane
mirror (a plane mirror needs `gp_Ax2`); and rotating about the wrong axis
negates x when z was wanted -- the model lands mirrored, 230 mm off-board, with
the up axis looking perfect, the asymmetry invisible to any contact test that
only inspects one prim band. The composed GLB's pins-in-holes check referees
the result (10/10 after the fix, from 0/10).

The model-origin up values (1.595 / −0.085) and the board thickness they hang
off are **stack observables**: the converted board carries the engine-default
1.6 mm while the STEP slab is 1.5 mm. Compensate by measurement (read the node
translations from the exported GLB), disclose the thickness mismatch to the
consumer; do not silently correct the board file mid-trial.

Re-check (trail-side):

```bash
python -I <trial>/review/probe_compose.py          # prints both compose maps
python -I <trial>/review/extract_step_models.py    # writes the def frames
python -I <trial>/review/check_views3d.py board    # pins-in-holes must be all OK
python -I <trial>/review/check_views3d.py audit    # misposed bodies must be 0
python -I <trial>/place3/step_colors.py <file.step>  # per-solid source colours
```

## The source STEP's own colours are real -- read them back per solid, in sRGB

Two measured facts about colour on this path (both from the 2026-11-01 trial;
the complaint was "the 3D component colouring is wrong"):

- **A synced Fusion STEP carries per-solid colours, and they are not the
  two-tone the extraction synthesizes.**  The trial source's families: TE
  body "Plastic - Matte (Black)" (~#1f1f1f) with **gold
  `Opaque(255,191,0)` pins** (real brass, passed straight through -- not a
  defect), SACC M8 body `Opaque(202,209,238)` periwinkle, JST PH bodies
  `Opaque(192,192,192)` grey.  The old blanket "largest solid = body →
  #0a0a0a, rest → #b4b8bc" painted blue-grey and grey connectors black.
  The per-solid colours are read through the CAF path (STEPCAFControl_Reader,
  walk the label tree, emit the colour tool's own label list too --
  styles written on component labels never surface on the referred shape
  labels) and solids the source leaves uncoloured fall back to the
  two-tone.
- **The CAF reader converts sRGB to linear; the writer round-trips raw
  channels.**  Measured: the source's `Opaque(202,209,238)` reads back
  0.592/0.639/0.855 = `^2.2` exactly; feeding that back through the
  writer's `TOC_RGB` raw path double-darkens every colour and turned the
  gold pins' (255,191,0) into `#ff8500` on the rendered page.  Invert the
  conversion (`^(1/2.2)`) before writing.  Re-check: dump the review GLB's
  materials per node (`place3/glb_component_colors.py review/board3d.glb`)
  and read the hexes against the STEP text's `COLOUR_RGB` rows.

Re-check (trail-side): re-run the extraction and board3d build, then the
material dump above -- the family colours must equal the STEP text's
sRGB triples, and no node may carry a colour absent from the source or
the fallback pair.

## Verify a placement law against the engine's own render, or your chain can be self-consistently wrong

The older trail's bottom-side placement law (local y negated for B.Cu
footprints) was "verified" by a pads-vs-model-contacts test -- but the models
it was verified against had been placed by our own script whose conventions it
partially mirrored: a law and a producer written against each other can cancel
each other's error, pass, and still misplace. The independent surface is the
**engine-rendered board**: the GLB's pad prims are placed by the engine's own
footprint convention, and comparing those against any hypothesis closes the
circularity. On the 20261031 cartridge trail the B-side rot-0 truth is
`world = anchor + local` unchanged on both axes (tab pad fp-local (−5.4, 2.5)
renders at (77.10, −32.50); the old trail's mirror-across-x is that board's
business). Corollary: where a pad set is x-symmetric the mirror sign is
untestable on pads -- find an asymmetric feature (a tab, a marker) or write
down that the sign is unmeasured and refuse rotations.

Re-check:

```bash
python - <<'P'
import sys; sys.path.insert(0, '<trial>/review')
import check_views3d as cv
doc = cv.load_glb(cv.GLB)
# small flat prims near a B-side footprint's x-band, sorted by y centre;
# each must equal anchor + local under the law the checker carries
P
```

## The Fusion STEP decides what a model can claim -- classify before you cluster

An export of the synced 3D design carries component bodies, pin metal, pad
plates and flat films together, and three facts about it shape any extractor.
(1) **np_thru pads have no metal**: the 5499786-1/SACC shield legs' holes live
in the board slab only -- the export has nothing at the leg positions and the
original package has exactly its electrical pads; coverage checks must exclude
np_thru pads by name (`np_thru_hole`) with the reason recorded, or every
mounting hole reads as a missing pin. (2) **Flat films are board art**: solids
with dz <= 0.05 mm at either slab face are copper, mask or silk layers of the
BOARD (one 26.6 x 6.3 x 0.035 island spanned two connector sites and looked
exactly like a component body until its thickness gave it away) -- never claim
them into a family, leave them behind with a count. (3) **Component bodies sit
far from their pads**: the terminal blocks' body centres measure 11.4 mm from
their anchors and the M8 flange bodies 8.0 mm -- a pads +-1 mm claim window
silently loses every body (families kept 48 pins and lost the body). A
two-stage claim fixes it: window-claim pads/silk first (tight, unambiguous),
then claim leftovers that are real solids (dz > 0.5, at least 2 mm across) by
nearest footprint origin within a generous cap (15 mm; measured worst legit
11.4 mm) -- and report absorbed bodies and their distances in the run log so a
steal is visible.

## The router's obstacle model must decode KiCad's compressed copper scopes

Two spellings of "all copper faces" arrived on one E:-trail board and the maze
router swallowed neither, in opposite directions:

- **Pad scopes**: an Eagle-converted board writes every through pad as
  `(layers "*.Cu" "*.Mask")`. The model kept `*.Cu` verbatim, so
  `layer not in pad.layers` was true on every concrete layer -- the pad was
  copper NOWHERE, invisible as an obstacle on both faces, and routes crossed
  foreign THT pads clean into shorts. The engine's two-truths clearance gate
  caught exactly these (shorting_items + solder_mask_bridge appeared in the
  candidate verdict while the unconnected count fell). The fix expands
  `*.Cu` on a pad to the copper layers the board's own `(layers)` table
  declares, at parse time.
- **Footprint-private keepouts**: a zone outline's coordinates are ABSOLUTE
  board coordinates even inside a footprint (KiCad keeps zone outlines in
  board coords everywhere; pads and graphics are the footprint-locals).
  Adding the footprint anchor a second time teleported every keepout to
  twice its anchor -- measured: a whole set of fiducial keepouts parsed at
  doubled y, invisible to the search, and a live accepted route crossed one
  into an engine `items_not_allowed` verdict. Footprint zones pass through
  the parse with NO offset or rotation, exactly like board zones.
- Zone scope wildcards also arrive compressed: the engine rewrites a both-
  faces keepout as the literal `F&B.Cu` when it saves. Expanded alongside
  `*.Cu`; the compressed token itself is removed so the set matches
  concrete faces exactly.

The pattern behind all three: **a scope token that fails every containment
test is not merely "unused scope" -- it makes the object's geometry vanish**.
When an obstacle model stores layer sets verbatim, decode the dialect first.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_maze        # WildcardPadScopeTest
python -I <trial>/place/route_nets.py                    # campaign: shorts must not reappear
```

## The Eagle importer keeps everything except the pour -- rebuild the pour before any routing

Fusion-dialect boards keep their planes as `<polygonpour>` inside
`<signal name="...">` (Fusion renames Eagle's Route layers; Bottom can sit at
305-style numbers, e.g. 304 on a 66-signal-layer dialect). KiCad 10's
`kicad-cli pcb import --format eagle` reads every wire, pad and via around it
and writes **no zone at all** -- the converted board's GND simply does not
exist as copper, every pour-connected pad reads as an open ratsnest link, and
a DRC worklist then drives a router to hand-route copper the pour already
owns. Measured on a real 1 h hand-routed convert (2026-11-01): 11 "unconnected"
items, all GND, all phantom -- after the pour was rebuilt the count fell to
**0** with zero added tracks, and even the board's 2 dangling-pour vias
cleared.

The rebuild (src/kicad_fusion/emit/pours.py, wired inside import_board):

- **Outline** = the FIRST `<polygonoutlineobjects>` that is a DIRECT child of
  the pour. A `polygonpour`'s `<polygonfilldetails>` block also carries
  `polygonoutlineobjects` -- >1600 computed vertices of the *computed fill*;
  taking that ring builds a zone full of copper art instead of a pour.
  Verified: the direct ring is 4 vertices.
- **Net, modern dialect**: write the zone as `(net "GND")` -- the exact string
  form KiCad 10 itself emits (verified by creating a zone over pcbnew and
  reading the save). The legacy pair `(net 3)` + `(net_name "GND")` on a
  name-referenced board binds to nothing: the zone is read unassigned, then
  erased at refill (the filler removes it as an island), which is how a wrong
  dialect *deletes* its own zone silently.
- **Y is negated.** Eagle/Fusion is y-down; the importer flips everything else
  into KiCad's y-up frame. An unflipped pour outline lands almost entirely off
  the board and the filler keeps only the sliver under the flip line -- measured
  142 mm^2 of fill on a ~6750 mm^2 board, and zero on the flipped side, both
  *after* the net was already correct. A wrong-coordinate pour does not fail
  loudly; it fills a little and looks plausible.
- `width` -> `(min_thickness ...)`, `thermalwidth` -> `(thermal_bridge_width ...)`.
- Zones are written unfilled; `boards.verify` (refill against rebuilt
  connectivity) is the only fill that tells the truth about joins.

Corollary for any routing campaign: **rebuild pours before routing**, and
re-read the DRC worklist after the refill -- the unconnected list is only
truthful about pours after the pour exists. A baseline list measured pre-fix
is not a worklist, it is the importer's amnesia.

Corollary for the plan itself, and it precedes the manifest: **the pour plan
precedes the route manifest**. GND is poured on every board; a further power
rail (+5V, +24 V, ...) earns a pour of its own whenever many connections hang
off it -- the worklist the pour owns does not reach the router at all. On
this board that rule left 0 of 42 links to route instead of the 11 the
pre-pour baseline pretended were open; the correct routing decision after a
pour is often "none". A gate that binds harm but not necessity will wave
redundant routes through -- ask whether an open link is real before the
router touches it, and whether a pour should have owned it first.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_pours
# engine re-check on a converted board: kicad-cli pcb drc json ->
#   unconnected_items == 0 wherever a pour covers the pad
```

## A whole-line template marker must never sit inside a `<script>` element

The review template's build is marker substitution on whole lines. Placing a
marker *inside* an existing `<script>...</script>` — `PREP_MARKER` initially
lived on the tail line of the page's final inline script — is not a
substitution convenience but a parser-breaking position: the injected block
carries its own `</script>` terminators, so the browser closes the outer
script element at the injection's first terminator instead of the template's,
and the rest of the injected markup and script text lands outside the script
context with an `Unexpected token '<'` — or worse, no error where the leftover
text happens to be inert markup. The consequence measured on the prepared
page: the preparation blob, the renderer module and the review header all
failed to exist, while the syntax checker over *extracted* script bodies could
not show which block would break because the extraction regex itself split at
the same wrong terminator.

The rule: a marker whose replacement contains `</script>` (the preparation,
the GLB loader, any JSON blob) is replaced as a whole *markup* line, never as
a fragment inside a script element. Every marker substitution is then
verified both ways — nothing left in, and the substituted page's inline
scripts re-checked as the browser sees them, `<script type="application/json">`
blocks excluded. That re-check is what converts "the page loads" into a
contract, and it is cheap:

```bash
# extract inline scripts from the built page (skip application/json blocks)
# and node --check each one; any SyntaxError is a template defect
```

Companion laws learned in the same adoption, both measured on the serving
browser, not in a DOM parser:

- **Adoption failure is one crash deep.** `board_viewer.js` builds the pour
  net list into `#pour-nets`; when the page markup lacks that element the
  script throws and, being in the same script block as the workspace
  modules, `display_controls` never runs — the page loses sidebar, layout and
  face controls with no browser-visible reason beyond a console exception.
  A DOM-id contract must be checked element by element; a missing optional
  element is a page defect, not a module bug.
- **The workspace grid's `display:grid` is page CSS, not module CSS.**
  `display_controls.css` only sets `grid-template-columns` on
  `main.board-review-layout`; the sibling's board page carries the base
  `main{display:grid}` in its own stylesheet, so an adoption that copies the
  module but not the page rule renders the sidebar full-width above the
  board. Keep the base rule weaker than the module's (element/`body>main`
  selectors, never an id) so the adopted templates win.

## The model-rotation save surface repairs on the review server, revision bound

The sibling's rotation card saves each corrected model target as a durable
row on the review server, not as a file the reviewer ferries: `GET
/api/model-rotations?model=<sha>` returns `{board_sha256, model_sha256,
rotations: [{scope, item, angle, pivot, revision}], csrf_token}` and `POST
/api/model-rotations` writes one row per `(scope, item)` with
`expected_revision` — a stale expectation is a 409, never a silent overwrite,
and a save made against another model's bytes or another board revision is
refused (binding stands in for CSRF where the token cannot). The rows bind to
the currently served GLB by sha: a rebuild that changes the model starts its
corrections over, because a correction made against old model bytes says
nothing about the new ones. Implemented on this platform's review server
(`review/server.py`), stored per model under `review/model-rotations-*.json`
with an append-only log.

Two adoption traps measured on the served page while wiring it:

- `window.board3D.selectedRefs` is an **array property** in the sibling
  contract. Exposing it as a function from the adoptee's viewer reads
  `refs.length` as the function's ARITY (0) and silently disables the whole
  rotation card — no exception, just a dead form. The fix is a getter.
- The card's controller and the 2D findings modules share top-level
  bindings across separate `<script>` tags (script-level
  `let`/`const`/function declarations are a shared global lexical scope), so
  the 3D module can wrap `paintSelection`/`choose`/`focusFinding` — but only
  because those are declared replacable (`let`/function); a `const` wrapper
  target is a silent parse-order defect.

```bash
PYTHONPATH=src python -m unittest tests.test_review_server tests.test_review_views3d
# end-to-end on the served page: select one instance -> +90 -> 'Saved to the
# review database' -> Reload saved -> the row comes back (C DP probe)
```

## An exact via refusal is not a search failure -- relocate the via before refusing

The maze's raster proposes vias only at layer-transition cells, but
track-clear and via-clear are different thresholds: a cell 0.5 mm from a
foreign SMD land carries a track freely while rejecting a via (radius + gap),
so the exact gate killed whole routes whose legal via sat one lattice cell
away.  Measured on the 2-cartridge power rails: on a 0.7 mm lattice 81% of
the board is legal via space for the power profile, and yet +24V died with
`exact_via_clearance_rejected` at every transition it attempted; after the
relocation ring-search it accepted on the first round.  The fix is general,
not rail-specific: at each transition, if the cell is via-illegal, search
outward ring by ring for a lattice cell where the via is legal AND both
connecting legs are exactly clear, emit the relocated legs as polyline
points (so the final exact gates still judge them), and refuse only when
nothing legal is within reach (`via_relocation_failed`) -- emitting an
illegal via is never an option.  The reach derives from the profile
(diameter + clearance + 1 mm), so finer lattices reach as far as they must
and no further.

```bash
PYTHONPATH=src python -m unittest tests.test_maze   # ViaRelocationTest
# engine re-check on the bench: the previously failing +24V link accepts,
# verify refills, DRC unconnected count falls
```


The exporter's board shape is only as good as its outline closure -- and it
fails SILENT. Measured 2026-11-01 (cartridge trial, kicad-cli 10.0.6): a
cutout drawn twice on Edge.Cuts -- the 4.5 mm mounting hole exists both as a
board-level `gr_circle` and as an `fp_circle` inside its hole footprint
(`D4.5HOLE`) -- makes the renderer's shape assembly give up ("Board outline
is malformed") and export the outline's BOUNDING RECTANGLE: an L board
exports 6778 mm^2 instead of 5775, the 3D view shows a rectangle where the
2D board view shows the L, and nothing in the log says so beyond one
warning line.  Each drawing alone exports the L correctly (bisected: outline
alone 5774.9 mm^2, +U$1 alone 5774.9, +both 6759.3 -- the duplicate is the
failure, not the footprint, not the arc, not the zones: zones inside
footprints with the outline kept at 5759.2).  Fix at the derived-board
builder: drop the board-level duplicate when a footprint-carried shape
repeats its geometry (`review/derived3d.py::dedupe_edge_cuts`, the
footprint-carried copy is the design intent; it travels with the part).

```bash
# re-check: export the trial's bound board with and without the duplicate,
# read the body films' projected area against hand-computed L area
python scratchpad/glb_films_raster.py     # films area table; L=5759, RECT=6778
```

The exported frame and the page frame are MIRRORED, and only geometry
repair closes the gap.  The exporter maps pcb y to glb z with the same sign
(an L-with-hole probe board exports its body at glb z -50..0 mm); the 2D
board svg draws svg-y = -board-y (its own layout contract).  A mirror
cannot be undone by any camera rotation -- rotating 180 degrees flips BOTH
in-plane axes; the top view can never simultaneously read +x right and +y
up.  The conversion is geometry-level: negate z in every VEC3 position and
normal accessor (and their min/max) and every node translation, indices
untouched -- a mirrored closed solid keeps consistent winding, so rendering
needs no index surgery (`review/derived3d.py::mirror_gl_z`).  Baking is
also REQUIRED, not chosen: the viewing page flattens the model's vertex
data into merged meshes, so a root-node scale [1,1,-1] renders nothing
different while the loader still reports 'ready' (measured; and a wrapper
node level leaves the viewer's one-level instance discovery with zero
groups).

Corollary for anything reading the composed GLB back as board geometry
(2026-11-01): the served model carries the baked mirror, so **glb z =
- board y**, and a consumer that reads accessor-Z directly as the board
axis reads every position y-flipped.  The trial's pins-in-holes referee
did exactly that and reported 2 OK / 8 FAIL with 25-80 mm "offsets" on
models that were correct -- while the y-symmetric TE pads passed both
ways, which is how a frame error hides.  The referee normalizes the
frame once at load (`check_views3d.load_glb(mirror_correct=True)`); a
raw exporter-frame GLB stays opt-out-able.

Camera presets follow from the measured frame, not from algebra over
conventions.  With the mirror baked, the adopted viewer's top presets need
azimuth +pi/2 and the bottom presets -pi/2: measured by projecting board +x
/+y to screen-space per preset on the served page -- top then matches the
2D page's own top view (+x right, fiducial y=-7.5 at 15% from the top,
landmark-checked against the svg's own getScreenCTM to 0.3%); bottom reads
the page's bottom-face convention (+x left, +y up).

```bash
PYTHONPATH=src python -m unittest tests.test_review_derived3d
```

The model-rotation card's rows are page-consumed verbatim when the views3d
record carries them.  A producer that measured glb-space pivots from the
GLB it ships emits `rows` in its record; `prepare` threads them and the
page serves them instead of synthesizing honest-empty rows -- the card then
drives real pivots end to end (measured: select J4 -> +90 -> saved with
revision 1 -> zeroed).  A page that synthesized rows instead served
`position: [null,null]` and empty pivot lists: honest, but the card had
nothing to rotate about.
The chain is automated now, not a set of bench steps: `kfr review board3d
--root <project>` produces the whole thing from the review contract
(board sha verified, derive + outline dedupe, export, features, the
merger, the frame mirror, families sidecar, every placed occurrence as a
row -- modelled with measured glb-space pivots, the rest honest `missing
model`), writes review/views3d.json and re-pins the views3d input; the
next refresh hash-binds the produced bytes.  Mounting holes are measured
at the pad's absolute position (footprint at + the pad's own at, placed by
the clockwise-positive rotation law -- a mount tab's hole rarely sits on
the footprint origin; measured on
the trial board: the four mounting drills sit 6.25-10.8 mm off their
footprints' origins).  Oval and offset-form drills
are refused rather than matched to a ring: a ring cutout does not exist
for them, and a guessed match would open the wrong mask bore.

## The general router is Freerouting, and its DSN is a rules document (2026-11-01)

The maze (`autoroute/maze.py`) is the short-link/escape search it was written
as, not the general router; a board-wide open worklist belongs to Freerouting
(`autoroute/freerouting.py`, headless CLI, jar+java from the recorded assets in
`vendor/PROVENANCE.md`).  The session import and the two-truths gate
(grounded in `boards.import_ses` + `boards.verify`: unconnected strictly falls,
per-net clusters only improve, non-silk DRC objects stay at the measured
baseline) are the acceptance, never the router's own score.

What the DSN actually carries, measured on this import:

- **A netclass may declare a via its own board refuses.**  The DSN export pins
  the class's `via_diameter`/`via_drill` into `(circuit (use_via ...))`; a
  leftover KiCad-default 0.6/0.3 shape in the project's Default class made the
  router manufacture 31 vias that the board's own DRC refuses (min annular
  0.2032, min through-hole 0.35).  The repair is the project data (align the
  class to the board's practice shape 0.7564/0.35, whose annulus equals the
  min exactly), never the rule.
- **Specctra keepouts = the cutout shape only.**  The DSN export writes each
  Edge.Cuts cutout as a structure-level `(keepout "" (polygon signal 0 ...))`;
  Freerouting honours those (measured: routes stopped shaving the D4.5 hole
  once the keepout was inflated) but applies only its own ~0.15 clearance to
  them, and none at all to the `(boundary)` -- the board's
  `copper_edge_clearance` 1.016 has to reach the router as *inflated keepout
  geometry*: cutouts scaled by +0.864 (rule minus the router's working
  clearance), and the outline as a per-edge-quad band between the boundary
  path and its inward offset.
- **Keepouts bind only in the keepout position.**  Spliced elsewhere (after
  `(rule)`, inside `(placement)`, or mid-`(layer)`) they were dropped or
  corrupted the parse (measured: identical route 3 runs running; a mid-layer
  splice corrupted `(layer B.Cu)` while Freerouting still ran).  Insert before
  the first keepout the exporter wrote.  An inserted keepout must be checked
  balanced (every splice).
- **A keepout written as an inner contour alone fills the whole interior.**
  The "band" between the outline and its inward offset is an annulus; written
  as the inner ring's exterior alone, the router saw a fully blocked board
  ("the maze search algorithm could not be created", zero routes).  Kept
  un-merged per-edge quads are what binds.
- **Freerouting necks wires below the class width it was given** when
  squeezing escape paths (measured: 0.1142 mm, and 0.0762 mm in the next
  round, against the 0.1524 floor -- the jar's own DRC sees a clearance it
  accepts, the board's engine does not).  Two stops: the session is floored
  before import (widening only; `autoroute/dsn_keepouts.floor_session_widths`,
  reading the class rules and both files' resolution lines) and the headless
  config sets `"automatic_neckdown": false` with `"neck_width_um": 0` (the
  settings the sibling trial's config also pins).
- **A keepout polygon must be rewritten interleaved.**  The inflate pass
  regrouped coordinates xs-then-ys in one bench version: the polygons became
  bowties, silently -- the run completed, the routes crossed the hole, and
  nothing complained.  Interleaved pairs are what Specctra's rows are; the
  module's tests carry the shape.
- **The 2.5.0 jar opens its own GUI** on the desktop even under `-de/-do`
  (a window titled "freerouting.dsn - Freerouting v2.5.0" during a routed
  run; caught by watching windowed processes).  Headless comes from the
  recorded flags `--gui.enabled=false --api_server.enabled=false
  --mcp_server.enabled=false --profile.allow_telemetry=false` plus
  `--user_data_path` with a `freerouting.json` whose `profile.id` must be a
  valid UUID string -- an empty id crashes start-up ("Invalid UUID string").

## The task API must match the page by content, and the chain -- not the pointer -- names the current review

Two defects in one serving pass (2026-11-01), both silent until an HTTP
status was read from the live server:

- **The embedded literal must be parsed by content, not by its exact
  bytes.**  The task registry pinned `<script>const FINDING_REVIEW=..;`
  while the page emits `const FINDING_REVIEW = {..};` -- spaces, shared
  `DATA`/`FINDING_REVIEW` script block.  Never matched: `files.reviews`
  stayed empty, every `/api/tasks` call answered 404 and the page's
  assignment panel read "Assignment unavailable" forever -- on a page that
  was otherwise perfect and that a DOM check of ids could not catch.  The
  registry now walks script blocks and takes whatever assigns the blob,
  raising on unparseable JSON ("the task API refuses to guess the review
  identity").  An embedded-literal match is a contract like every `id` in
  the page: **verify it against the served bytes, not the template.**
- **Merged review id is not the role report id -- by design, and the page
  must serve the one the registry found.**  The merged findings report
  re-hashes itself, so assignments bind to a review id that no single
  role report carries; `tests/test_review_task_wire.py` asserts the two
  differ and drives the real producer -> registry -> store -> HTTP chain.

- **A successor publish follows the chain head, not the pointer's parent.**
  When a delivered page's review is regenerated out of band (merged report
  replacing the page's embed after the pointer was published), the
  pointer's `review_parent` stands one recorded successor behind and the
  raw parent -> current edge raises a legitimate `Conflict` -- but raised
  at server start-up it takes the whole serve down (measured: serve exit 2,
  task API gone).  The store's successor chain, not the pointer, is the
  authority for "the current review" (`require_current` already refuses
  saves on anything superseded); the publish therefore walks recorded
  successors to the living head and publishes head -> current, with the
  head reconstructed from the store's own rows (`reconstructed_from_store`
  -- the original page is not re-readable, so the self-hash cannot be
  recomputed; the stored review id was validated when first registered).

- **The carried finding subset must keep `stable_key`.**  `transfer.identity`
  prefers an explicit `stable_key`, and pairing is otherwise by identical
  identity keys -- a stored subset that dropped it could not pair a
  reconstructed generation against a report that names one (measured:
  `pairs = {}`, state carried to nothing).  For the same reason the
  findings upsert instead of ignore: an older registration that carried
  less must not orphan the pairing fields forever (the review id binds the
  content, so a re-register is the same truth).

- **Assignments are proven on the served page, not in the DOM.**  The
  check is `skills/design-review-page/scripts/review_task_flow_check.mjs`:
  assign to me / assign AI with instructions / ignore with message through
  the page's own UI, each asserted to survive a full reload via the page's
  own task map, with every touched row restored afterwards (the ledger
  keeps the history; the reviewer's queue is left as found).  Three
  measured traps in that flow: a page that loads over `file://` has no
  task API (the check needs the served `http://` URL); an ignored row
  leaves the default "active" view by design, so a note check must switch
  the state filter to `all` first; and a convergence helper that treats
  boolean `false` as settled reads its token snapshot before the page's
  fetch has delivered one -- wait on `? true : null`, never a bare
  condition.

The re-check:

```bash
PYTHONPATH=src python -m unittest discover -s tests -p "test_review_task_wire.py"
curl -w "%{http_code}" "http://127.0.0.1:8793/api/tasks?review=<merged review id>"
# -> 200 with disposition_api_version 2 and instructions_api_version 1
node skills/design-review-page/scripts/review_task_flow_check.mjs \
  "http://127.0.0.1:8793/preparations/<prep>/review.html"   # -> PASS + CLEANUP
```

## The work ledger counts without stopping — the sibling's one-hour cap was policy, not law

The predecessor's `finding_work.py` carries `LIMIT=3600` — a per-finding,
persistent one-hour budget where an exhausted budget raises "no further work
authorized" and only a new user budget re-opens it. Reading its own history
shows this was never an engineering discovery: the tool's own release note
records that the *reviewer set the cap explicitly*, it was scoped to their
batch ("Routing remains excluded until the user changes that scope" —
hardcoded there as `routing_detour`), and in their measured batch it never
fired (763 s total). It is a leash, and its owner held it.

Here it is decision, not import: **the ledger counts, nothing stops**
(2026-11-01). The port (`src/kicad_fusion/review/finding_work.py`) keeps
every ledger-integrity law and drops the cap: intervals, per-finding
seconds, outcomes with reason/next-step/evidence; one active interval per
review; a shared interval charges each member fully while allocated effort
divides it equally; the frozen report is publishable only when no timer is
open and honest that pre-ledger work is unmeasured ('unknown'); the
outbox is durable and idempotent by event id. A budget binds only where
`budget_seconds` is passed explicitly, and `--excluded-kind` is
configuration. The check that pins the decision asserts a FOUR-HOUR
interval accumulates and reports unrefused.

Generalization (this session's standing correction): when adopting a
constraining rule from a sibling, first ask whether their *user* set it for
*their* scope. The portable value is usually the mechanism, not the policy
it encodes.

Re-check:

```bash
PYTHONPATH=src python -m unittest discover -s tests -p "test_review_finding_work.py"
curl -s "http://127.0.0.1:8793/api/finding-work?review=<merged review id>"
# -> {"frozen": true, "open_intervals": [], ...} — the read-only surface
```

Campaign result (all numbers engine-measured): unconnected 23 -> 0 by the
tool campaign's own copper, no adopted routes (non-silk DRC floor held at
5 throughout, vias 5 -> 23, segments 31 -> 285, all legal shape after the
class repair).
The general router closed 23 -> 7; the last seven closed on short-link
maze work: a +5V splice the general router necked, three GND fill-island
joins, a DT1_ENC_A+ run, and one contact via (laws below).  The designer's
own routed board of the same design (identical placements, 17/17,
completes at 0 opens) had been adopted wholesale first -- his routes were
replaced after he rejected adoption and required the tool's own solution;
two measured laws come off that attempt anyway: (a) partial adoption
collides -- routes chosen by two different optimizers cannot share
corridors (non-silk 5 -> 43 the moment his routes joined mine, and his
own board is complete without them); and (b) preserve the designer's
saved pour fills -- the engine refill re-spokes a pad his copper sits
near (J3 GND pad 3 dropped to 1 of 2 spokes under refill, in his own
review too), so the trial's judgement ran without the refill and the
finding is disclosed in the review instead.  An instrument run (a big probe
rectangle that must be obeyed or not, never kept) showed the band works
before the honest run replaced it; its accept wrote the live board and the
bench restored from its own `prev` copy, sha-pinned in the result json --
an accept path touching the live board never shares a run with an
instrument.

Two final laws from the last opens, both instrument-measured on the trial
board (place3 stage, `gnd_graph.py` -- the graph's component count
matching the engine's ground findings exactly):

- **A\* with no node cap that exhausts a fixed expansion count is an
  unreachability proof, not a slow search.**  Both seeds of the pour
  straggler's stitch expanded ~470k cells inside the time budget and
  returned `search_budget_exhausted`; the correct reading is that the
  goal is unreachable in the obstacle model -- the island was fenced on
  every face (B.Cu by a fan-out bundle whose clearance rings close the
  north face, F.Cu by four long-haul walls spanning the whole band),
  which the fence instrument (`gnd_cutter.py`: per-carver distances to
  both pours and to each endpoint) shows plainly once listed.
- **A fenced same-net fill island is repaired by one contact via, not a
  route.**  No pathfinder can thread a fully fenced island, but no track
  is required: one via inside the island joins it by contact -- the
  annulus touches the B.Cu island fill, the other side must land inside
  the F.Cu ground world (one connected fill, checked geometrically at
  the site).  Site rules, all conservative since the gate still measures:
  land >= via radius beyond every foreign-net segment/pad land on either
  layer, hole-to-hole >= 0.2 from drilled pads, via land >= the board's
  edge rule from Edge.Cuts.  Measured: engine 2 -> 1, graph components
  2 -> 1, non-silk held at 5, clearance headroom 0.303 at the chosen
  site.  It is the only stitch that cannot collide, because it carries
  no corridor at all.

The review platform's findings envelope is its own small contract:
`routing-findings.json` carries `findings: [{id, title, kind, severity,
status, references, side, score}]` with `id` a stable string 1..180 chars
and `references` a LIST (null crashes the prepare's identity mapping,
review/transfer.py), and `review_id` = sha256 of the report sans the id
itself (self-hashed; any later edit recomputes it, else "Invalid review
fingerprint").  An empty `findings` list means "nothing beyond the engine
DRC", not "the board is clean" -- the DRC report rides beside it.
Spawns stay invisible: every KiCad child goes through `env.run_hidden`
(`CREATE_NO_WINDOW`); two heavier isolations were measured and rejected
here -- an isolated Windows desktop *object* breaks KiCad's binaries (the
child exits `0xC0000142`, DLL initialization failed) and numbered virtual
desktops cannot be pinned for spawned children through a documented API.

Re-check the headless + keepout behaviour:

```bash
PYTHONPATH=src python -c "from kicad_fusion import env; print(env.kicad_version())"  # no window
# run a probe keepout: KEEPOUT_PROBE=1 <the bulk driver> -- score must move
# off the unprobed run; a keepout the router obeys silently is no instrument
```

## Routing practice, adopted from the predecessor (2026-11-01)

Their measured doctrine, transcribed board-neutral into
`skills/kicad-pcb/references/routing-practice.md` (source in PROVENANCE);
the six laws the adoption was judged on, each with its measured example and
its re-check:

- **Bar a corridor at a large shell/mounting land and revert the whole
  network on the first shell-pad finding.** The router's copper model
  under-models big PTH shell lands, so a corridor "passes" the router's
  path check and still violates the engine's DRC — the same corridor
  re-offended three separate maze joins there before being barred. Revert
  the whole detour network (exact width-class identification), never single
  segments; patching leaves the same corridor preference to re-offend.
  Re-check: fresh native DRC on the accepted copper along every corridor
  that comes within one land of a shell/mounting pad; `kicad-cli pcb drc`
  on the staged board is re-run before acceptance either way, so the gate
  itself is the re-check.
- **Join same-net groups by nearest-pair agglomeration, not to a "main"
  group.** Joining stragglers to the single largest group stalls them
  against the whole board span (81 pending after 28 closures); joining the
  two closest groups keeps the same-layer direct hop and merges plane
  islands. Merges count, not which group is main. Re-check: per-net group
  counts with ONE filled-connectivity audit method, before vs after.
- **Reserve the returns before rerouting around them.** A signal-induced
  island repair after routing was harder than reserving its return first
  (the ordering lesson); an accepted pass that severs a ground neck is
  refused even at a lower total open count (one signal was withdrawn and
  its ground reserved, then the signal re-routed). Re-check: filled-ground
  membership on the refilled stem for every touched net + the island-stitch
  reconciliation pass.
- **A plane-pour layer is never in a signal maze's layer set.** The maze
  takes an "empty" plane as a free lane, and the next refill slits the pour
  into islands (3,600 plane segments from one pass there; measured here the
  same way in the campaign: fills are world nodes, maze layers are signal
  copper only). Re-check: `tools/`-side fence instrument (gnd_cutter.py in
  the trial tree) or a fresh refill group recount after every pass.
- **Verify routing passes by recounting groups on the FRESH refill** — not
  per-join monitoring against the source stem's fills (copper added by the
  running pass is invisible to it; a pass can slit pours and report 0
  reverts). And refill churn is not a regression: a pending-group count can
  RISE after refill while the true open-connection count falls — compare
  audits within one method and state. Re-check: the filled-connectivity
  audit (`gnd_graph.py` in the trial tree) on the refilled board, before
  and after.
- **"Unroutable" is a claim only after a blocker inventory.** Strategy set
  (blocker inventory ~4.5 mm with kind/layer/net/distance, legal via census
  by radius/angle with the router's clearance model, single-layer maze
  reachability to each legal via, multi-layer coarse-first attempts), roll
  back, bind to the stem digest, then hand the corridor-opening options to
  the user — never widen a clearance or accept a detour to make the join.
  Re-check: this here engine's A*-exhaustion law (the measured
  unreachability proof in the routing-campaign section) is the local form
  of the same discipline.

The remaining sections of that reference (exchange preservation, filled
connectivity as the finishing check, shove/bounded repair, the manual
revision lessons) carry their own measured numbers; adopt them as the areas
get touched — tier-3 rows.

## A spawn borrows its hardening masks for the spawn, and keeps nothing

Task 2.4 (2026-11-01), measured on real child processes via
`env.run_hidden(..., crash_dialogs_suppressed=True, kicad_config_home=...)`:

- **`SetErrorMode(0x8003)` is borrowed for the spawn, then restored.** The
  child inherits its own copy of the error mode at creation; if the parent
  restored nothing, the calling process (and its other children) would
  carry the mask forever. The wrapper sets the mask, spawns, restores —
  asserted bit-for-bit: the parent's mode after the call equals its mode
  before.
- **The clean-zero default was an unmeasured assumption.** The first test
  asserted a default child's `GetErrorMode()` has no 0x8003 bits; this
  session's process tree already carries bits 1|2 (3) at every depth —
  inherited, not ours. The honest assertion is the DELTA against the
  caller's current mode plus the open-file bit (0x8000) as the
  distinguishing marker. A default is a measurement, not a constant.
- **A spawned KiCad engine needs its own `KICAD_CONFIG_HOME`/
  `KICAD_DOCUMENTS_HOME`** — pointed inside a campaign-local directory —
  or it reads and writes the user's KiCad profile. Asserted through a
  child that prints its own environment.

Re-check:

```bash
PYTHONPATH=src python -m unittest discover -s tests -p "test_env_hardening.py"
```

## The build's publish walks the pages' merged reviews, from the chain head (2026-11-02)

`kfr review refresh`'s publish (review/build.py `publish_review`) bound the
findings ROLE report's id; the live 2K-Cartridge refresh then hit the chain's
already-superseded edge (an earlier generation had published role → merged)
and raised Conflict on every retry. Two laws, one fix:

- **The pages' merged reviews are the publish target** — assignments bind the
  merged id, and the chain's nodes carry merged ids from every page that was
  served. The role report is only the fallback for pages embedding no
  `FINDING_REVIEW`.
- **`register_successor_from`, not `publish_successor`, publishes the edge** —
  the pointer's parent can stand behind recorded successors; walking to the
  living head is what the server's serve path already does (2026-11-01). The
  same law now holds on the build path.

The regression test drives the exact measured shape: a store whose role id
already has a successor edge, a pointer page embedding the merged review, and
an assignment that must carry past both to the next merged review.

```bash
PYTHONPATH=src python -m unittest tests.test_review_task_wire
```

## `merged_findings` normalizes a copy — a role report's stored self-hash binds its bytes

Measured 2026-11-02: the merged report's row normalization (`gap_mm`/
`overlap_mm2` honest nulls) mutated the input reports' finding rows in place;
the role report's stored `review_id` (its own self-hash, the register law)
no longer recomputed, and every later `register(role)` died on "Invalid
review fingerprint". The merge normalizes a **copy** (`dict(f)` per row) —
caller-owned reports keep their stored bytes.

```bash
PYTHONPATH=src python -m unittest tests.test_review_task_wire
```

## Fusion's faceted B-reps refuse sections; the plan shadow does not (2026-11-02)

Measured on the M8 connector's STEP: OCCT plane-sectioning of its
tessellated B-reps produced 108 degenerate sequences (9 696 points, longest
0.36 mm over 501) and slab-Common at seven heights fragmented too — there is
no plane at which a clean outline section exists. The method that worked for
every family instead: mesh (`BRepMesh_IncrementalMesh`), project every
triangle's three nodes to x/y, shapely-union — the union of projected
triangles IS the body's plan silhouette for curved, faceted or prismatic
geometry, with no polygonization step left to fail. Small solids (pins,
lands: max plan dim <= 8 mm, min <= 3.5 mm) are not drawn; they are the
frame *referee* — mapped through the def-frame law onto a board, every one
must land on its anchor's copper pads within 0.05 mm and at least half the
pads must be covered, because an x-symmetric pad row cannot prove a frame.
Thin films (dz <= 0.1 mm) that land off every pad are swept-in fiducial
plates, not frame errors — tolerated with a count; pins there are never
tolerated. The instrument lives at
`src/kicad_fusion/emit/fab_outlines.py`; its fp_text note matters for any
one-shot reader: a footprint's *reference text* lives on F.Fab in every
real board, so Fab-graphics detection must look at drawn
`fp_poly/fp_line/fp_circle/fp_rect`, never at layer-attribute strings.

```bash
PYTHONPATH=src python -m kicad_fusion.toolchain fetch ocp_bindings   # once
PYTHONPATH=src python -m unittest tests.test_emit_fab_outlines
```


# Fab outlines reconciled: the repo instrument reproduces the trial referee ring-for-ring (2026-11-02)

The generalized lift (`src/kicad_fusion/emit/fab_outlines.py`, run on the
trial's pre-write board `2K-Cartridge.pre-fabbody.kicad_pcb`) matched the
trial one-shot's archived record exactly — referee 4/6 (SACC), 10/12 (TE),
12/12 + 2 foreign films (B10B), 6/6 (B4B) — and after `--apply` on a scratch
copy, all 10 written `fp_poly` rings matched the live board's
vertex-for-vertex (0 vertex diffs > 0.011 mm across 10 rings). The lift is
provenance-clean, not approximate.

## A malformed secondary const never bricks the page — strict on Findings, skip on Component (2026-11-02)

Measured: the legacy component const was a JS object literal (unquoted
keys, e.g. `{domain:"components", review_id:'kct-trial-…'}`), while the
registry parses every embedded `const` by content as JSON. The refusal
that was in place — "the task API refuses to guess the review identity" —
raised on ANY unparseable blob, and so aborted the whole page parse:
every refresh, serve and `review status` of that generation died, not
just the dead component queue. The law now: the PRIMARY
`FINDING_REVIEW` stays strict (it binds review identities; guessing
there is the dead wire); a malformed `COMPONENT_REVIEW` — a surface the
findings chain never binds to — is skipped with no raise, which is
exactly a dead component queue and must never stop a refresh or the
chain walk. One more shape to know: the registry takes the FIRST
assignable const per `<script>` block, so a block must lead with the
const that matters (the producer writes them in separate blocks).

```bash
PYTHONPATH=src python -m unittest tests.test_review_task_wire
```

## A gate with no checkable clause is a permanently pending gate (2026-11-02)

Measured on the trial: gate `G0` "Source and identity" sat `pending` with
`checks: 0` — the policy defined one check only (DRC, G2), and no check mode
could verify identity at all, so the workflow never closed and the order
package's engineering-readiness stayed False forever. The fix generalizes
the binding proof the pipeline already performs into a check: mode
`fresh_identity` re-hashes every declared input against its pin at build
time; any moved copy is a failed row, not a pass. When defining a workflow
policy, every gate needs at least one check whose mode the runner can
execute — a gate nobody can satisfy is the same class of dead wire as the
2026-11-01 registry miss, just slower: it fails by never ending.

```bash
PYTHONPATH=src python -m unittest tests.test_review_build
```

## A serve restart re-joined the chain: the secondary-surface guard has two doors (2026-11-02)

Measured live: a serve restart (its `make_server` initial registration loop)
registered the page's SECONDARY review (the component queue, own identity)
as a successor of the chain parent — the component queue became the findings
chain's HEAD, every assignment 409'd ("Review state changed in another
view"), and the repair was a hand-deleted chain edge. The primary-only
successor law existed at the OTHER registration door (`current()`) but not
at `make_server`'s initial one; the regression test only queried edges from
the SOURCE review and was blind to the wrong edge the successor WALK had
created (merged → component). Both doors now carry the guard, and the test
asserts — by walking — that the primary REMAINS the head at serve
registration (the strengthened test was proven to catch the bug when it
was deliberately re-introduced).

```bash
PYTHONPATH=src python -m unittest tests.test_review_task_wire
```

## The instruction channel's edit law (measured 2026-11-02)

Instructions are recorded once and survive ownership changes (an
instruction-staged row may sit `unassigned`); but an `edit_only` clear
belongs to the AI owner — a clear under any other owner is a 409. A cleanup
(or any tool) that must remove a message sitting under a foreign owner
claims it first: one non-edit-only post with an empty message sets owner
`ai` and clears; the next pass may then edit or unassign. The review flow
check's restore carried this law (and hit the 409 twice before it was
encoded).

## Serialization is not copper — route evidence compares geometrically (2026-11-02)

Adopted to the review choice transfer (row 1.10, from the source project's
newest implementation): route-detour evidence is compared after geometric
normalization — collinear continuations merged, direction emitted
endpoint-order-invariant, endpoint serialization artifacts (wire index,
split flags, x/y attributes) dropped, and every finite float rounded at 9
decimals, since below 1e-8 mm the numbers are serialization noise, far
under any CAD or manufacturing tolerance. A Ignore decision never reopens
because an exporter split a collinear segment or drifts an atom. Incomplete
evidence (segments that cannot parse) keeps the noise floor but gains no
geometric leniency. And a net with SEVERAL detour branches is matched by a
unique physical endpoint pair only — never by broadcasting one branch's
decision to every finding on the same net (the mapping falls back to
endpoint matching after the identity(net) pass leaves pairs unassigned).

```bash
PYTHONPATH=src python -m unittest tests.test_review_transfer
```


## Generalized exchange: scoped proofs and an engine-checked STEP frame (2026-11-02)

The saved-project exchange is now available through `kfr exchange`, with full
hierarchical path auditing/repair under `kfr project-links` and independently
checked assembled exports under `kfr step`. [Usage and scope](exchange.md) names
all input contracts and remaining unverified stages; [provenance](../vendor/PROVENANCE.md)
pins the adopted source bytes, including an in-progress via-layer regression.

A wrong root/sheet prefix with the correct final symbol UUID passed the earlier
suffix-only audit. The full-path regression now rejects it, accepts the repaired
path, and checks that every other board byte remains unchanged. This is a
structural identity proof; it does not replace an actual native Update PCB run.

The optional STEP integration test ran against KiCad 10.0.6 and OCP 7.9.3.1 on a
synthetic board carrying one model and one cutout. Its first run rejected the
fixture's mistaken expectation that STEP Y equals PCB Y. With origin (0,0), the
20 by 10 mm board occupies STEP bounds (0,-10,20,0); the PCB cutout probe at (3,3)
becomes STEP (3,-3). Correcting the expected coordinate frame made the test pass;
placing a probe in solid material and requesting a missing component still fail.
Bounds are not whole-outline equivalence, and a probe is not a hole-profile audit.

Re-check:

```powershell
$env:PYTHONPATH = 'src'
python -m unittest tests.test_exchange_workflow tests.test_roundtrip_readback tests.test_roundtrip_overlays tests.test_step_verification
# Set KFR_KICAD_ROOT and fetch the bindings (toolchain fetch ocp_bindings) to run the native check:
python -m unittest tests.test_step_native
```

Capture with changed files reports exit 5 while retaining the full intake.
Supported candidate preparation reports exit 6, with native DRC, forward
conversion, editor update, Fusion acceptance and manufacturing approval still
unverified. Unsupported fields block the entire transaction rather than silently
publishing its supported subset.


## Wired source supply annotations must not become implicit KiCad nets (2026-11-02)

A hidden source supply symbol was reused with different instance values. The
conversion retained its hidden power_in pin, so KiCad joined separate rails by
the library pin name despite correct explicit wires and labels. Removing only
that electrical hide flag in the adapter restored all 88 source terminals on
the measured trial; no pin type or name/number graphic visibility was changed.
The physical 17-footprint project then passed full hierarchical identity and
native schematic-parity checks, with zero opens. ERC still reports undeclared
power drivers; that is separate electrical intent, never a reason to retype pins.

A second instrument distinction: KiCad's PCB-oriented s-expression netlist omits
schematic-only annotations, while its XML export retains them. Once package-less
source devices were correctly marked off-board, the former omitted 24 terminals.
The adapter now checks XML against the complete source multiset instead of
filtering those terminals out of the expected truth.

Re-check: `python -m unittest tests.test_import_repairs`; run
`python -m kicad_fusion.emit.linked_import --config <data.json> --out <new-project>`
with the pinned engine for native evidence. The whole report remains bound to
its source/model/configuration hashes.

## A relative STEP output path must survive the engine's working directory (2026-11-02)

The first real-project export used a relative output directory while the engine
ran beside the board. Its output path was consequently interpreted relative to
that board directory, and the readback correctly failed to find the requested
STEP. Resolve input/output paths before changing the child working directory.
The regression covers this explicitly and the repaired real-board export then
passed independent model/body/cutout readback.

Re-check: `python -m unittest tests.test_step_verification`.


## Both findings tables must use the registered merged queue (2026-11-02)

The main board panel worked while the secondary release table repeatedly queried
an unregistered role-report ID. Its controls now use the merged display review
identity, retaining the source report ID only as evidence. Assign/Ignore actions
also read their current revisions; hardcoded zero revisions rejected legitimate
updates. Re-check: `python -m unittest tests.test_review_secondary_table`.

## Published directories must inherit the project's Windows permissions (2026-11-02)

A STEP export passed native/OCP checks and served correctly, yet another project
account could not read its verification file. A private TemporaryDirectory ACL
survived publication by rename. The existing review-builder pattern is the right
one: create a same-volume staging directory with ordinary inherited permissions,
then rename its completed child. `io.staging_directory` now supplies this to STEP
export and saved-project intakes/return candidates. The existing generated STEP
folder was restored to its parent permissions; every byte/hash stayed unchanged.
Re-check: `python -m unittest tests.test_step_verification tests.test_exchange_workflow`
and the optional native STEP test. No CAD rule or verification severity changes.

## A general-router pass on a stripped board: what moved the count (2026-11-03)

Measured on a 2-layer, 17-connector board stripped to bare (pour outlines kept,
GND on both faces), all numbers engine-measured on the refilled board:

- **The router's ground ring must clear the pour's thermal gap.** A 0.4 mm
  spoke ring under a 0.5 mm `thermal_gap` let routes into the spoke corridor:
  two GND pads came back `starved_thermal` and the gate refused the pass
  (32 -> 7 opens, non-silk 0 -> 2). Deriving the ring from the pours
  (`thermal_gap + min_thickness + clearance` = 0.805 mm,
  `autoroute.campaign.spoke_corridor`) gave 32 -> 10 with non-silk held at 0.
- **Repeated passes converge, then stall:** 32 -> 10 -> 6 -> 5 with 8, 20 and
  50 router passes. The last open of a poured net was a 17.6 mm^2 B.Cu island
  touching one SMD ground pad; one gated contact via closed it
  (`kfr stitch-islands`, 5 -> 4); the other five islands' vias were refused.
- **Doctrine's priority staging was worse here:** encoder pairs first closed 11
  of 12, then analog 2 of 4, motor 1, supply partly, ground 0 -- 13 opens,
  against 5 for one unstaged pass. Order is board-dependent; measure it.
- **A human route of the same placement closed all opens** by putting the
  signals on the face of the SMD connectors (B.Cu, one via each near the
  through-hole connector) and power mostly on F.Cu; the tool's pass put an
  83 mm signal run on F.Cu through the corridor the last three nets needed.
  Layer assignment per net class is the next lever, not more passes.
- **The short-link maze closed none of the last four** (three candidates did
  not lower the engine count; one exhausted its budget).

Re-check: `kfr autoroute <bare board> --profile <profile> --work <dir> --out <board>`
twice, with a fixed `ring_margin_mm: 0.4` and without it; compare `campaign.json`
`clauses` and `candidate-drc.json` types.

## Closing the last links: what moved a stalled board from 4 opens to 0 (2026-11-03)

Measured on the same 2-layer board as the section above (single Freerouting
pass + repeated passes stalled at 5; one contact via made it 4).  Each item
below is what changed the engine count; every step was gated (opens strictly
fall, non-silk DRC held, no net's clusters open).

- **The general router and the maze are the wrong tools for the last links.**
  Freerouting stalled (50 passes: 6 -> 5), the short-link maze closed none of
  four in 29 min.  KiCad's own push-and-shove router (``native/pns``, built
  from pinned 10.0.6 source, ``kfr pns-links``) closed three.  It already
  existed, measured, in the sibling checkout -- the cost of not looking there
  first was most of the session.
- **A closed link that cuts a pour is not a refusal, it is half a move.**  The
  +24V and two encoder links connected, but their bottom (B.Cu) copper split
  the GND pour into stranded pieces, so the count did not fall and the gate
  refused them.  Route + gated contact-via re-stitch, judged as one move,
  accepted them (4 -> 3, 3 -> 1).
- **Escape vias must be placed on legal sites.**  20 of 24 straight-line escape
  vias were refused "Via waypoint blocked"; snapping each to the nearest site
  the maze model's exact ``via_clear`` accepts made the escapes routable.
  (Even then, "blocked" can mean the *leg* to the via is blocked.)
- **Through-hole ends may start on either face.**  The human route left the
  through-hole connector on top (F.Cu) and dropped to bottom (B.Cu) with one
  via; allowing that start face is what the two closed encoder links used.
- **The last link needed space, not search.**  DT3_MOT-U failed 44 native
  attempts; ripping one blocker (the net with copper in the straight corridor),
  routing the target first and re-routing the ripped net closed it
  (``kfr pns-ripup``; the first blocker tried, +5V, came back with 3 opens and
  was refused).  Freerouting's own rip-up on an unprotected DSN gave up in 2 s.
- **Aim at another connected group, not the nearest pad.**  For a pad-to-track
  open, the nearest same-net pad was already in the source's group (the route
  joined nothing); ``boards.cluster_members`` names the groups.
- **Connectivity gates pass bad copper.**  The complete board carried 332 mm
  of excess over a 45-degree reference, 7 notable detours and one redundant
  +24V loop (a native route laid beside an old stub), against 60 mm, 0 and 0
  in the human route of the same placement (``verify/route_quality.py``).
- **Review-page contract facts:** top-level ``bounds`` are authored in board
  coordinates (``review/prepare.py`` projects them once, and now re-hashes the
  merged review afterwards -- before, any finding with top-level bounds failed
  registration "Invalid review fingerprint"); every finding needs a ``bodies``
  list, or the board view does not start.

Re-check:

```bash
python -m kicad_fusion.verify.route_quality <routed.kicad_pcb> <reference.kicad_pcb>
kfr pns-links <board> --profile <profile> --work <dir> --out <board> --publish-root <playground>
kfr pns-ripup <board> --net <net> --profile <profile> --work <dir> --out <board>
```

## Detours are fixed with a via; loops with one gated branch delete (2026-11-03)

Measured on the complete (0-open) board of the two sections above, every step
gated (opens unchanged, non-silk DRC held, no net's clusters opened, no new
loop, net strictly shorter):

- **Re-routing one detoured net with vias allowed shortens it a lot.**  Rip
  the net, let KiCad's router try every variant (direct both ways, via
  escapes on snapped legal sites, through-hole ends on either face), keep the
  *shortest* gated candidate (``kfr pns-shorten``): DT3_ENC_B- 184 -> 89 mm,
  DT3_MOT-W 99 -> 60, DT3_ENC_REF+ 103 -> 78, DT1_ENC_B+ 147 -> 121 -> 98
  (second pass).  The first successful variant is usually not the shortest;
  ranking all candidates by length is what made the difference.
- **Shoving moves the detour, it does not remove it.**  Total excess fell
  332 -> 259 mm, but the detour count stayed at 7: shoved neighbours (here a
  2K_B pressure signal, 22.8 mm reference -> 42.7 mm) became new detours.  A
  shorten pass must re-measure the whole board, not just the net it touched.
- **A redundant loop is removed by deleting one branch, longest first.**  The
  +24V double trace was two 4.4 mm branches between the same nodes; deleting
  one kept the net connected (by construction) and the gate accepted it
  (``kfr remove-loops``, loops 1 -> 0).  Branches under 1 mm inside a pad are
  graph artefacts, not copper loops, and are skipped.
- **Most detour sections end on a via or junction, not a pad**, so pad-to-pad
  section re-routing rarely applies; a multi-pad net is ripped whole and its
  pad pairs re-linked (this net first), kept only if it got shorter.
- **Intermediate boards are not checkpoints.**  A ripped board (temporarily
  open) or a candidate that is later refused must not emit
  ``checkpoint.verified``, or the progress KPI reads a regression; nested
  calls use the undecorated functions (``fn.__wrapped__``).
- **Do not edit the package while a publish runs.**  The review build hashes
  every file under ``src/kicad_fusion`` and refuses to publish if one changes
  mid-build ("Tool changed during build") -- an integrity guard, not a bug.

Re-check:

```bash
kfr pns-shorten <board> --profile <profile> --work <dir> --out <board> --publish-root <playground>
kfr remove-loops <board> --work <dir> --out <board> --publish-root <playground>
python -m kicad_fusion.verify.route_quality <board-before> <board-after>
```

## Freerouting's layer directions decide the copper quality (2026-11-03)

Freerouting 2.5 picks per-layer preferred directions from the board's aspect
ratio when none are given: a board wider than tall gets the top layer
horizontal and the bottom vertical, with a cross-direction penalty -- which
pulls long horizontal runs onto the top.  Measured, same bare board, same
single pass, only the directions changed (``autoroute_settings`` in the
profile: bottom horizontal, top vertical, costs 1/2, via cost 50):

| | defaults | bottom horizontal, top vertical |
|---|---|---|
| opens after the pass | 32 -> 10 | 32 -> 12 |
| excess over the 45-degree reference | 261 mm | 78 mm |
| notable detours | 4 | 1 |
| vias | 11 | 8 |

A third of the excess for two more opens; the human route of the same board
put its signals on the bottom too.

Writing the setting into the DSN is fragile in two measured ways
(``campaign.add_autoroute_settings`` defends both):

- the ``(autoroute_settings ...)`` block must come **after** the
  ``(layer ...)`` blocks (a ``layer_rule`` names a layer; before them the run
  terminates, exit 1, no session) and **before** any ``(plane ...)`` block:
  ``Structure.java`` (v2.5.0, lines ~1009-1014) reads it only while no layer
  structure exists yet and otherwise neither reads nor skips it -- the scanner
  runs off inside it and the rest of the file is lost (0 pins, 1 net, nothing
  routed, exit 0);
- the phase switches must be explicit (``fanout``/``autoroute``/
  ``postroute``): with the block present and no ``(autoroute on)`` the router
  completed without routing a single wire.

Check what the router actually used in ``freerouting-result.json``
``settings_snapshot.layers`` -- not in the DSN you wrote.

## Where a native-router pass spends its time (2026-11-03)

Question: would a native Windows build of the push-and-shove adapter be much
faster than running it in WSL?  Measured, not estimated: `pns.route` now
writes a per-phase split beside every adapter report (`try-NN/timing.json`)
and emits it as `autoroute.pns.call` spans; board judging is timed as
`autoroute.pns.measure`.  One `pns-links` pass on a two-layer playground board
(65 calls, 448 s wall, 5 → 1 opens, non-silk DRC 0 → 0):

| part | total |
|---|---|
| binary re-hash in WSL (`resolve`, once per call) | 8.1 s |
| `wslpath` mapping | 6.2 s |
| routing calls, wall | 30.1 s |
| — of which WSL process start | 2.4 s |
| — virtual display, process start, board load and save | 16.5 s |
| — routing (`routing_ms`) | 11.2 s |
| board judging on Windows (verify + DRC) | ~87 s |
| not attributed (per-trial project copies, cluster and quality analysis) | ~300 s |

So WSL costs at most ~30 s of 448 s; a native build would not change the
pass time materially.  The first cold call's re-hash took 2.4 s (WSL start).
The unattributed Windows-side time is the next thing to measure, before any
optimisation.

Re-check: run any `kfr pns-links` pass, then sum `timing_s` over
`<work>/try-*/timing.json` and compare with the pass span in the event log.

## The 2D review view drew every board upside down (2026-11-05)

Follow-up (2026-11-19): the native 3D generator had retained its compensating
Z reflection after this 2D fix. It reversed silkscreen text. `review.board3d`
now preserves native GLB geometry and uses `[x/1000, 0, y/1000]` selection
pivots. Earlier recommendations here to mirror native GLB output are superseded.
Re-check: `python -m unittest tests.test_review_board3d`; the browser schematic
probe with `--component-selection --native-frame-check` checks both face axes
and captures silkscreen for visual inspection. Correct transform arithmetic and
matching centres alone did not detect the handedness error.

The board blob (`review/boarddata.py`) is in KiCad's own frame -- origin-shifted
millimetres, y pointing down -- but `board_viewer.js` also flipped y
(`scale(1 -1)`), so the top face showed as a vertical mirror of the PCB editor.
Matching hashes and matching copper multisets (127 top / 169 bottom segments,
21 vias, 2 pours on one board) did not reveal it; only a picture did. Silk text
was also never positioned (all of it sat at the board origin). Fixed by drawing
the top face unflipped, mirroring x only for the bottom face, and positioning
`.silktext` like `.reference`.

Re-check: `kicad-cli pcb export svg --layers F.Cu,B.Cu,Edge.Cuts --mode-single
--fit-page-to-board --exclude-drawing-sheet` of the bound board, then
`node tests/browser/probe_2d_all_copper.mjs <served review url>`; the two images
must have the same orientation.

## Signal groups route as bundles: what made the shape match a hand route (2026-11-07)

A net-by-net router (Freerouting, KiCad's push-and-shove router in any of four
connector orders) let every net take its own path: on the cartridge board the
best ordered run kept 4 opens and 505 mm excess over the 45° reference
(`routing/tournament-4/tournament.json`: right 4 opens/505 mm, left 6/651,
bottom 6/694, top 8/773; none beat chain-directions at 1 open/172 mm). The
reference hand route instead runs each encoder group as tight parallel
tracks on the bottom face, connector to connector.

`autoroute/groups.py` finds the groups with no names: nets that join the same
set of components (poured and power nets excluded). The cartridge has two,
J1→J4 and J2→J3, six encoder lines each. `autoroute/bundle.py` routes each group
as one wide maze track whose width is the whole bundle, then splits it into
parallel lines at `width + clearance`. Each step below was measured on the
rendered board, not inferred:

| change | written / 12 |
|---|---|
| trunk end along the corridor | 0 — the end sat inside a one-row connector's pin row |
| real pad outlines (lands are 6 mm long) | 0 — then two maze bugs, below |
| all lines first, then fanouts | 3 |
| trunk on a face both connectors' pins reach | 4 |
| square exit only when its convergence funnel is empty; else staircase | 6 (the "−" line of every pair) |

The **staircase**: when the bundle runs beside a pin row (no room to leave
square — a second connector row sat 4.6 mm below), the pin furthest along the
travel takes the line nearest the row, and every line starts under its own
pin. That is the hand-routed form. The remaining "+" lines end in the far row
of a 2×5 header and need a via each, as in the hand route. They are still
open.

Two defects in the shared maze model (`autoroute/maze.py`), found by this work
and fixed with regression tests in `tests/test_bundle_routing.py`:

- only `gr_line` was read as outline, so a board with one rounded corner had a
  band of y where every point counted as off the board (the parity test ran
  through the gap);
- a written track's net-table name kept its quotes, so after re-parsing the
  router treated its own track as a foreign net and blocked its own fanout.
  This hits every multi-step maze pass on an inline-net (KiCad 10) board,
  including `links.close`.

**A wider second fanout search** with time for a via (6 mm window, 90 s)
reached the far-row REF+ pin of both groups: 8 of 12 lines. The step went from
about 5 to 20 minutes, mostly in failed retries.

**Bundles first, then the existing chain** (`kfr route-board`, bundle step on;
this run used the earlier 5-of-12 bundle code):

| step | opens |
|---|---|
| bare | 32 |
| bundle | 27 |
| general router, 8 / 20 passes, bundles protected | 6 / 5 |
| KiCad push-and-shove links (two runs) | 2, then 1 |

The last open was a gap between two track pieces of one supply net, with no
pad. The rip-up step only takes pad pairs, so it skipped the row. The pipeline
now runs the maze closer (`links.close`) when no open row names a pad.

**Generalized after the cartridge run:** only groups between exactly two
components are bundled, and wider groups are listed as `skipped` (a group that
also reaches a third part would leave it unconnected). Plane layers (declared
`power`) are never bundle or fanout layers. Search budgets come from the
profile's `bundle` setting and never from rules. A series group's signals sort
deterministically: set order had made the output change with the hash seed.

Re-check: `python -m kicad_fusion.autoroute.groups <board> <profile>` lists the
groups; `python -m kicad_fusion.autoroute.bundle <board> <profile> <work>
<out>` writes `bundle.json` (per group: trunk tries, exits, offsets, written,
failed) and a `group-NN/lines/` board; render both with
`python -m kicad_fusion.review.snapshot`.

## The native router already uses inner layers; six-layer opens with planes (2026-11-18)

The six-layer plan listed "the native adapter routes only between top and
bottom" as a gap. It was not one. `AddLayerPair(F_Cu, B_Cu)` in
`native/pns/pns_route_probe.cpp` is the span of a through via, and `SwitchLayer`
takes any copper layer by name. The two-layer assumption lived in `pns.py`'s
hard-coded layer lists, which now come from the board. Measured on the
six-layer playground's bare board: one two-pad top-face net routed top → via →
In2.Cu → via → top, with 2 segments on In2.Cu, in 8 s.

On the same board, stripped of tracks and vias but **with the 484 pour outlines
kept and refilled**, the engine counts 1,129 opens, against 1,590 with pours
removed. The planes carry 461 of the joins. The review header now reports
this engine count, not the DRC list length, which kicad-cli caps at 499 rows.

Re-check: `python -m kicad_fusion.autoroute.pns inner-trial <board> <work> In2.Cu`
(exit 0 = routed on the layer, 5 = not shown) writes `inner-layer-trial.json`;
for the opens, `boards.strip_copper(board, out, keep_pours=True)` then
`boards.verify(out)['unconnected']`.

## Learning from a hand fix: how the last open closed by itself (2026-11-18)

The bundle-first chain ended the two-layer board at one open: a +24V gap
between two track pieces. The designer closed it in KiCad with four moves: a
T-junction off the existing track part-way along, a via, a top-layer hop
ending on the far pad, a neighbour nudged aside, and a GND stitching via. The
maze closer was then re-run on the same input until it closed the gap without
help. Each run failed for a different reason, read off the engine's own report:

| run | what the tool did | why the gate refused |
|---|---|---|
| 1 | link to the DRC-named points, 2 vias | its copper split the bottom GND pour (a zone-to-zone open replaced the +24V one) |
| 2 | + combined re-stitch (as the native pass does) | every island via left J8's GND pin with a starved thermal |
| 3 | + several ranked via sites per island | same: the starvation was not the via's spot |
| 4 | + aim at the pad beside a track end | the route now ended on the pad like the hand fix; the pin still starved |
| 5 | **+ tap the side's copper anywhere along it** | **accepted: 0 opens, non-silk held, no stitch needed** |

The decisive move was the T-junction: the corridor was part-way along the
existing track, not at the point DRC names. Route quality matched the hand
fix: 214 mm against 213 mm excess, 4 detours each, 20 vias each. Only the
top hop is any-angle where the hand fix used 45° bends.

Kept as general behaviour of `links.close`: spoke-corridor rings around
drilled ground pads (`thermal_gap + min_thickness + clearance`, the
general-router law); a combined re-stitch when a link closes but splits a
pour; same-net pads near a track end and points along the side's connected
tracks as extra terminals. Kept in `maze.connect`: the route is anchored to
the terminal it actually reached, not the first or last listed. Kept in
`worker.op_contact_via_sites`: up to four ranked sites per island. The native
router was tried on the same row too: its 6 variants never reached the
target, because it only starts at pads.

Re-check: `links.close(<board with the open>, <work>, <out>, <profile>)`, then
render `<out>` with `review.snapshot`; tests in `tests/test_link_side_copper.py`.

## Review pads: absolute angles and body occlusion are separate failures

KiCad board files store pad centres in the footprint frame but pad angles in
the board frame. The review renderer incorrectly added footprint rotation to
both. Measured with KiCad 10.0.6: a footprint at -90 degrees containing a
1.3 × 0.3 mm pad at 180 degrees has a native pad bounding box of 1.3 × 0.3 mm.
Adding the footprint angle made the viewer draw it at 90 degrees, producing
0.3 × 1.3 mm bounds and visually overlapping a row with 1 mm pitch. The old
renderer test encoded the same faulty assumption. Its expectation is corrected
against a separate native-engine oracle, including oblique rotations, both
mounting faces and an omitted pad angle.

Two body-layer errors hid the same row: assembly graphics and click targets
were emitted on both faces, and an opaque opposite-face body covered its own
pads before the face's X-ray opacity was applied. Body, silk, reference and
selection geometry now belong to the component's mounted face. Copper and
holes still follow their own declared layers. X-ray makes body groups
translucent on both faces; disabling X-ray retains opaque body display.

Re-check from this checkout:

```powershell
$env:PYTHONPATH='src'
python -m unittest tests.test_review_pad_visibility tests.test_review_boarddata
# With KFR_KICAD_ROOT set to the pinned engine, the first suite also compares
# rendered centres, angles and bounding boxes with pcbnew.LoadBoard results.
node tests/browser/probe_pad_visibility.mjs <loopback-review-url> <evidence-directory> <reference> [more-references]
```

The browser probe captures actual screenshot pixels with copper pads enabled
and disabled while bodies and X-ray remain enabled. It requires a visible
difference at every sampled pad centre on both viewing faces and checks exact
component membership per face. The measured correction showed all 14 pads of
each affected connector in both X-ray views (minimum channel differences
27/255 from above and 90/255 from below). Reports bind the served page and board
hashes. The CAD inputs, rules and existing electrical findings are unchanged.

## Duplicate board toolbars blocked X-ray mouse input

The combined template supplied `#board-face-controls`, but `findings_labels.js`
created a second container with the same id for Top/Bottom. The display-control
module moved X-ray, opacity, fit and zoom into the first. Both panels occupied
the same position; the later panel's translucent background dimmed and blocked
the controls below it. Programmatic `.click()` and direct checked/value changes
bypassed the obstruction, so earlier browser probes missed the failure.

The label module now reuses the template's container, creating it only when
absent. `tests/browser/check_board_controls.mjs` uses CDP mouse presses/releases
at actual screen coordinates and checks X-ray, opacity, both faces, fit, zoom
and sidebar visibility. It also requires exactly one toolbar after JavaScript
initialization. The new probe reproduced the original failure: a mouse click
left the X-ray checkbox checked. It runs as part of both the board fixture
browser test and `probe_pad_visibility.mjs`; use the command above to re-check
the served review. A static HTML id scan alone cannot catch ids duplicated by
JavaScript after loading.

## A zero-row review queue was hiding failed native DRC

A schematic playground's review role contained an empty findings list while
its `fresh_drc` check failed. The runner discarded the detailed report after
counting it, and the page treated an empty merged list as an absent report.
The sidebar consequently displayed zero findings despite the failed gate.
The gate text also mislabeled flattened item records as violation objects:
the measured report contained **354 violations involving 506 items**, with
zero unconnected items. The violations were 110 clearance, 191 track width,
34 solder-mask bridge, 11 isolated copper and 8 silkscreen-to-edge findings.

The review runner now retains every native record and distinguishes violation,
item, unconnected and schematic-parity counts. Preparation writes a hash-bound
report download and a finding for each native row, including duplicates and
unknown types. Only the execution timestamp is omitted from the saved engine
report, keeping equal-input preparations stable. No native findings, severities,
rules, exclusions or coordinates are filtered or changed. Known engine caps
remain disclosed as lower bounds.

UUIDs map objects to component references and layers independently of localized
description strings. Engine item positions become review markers after the
board-origin transform. They are not inferred clearance-intersection points;
zone anchors cannot establish island locations and remain unlocated. Measured
here: 343 located findings and all 11 isolated-copper rows explicitly unlocated.
The page exposes native type filters and detailed evidence, and says when
findings data is unavailable rather than presenting a clean-board verdict.

When the former board report was absent, the first parsed report could instead
be the component queue. Publication and serving now identify the entry page's
`FINDING_REVIEW` explicitly, preserving independent component and schematic
queues when the board's real findings are first introduced.

Re-check:

```powershell
$env:PYTHONPATH='src'
python -m unittest tests.test_review_drc_findings tests.test_review_task_wire tests.test_review_server
python -m kicad_fusion.cli review refresh --root <playground>
python -m kicad_fusion.cli review verify --root <playground>
node tests/browser/test_review_board_browser.mjs <served-url> --out-dir <evidence-directory>
```

The browser probe compares complete native-record multisets with the downloaded
report, exercises every native type filter and location navigation, and captures
the rendered page. Its optional `--task-actions` tests assignment and
Ignore/Restore persistence **only on a server using a disposable TaskStore**.
These are review-pipeline checks, not a passing electrical or fabrication gate.

## Pads on rotated parts sat mirrored in the routing model (2026-11-18)

On the six-layer board the bundle router wrote tracks straight through other
parts' pads: 9 `shorting_items` in one group alone, and the gate refused it.
Every line had passed the maze model's exact clearance check. The model was
wrong, not the check: `maze.BoardModel` and `verify/copper.py` both rotated a
pad's local offset the y-up way (`x cos − y sin, x sin + y cos`), while
KiCad's board frame is y-down (`x cos + y sin, −x sin + y cos`). The two agree
at 0° and 180°. The two-layer cartridge board has only those angles, so it never
showed. At 90° and 270° every pad landed mirrored: U9's pin 8 was modelled
4.7 mm from where KiCad has it. Both readers also added the footprint angle
to the pad angle, which KiCad 6 and later already store as absolute, so narrow
pins lay crosswise.

The two readers agreed with each other because they shared the error. An
older test even called the y-up law "measured in the serving browser". That
measurement was taken while the 2D view was itself drawn upside down
(2026-11-05), which hid the sign. The arbiter is the engine: a new worker op
`pads` returns KiCad's own position, orientation and bounding box for every
pad. After the fix, all 2,075 pads of the six-layer board match its positions
(the only apparent misses were 16 duplicate pad names), every orientation
matches, and only five rounded-rectangle boxes at 290.3° differ, by at most
0.05 mm, on the conservative side. `review/boarddata.py` and
`emit/repair_geometry.py` already used the y-down law. `autoroute/access.py`
and `verify/pad_anchors.py` used the y-up one for pad outlines and are fixed
too.

Re-check: `boards._run_worker('pads', board)` against `maze.BoardModel(...).pads`
(match by label, allowing duplicate names); `tests/test_pad_transform.py`.

## A BGA escapes only under the design's own rules (2026-11-18)

On the six-layer board most bundle fanouts failed at the MCU, a 0.8 mm-pitch
BGA. Interior balls have no single-layer way out, so the escape planner
(`autoroute/escape_slots.py`) has to place a dogbone via per ball first. Two
things stopped it, both found by measuring, not assumed:

1. **Round lands read as squares.** `verify/copper.py` took a pad's shape from
   a `(shape ...)` child that KiCad does not write. The shape is the pad line's
   third word (`(pad "A1" smd roundrect ...)`). Every pad fell back to `rect`
   and `roundrect_rratio` was ignored, so the BGA's 0.4 mm round lands
   (ratio 0.5) were 0.4 mm squares. A via at the diagonal between four squares
   sits 0.28 mm from their corners, where 0.325 mm is needed. The planner
   escaped 5 of 27 pins. With the shape and KiCad's corner law (radius =
   min(w, h) × ratio, clipped at 0.5; the same law `review/boarddata.py`
   already used for drawing) it escaped **27 of 27**, at the diagonal
   positions the designer used for 228 of 254 vias in the ball field.
2. **Two rules the conversion dropped.** The project file stated no minimum
   via diameter and no hole clearance, so KiCad applied its own 0.5 mm and
   0.25 mm. The design's own rules, from the Fusion source's EAGLE
   `designrules`, are 0.4 mm (minimum drill 0.2 + 2 × annular ring 0.1) and
   0.1524 mm (`mdDrill`, 6 mil). Under KiCad's defaults even the designer's
   routed board failed DRC on every BGA via (199 each, the list cap). **On the
   owner's decision of 2026-11-18** the conversion now carries both values
   from the source (`emit/kicad_pcb.apply_design_rules`). After that the
   designer's board has no `via_diameter` or `hole_clearance` finding, and the
   27 seeded escapes add only their 27 `via_dangling` rows, which the routing
   removes.

Bundle fanouts now start from a pin's escape via on any layer, and an escaped
pin counts as reaching every layer its via spans.

Re-check: `python -m kicad_fusion.autoroute.escape_slots --source <board>
--config <cfg> --output <out>` (plan); the DRC delta of the `--apply` copy
against the bare board.

## BGA escapes with the planes kept, and lines that left their envelope (2026-11-18)

Escaping the six-layer board's MCU worked on a pour-stripped copy (27 of 27)
but not on the real starting point, with its 484 pours kept:

| change to `autoroute/escape_slots.py` | escaped / 27 |
|---|---|
| fills counted as obstacles (the GND plane covers the ball field) | 0 (and `--apply` crashed: fill points canonicalised as numbers) |
| fills not obstacles (the engine refills them; the maze's law) | 27, but 3 decoupling-capacitor GND pads got `starved_thermal` |
| no via inside a poured pad's spoke corridor (`thermal_gap + min_thickness + clearance`) | 8 (the BGA's own GND balls ringed the whole field) |
| corridors only around thermal-relief pads (not `zone_connect` 2 solid / 0 none) | **24, adding only their 24 `via_dangling`** |

The three pins left unescaped are reported, never forced: the only sites near
them would starve a capacitor's pad.

In the bundle router, "line blocked" on whole groups came from the staircase
step: it *extended* each line backward to sit under its pin, outside the
envelope the trunk was cleared in. At a BGA the pins are a ball field, so the
extensions crossed other nets' escapes. Shortening stays inside the envelope;
an extension is now made only when the exact check accepts it.

Re-check: escape plans on `routing/start-v2` (pours kept); DRC delta of the
`--apply` copy against the same board without escapes;
`tests/test_autoroute_escape_slots.py` (`PourAwareEscapeTests`).

## A cheap pre-check cannot fail routing candidates fast; parallel trials can (2026-11-18)

Asked: can a candidate be refused early, before the 30-90 s engine check? Replayed
on 788 recorded native-router candidates of the two-layer board (327 accepted by
the engine) with `autoroute/fastfail.py`, at 0.1-0.3 s each:

| pre-check | good refused (of 327) | bad caught (of 461) |
|---|---|---|
| exact clearance of the new copper (maze model) | 4 | 6 |
| + thermal-spoke corridors | 292 | 461 |
| + "net has fewer pad-holding pieces" | never fired | -- |

The engine refuses candidates for two reasons almost only. 318 did not lower the
open count, although their own net joined: something else opened, usually a
pour split. 370 of 371 added non-silk findings were `starved_thermal`. Both
show only after the pours are refilled. A corridor ring flags nearly every
candidate, good or bad. So a geometric pre-check is either unsafe or useless
here, and the routers do not use it. The speed lever is running candidates in
parallel, since each must pass the engine anyway.

Two model defects surfaced on the way, both fixed. The maze applied hole
clearance to a track running into its **own** via, refusing 127
engine-accepted candidates. And checking an existing via with `via_clear`
(made for *proposed* vias) collided the via with itself.

Re-check: `python -m kicad_fusion.autoroute.fastfail replay <out.json> <pns.json>... --jobs 16`.

## WSL refuses parallel launches past three; router calls queue, engine checks don't (2026-11-19)

Running native-router candidates in parallel (`pns.close`, batches of
`search.jobs`, default half the cores, at most 8) first failed outright. Two
side-by-side passes launched up to 16 `wsl.exe` processes at once, and every
call came back "Catastrophic failure" or "A connection attempt failed". Measured
directly with `wsl.exe -- echo ok`:

| simultaneous launches | failed |
|---|---|
| 2, 3 | 0 |
| 4 | 1 |
| 8 | 5 |
| 16 | 14 |

A single call always succeeded, and so did four calls staggered by 1.5 s. So every WSL
call now holds one of two machine-wide slots (lock files, shared across
processes) and retries WSL's transient service errors with back-off. 16
parallel calls through `pns._wsl`: 0 failures. Routing inside WSL takes about
10 s per candidate and the Windows-side engine check 30-90 s, so queueing the
router calls costs little while the checks keep running in parallel.

Re-check: `tests/test_parallel_wsl.py`; for the limit itself, launch N
`wsl.exe -d <distro> -- echo ok` at once and count non-zero exits.

## A pour refill after a session import hangs; after a reload it takes 5 s (2026-11-19)

On the six-layer board the general-router step stopped twice at "import": first
on the old 15-minute limit, then, with a longer limit, after 50 minutes. The
worker had used 0.7 CPU seconds in that time, so it was waiting, not
working. Splitting the step measured the cause. Loading the board took 0.6 s,
and `ImportSpecctraSES` took 7 s (5,760 tracks, 742 vias). The pour refill
(`ZONE_FILLER.Fill`) in the **same process right after the import** never
returned, while refilling the saved board after a fresh load took 4.9 s. It
also dropped the opens from 1,126 to 572. `op_import` now saves, reloads and
refills: the whole step takes 9.8 s.

The import limit now scales with the zone count. The first version counted the
substring `(zone`, which every pad's `(zone_connect ...)` also contains (724
against 505 real zones), so it counts zone nodes instead.

Re-check: `boards._run_worker('import-only', board, ses, out)` (no refill) next
to `import`.

## The six-layer import hang was an invisible error box; cleanup kept its own leftovers only (2026-11-19)

The import hang reappeared after the reload fix: once in a chain, and three times in
a row in the next. Every standalone run, including ones writing into a copy of the
chain's own folder, finished in about 8 s, so data, folder and launch context
were all ruled out. The worker was spawned without `crash_dialogs_suppressed`.
A hidden child that hits an OS error box (critical error, fault, "cannot open
file", say a scanner briefly holding a freshly saved 4.7 MB board) waits on it
forever, using no CPU, which is exactly what was measured. Every worker now runs
with those boxes suppressed, so it fails and says why. The next chain passed
the import. The import also has a tight limit (about 6 min) with two retries,
so any hang costs minutes.

The general-router step then stopped on "dangling cleanup did not converge",
for two reasons. The cleanup deleted *every* dangling item, including copper
that was on the board by design: the BGA's escape vias, dangling until routed.
And it raised instead of stopping when a round removed nothing. It now keeps
pre-existing copper (`keep=` the input board's track and via uuids) and stops
when nothing removable is left. Each round removes only the outer end of a
stub, one segment per DRC run, so deep stubs need many rounds.
`cleanup_rounds` is a profile setting.

Re-check: `boards._run_worker` passes `crash_dialogs_suppressed=True`;
`campaign.route` report `cleanup` / `cleanup_left`.

## Peel dangling stubs from the geometry; a failed step does not end the chain (2026-11-19)

The six-layer general-router step ran through for the first time and was refused
(opens fell; non-silk rose and a net split). Its half-finished 10-minute
Freerouting result left about 3,000 dangling pieces. The DRC-driven cleanup peels
only stub ends per round and sees at most 199 findings per type, so it needed
**31 rounds**. `boards.peel_dangling` peels every net's track graph to a
fixpoint in Python first, using the law of `pns.detour_rip_set`. On the same
result it removed **2,999 pieces (590 vias) in 13 s**, leaving 12 small DRC
rounds (at most 28 items) for the poured nets it deliberately skips.

The next step, pour stitching, then outran its 15-minute worker limit in the
via-site search, and the exception ended the chain. Two changes. The site search
skips each layer's largest island, its main plane, which needs no stitch to
itself and was most of the cost (now 34 s on the same board). And a pipeline
step that raises is recorded as `failed`, while its input board stays the next
step's input.

The profile now gives Freerouting 30 minutes (`job_timeout`) on this board.

Re-check: `tests/test_peel_dangling.py`; `campaign.route` report `peel`.

## Native F3Z synchronization needs geometry checks, not just repacking (2026-11-20)

The first complete native export trials found three independent conversion
failures. A floating-point rotation residual written as `-5.878e-17` was read
by the native PCB importer as millimetre-scale geometry; decimal-only output
removed it. Negative native rotation spelling also imported with the wrong
orientation; normalizing rotations into `[0, 360)` preserved placement. Finally,
the retained native minimum plated-pad annulus expanded a declared 0.8 mm pad
with a 0.35 mm drill to 0.858 mm. That was a real rule conflict, not numerical
tolerance. Generation stopped until the user explicitly authorized the native
minimum change. The configuration/report retain that decision and old/new values.

Other identities must be explicit. A slash inside a signal name is not a sheet
separator: use engine `sheetpath` records and terminal-based PCB aliases.
Repeated numbered lands need unique native pad names joined by a multi-pad
device connection; unnumbered paste-only shapes are artwork, not electrical
lands. Native pad comparisons normalize only these declared aliases.

Re-check the serialization, net-name, refusal and hash-cache contracts with
`PYTHONPATH=src python -m unittest tests.test_fusion_native_sync`. A native trial
uses `python -m kicad_fusion.review.fusion_sync --root <project> --config <config>
--out <new-output>`; retain its report and forward-import files. The completed
trial compared routed copper multisets, engine-measured pad centres/extents and
forward-imported schematic terminals. It did **not** establish Fusion reopening,
per-zone thermal-gap equivalence, native refill, or 3D-cache synchronization.

## The router builds natively on Windows and replays WSL trials identically (2026-11-20)

`autoroute.pns_windows` builds the push-and-shove adapter from the same pinned
KiCad source and `attach.cmake` as the WSL build, with Visual Studio 2026's
bundled CMake, Ninja and vcpkg (KiCad's own manifest and baseline,
`x64-windows`). First build: dependencies 73 min and 9.8 GB, the target
itself a few minutes. Four things were not in any guide and each stopped the build:

- SWIG is required but not in KiCad's manifest, and the pinned vcpkg baseline
  has no `swig` port. It now comes from the official swigwin 4.3.1 zip, pinned by
  sha256 in `toolchain.json`. SourceForge publishes no checksum, so the pin is first-download.
- The adapter target exists only with `KICAD_BUILD_PNS_DEBUG_TOOL=ON`. The
  switches are now the same as the WSL build's.
- Linking failed with LNK2005 on `nlohmann::json`, because `kicommon.dll` exports
  those instances. The adapter now includes KiCad's `<json_common.h>`, as KiCad's
  own sources do.
- Two modal wx boxes blocked an unattended run: a debug assert during static
  property registration, and the "no Common Controls v6 manifest" warning. The
  adapter now sends asserts to stderr and sets `msw.no-manifest-check` from a
  `#pragma init_seg(lib)` initialiser, before KiCad's own statics run.

Equivalence was checked by replaying all 24 recorded trials of a cartridge
native-link pass on binary `31743eba…` (`pns_windows.equivalence`). All 24 matched:
the same exit code, and the same multiset of new copper (7-32 objects) in the 8
trials where both builds wrote a candidate. The replay works folder by folder: each
`try-NN` holds its own input board, request, the WSL adapter's raw `candidate-*` and
`timing.json`.

Three instrument errors were caught before the result stood:

- The first comparison used the pass's `stitched/` board. That board gains pour vias
  after the router runs, so it showed 5 false mismatches, each one GND via.
- Counting report entries to find `try-NN` numbers goes wrong after the first
  parallel batch whose winner was not last. The batch-mates after the winner stay
  on disk but are left out of the report. `fastfail.recorded_trials` had the same
  bug and now reads the trial folder from the candidate's path. `pns.close` now
  records `trial` in every entry.
- A forward-slash path (`E:/…`) makes the adapter fail with "Project load failed",
  because KiCad looks the project up by its `E:\…` string. `route_native` now passes
  resolved Windows paths.

Concurrency (`pns_windows.concurrency`, a 3.2 s routing trial): one call took 3.3 s,
and 8 calls side by side took 3.7 s, all 8 with the recorded exit 3. WSL fails four
or more simultaneous launches (see the entry above). `pns.backend()` picks the Windows
build when `KFR_NATIVE_ROOT` is set and the binary is recorded. A hash that moved is
a tooling failure, not a fallback to WSL. A native timeout raises, as on WSL. Only
the `.exe` is hashed, not its DLLs, the same as for the WSL binary. The adapter
source changed (`json_common.h`, an `_MSC_VER` block). Rebuilt in WSL from that
source (`pns build`, which recompiled and relinked the adapter), the Linux binary is
byte-identical: sha256 `311768f6…`, unchanged in `toolchain.json`.

Re-check, with `KFR_NATIVE_ROOT` set:
`python -c "from kicad_fusion.autoroute import pns_windows as w; print(w.equivalence('<pass dir>', '<out>'))"`
(`agree` must equal `trials`, and `native_sha256` must match `toolchain.json`), and
`w.concurrency('<try-NN>/<board>', '<try-NN>/request.json', '<out>')`.
Tests: `tests/test_pns_windows.py`.

## Which KiCad internals the native adapter can drive headless (2026-11-20)

These findings come from reading the pinned 10.0.6 source (`C:` build root, `src/`). Each claim
was then checked by a second reader trying to refute it. Nothing below was built yet.

| feature | headless | blocker | estimate |
|---|---|---|---|
| differential pairs (`DIFF_PAIR_PLACER`) | yes | none; the `PNS_KICAD_IFACE_BASE` view calls are no-ops | ~4 days |
| length/skew tuning (`MEANDER_PLACER`, DP and skew variants) | yes, with shims | the `PCB_TUNING_PATTERN` generator is a QA mock in our link | ~4 days |
| zone fill (`ZONE_FILLER`), DRC engine | yes, with shims | link change (see below) | ~4-5 days |
| teardrops (`TEARDROP_MANAGER`), `TRACKS_CLEANER` | yes, with shims | link change; the frame and tool manager are null-checked | ~3.5 days |

Three facts change how these must be built:

- **The adapter links KiCad's QA mocks.** `attach.cmake` reuses every source of
  `qa_pns_regressions`, and that includes `qa/qa_utils/mocks.cpp`, which stubs part of
  `ZONE_FILLER`, plus a mock tuning pattern. A fill or teardrop op would link
  against those stubs. It needs the real pcbnew objects instead.
- **A DRC run inside the adapter would under-count.** Only 21 of KiCad's 31 DRC
  providers are linked; `zone_connections`, `physical_clearance` and
  `connection_width` are among the missing. `kicad-cli` stays the judge. An
  in-adapter DRC may only refuse, never pass.
- **The diff-pair path is already wired but has never been exercised.** A request with
  `paired_net` switches to diff-pair mode, but `DIFF_PAIR_PLACER::Move` always sets
  the current end to the cursor. So the adapter's "reached the target" check
  passes trivially in that mode, and the gap defaults to a request value instead of
  `ImportSizes` (the netclass/DRC rule). Nothing in `src/` sends `paired_net`. Fix
  both before anything uses this path.

Also fixed today:

- `pns.close` reported a pass in which every trial failed before routing (for example
  "Project load failed") as `no_link_closed`, exit 5. It now returns exit 2
  (`pns.tooling_failure`). The guard refusals (protected net, locked item) remain
  routing outcomes.
- `route_native` now kills the adapter as soon as it shows any window and raises with
  the window's text. This covers wx boxes from KiCad's DLLs that the stderr handler
  cannot reach. Replaying the 24 trials through it gave 24/24 agree, with no false alarm.

Re-check: `tests/test_pns_tooling_exit.py`, `tests/test_pns_windows.py`
(`test_a_window_is_caught_killed_and_named`). For the source claims, see the file:line
citations in this session's research record and re-read them in `src/pcbnew/router/`
and `qa/tools/pns/CMakeLists.txt`.

## Native zone fill equals kicad-cli's, polygon for polygon (2026-11-20)

`kfr_native_ops` (`native/ops/`, built by `pns_windows` beside the router) refills
zones by kicad-cli's own path: a bare `TOOL_MANAGER` with `ZONE_FILLER_TOOL::FillAllZones`
called headless, which updates teardrops and then fills. It links the real pcbnew objects
(`pcbnew_kiface_objects`, the same link set as KiCad's `qa_pcbnew_tools`) as a
separate target. The router's QA scaffolding duplicates their symbols and stubs part of
`ZONE_FILLER`. It built on the first attempt. The program object comes from KiCad's own test
pattern: `SetPgm(new MOCK_PGM_BASE)`, a `wxAppConsole`, and `InitPgm` in unit-test mode.

Equivalence (`native_ops.fill_equivalence`): kicad-cli `pcb drc --refill-zones
--save-board` and the native op each fill a copy of the same board, with its saved
fills removed first. The saved `filled_polygon` point lists are compared as multisets
per net and layer:

| board | fills | kicad-cli | native | differing | kicad-cli wall (incl. its DRC) | native wall (fill) |
|---|---|---|---|---|---|---|
| cartridge, 2 layers | 3 | 3 | 3 | 0 | 1.5 s | 0.5 s (0.14 s) |
| six layers | 229 | 229 | 229 | 0 | 4.4 s | 2.0 s (1.6 s) |

The first run compared boards whose fill was already current, and it "agreed" with
both outputs equal to the input's sha256. Nothing had been computed. That is why fills
are removed now.

A review then found the instrument could still agree on nothing, and the load
path differed from kicad-cli's. Fixed and re-measured, with the same 3/3 and
229/229 result:

- The op now calls KiCad's own `LoadBoard` (`pcbnew_scripting_helpers.cpp`, which
  kicad-cli uses). That brings user layer names for custom rules, component classes
  for `hasComponentClass()` rules, and the DRC engine with the project's rules,
  exclusions and net classes, all in KiCad's order. Before, the load was a hand-made
  copy that skipped two of these.
- The verdict is `not_verified` when kicad-cli did not refill and save (exit not 0/5,
  or its board still equals the stripped input), or when neither side has a single
  polygon.
- The polygon key includes the zone uuid and the island flag. Both sides run on
  empty KiCad settings.
- The work folder can never be or contain the project. A foreign folder is not
  deleted. Any tooling error is exit 2.

The fill is not where the engine check spends its 30-90 s; DRC is. So this op is the
foundation for the next ones (diff pairs, tuning, a gated in-process check), not a speed-up
by itself. `kicad-cli` stays the judge.

Re-check: `python -m kicad_fusion.autoroute.native_ops fill-equivalence <board> <work>`
(exit 0 agrees, 5 differs, 6 not verified; the exe hash must match `toolchain.json`
`kfr_native_ops_windows`). Tests: `tests/test_native_ops.py`.

## A differential pair routes coupled only when it is clicked along a corridor (2026-11-20)

The adapter's `diff_pair` operation drives KiCad's `DIFF_PAIR_PLACER` headless. The
partner net comes from the board (`BOARD::DpCoupledNet`) and width and gap from the
board's rules (`ImportSizes`); the request carries neither. `autoroute.diffpair`
plans and gates it. What it took, each measured on a two-layer board with an encoder
pair whose far pads sit 8 mm apart:

- **The router's rule resolver does not exist before `SyncWorld`.** Asking it for
  the partner net earlier was an access violation. The board answers the same question.
- **Shove mode hangs.** `DIFF_PAIR_PLACER` in shove mode ran past 300 s where
  walkaround answered in 3.5 s. The operation refuses shove by name.
- **One long move commits nothing.** Start, move to the target, fix: started, no
  copper, 165 ms. A pair is built like a person builds it, click by click:
  `FixRoute` returns false off-target but commits the section. The clicks come from a
  maze corridor searched with one fat track as wide as the pair.
- **The corridor starts outside the part.** Between a header's pins the pair does not
  fit (29 cells, enclosed); the start is where the ray leaves that part's pad box.
- **A click every 3 mm of corridor, not only at corners.** Corner clicks alone coupled
  11 of 82 mm; a click every 3 mm along the corridor couples 72.6 of 82.3 mm.
  `diffpair.coupling` measures it: the length of the P track with an N track at the
  pair's centre pitch on the same layer.
- **A click that does not fit commits the previous stretch again.** When the gateways
  do not fit, `DIFF_PAIR_PLACER::routeHead` keeps the old trace and still calls it
  fitting, and `FixRoute` commits it: neither its return value nor new copper proves
  progress (found by review in the 10.0.6 source). The adapter now compares the
  trace's own two ends with the click: 16 clicks measured 0.0 mm, the stale ones 2.5 and
  6.0 mm, and those are skipped. Before, every candidate carried two 3.4 mm dangling
  stubs and coupled 55 mm; after, none, and 72.6 mm.
- **Far pads apart: couple to a breakout, then two legs.** Each net finishes
  single-ended from its end pad to the free end of its new copper, in the same call.
  "New copper" is every track that was not on the board before; the adapter's `add`
  records miss segments PNS extends in place, and gave a free end beside the start.
- **`GetConnectedPads` is not connectivity.** It lists pads touching the item itself
  and said "not connected" for a finished route. The ratsnest decides: no open edge.
- **A falling open count hid a split pour.** Both pair opens closed and one new
  zone-to-zone open appeared: 32 to 31, which "falls". The gate now also requires that
  no open item is new (multiset of the DRC's unconnected items).
- **The same for violations.** The gate also requires that no non-silkscreen violation
  is new, as a multiset: one fixed can hide one made behind an unchanged count.
- **Peel before judging, as a safety net.** `boards.peel_dangling` removes new stubs
  only. With the stale-click fix it removed nothing on any candidate.
- **Corridor searches must not share the interpreter.** In threads, every search ran
  out of its time budget; in sequence, every one was found (15-33 s each).
- **The corridor uses the router's sizes.** The adapter reports what `ImportSizes`
  resolves for this pair's own net (`sizes_only`: width, gap and KiCad's named source,
  here "netclass 'Default' (diff pair)"). Reading one netclass from the project file
  would be a guess for pairs in other classes or under custom rules.
- **Partner names follow `BOARD::MatchDpSuffix`.** Trailing digits and underscores
  are skipped before the `+`/`-`/`P`/`N`: `USB_DP1` pairs with `USB_DN1`.
- **`near` is a macro on Windows.** A parameter of that name fails to compile
  (`windef.h`); a range-for over a member of a temporary (`Traces()` returns by
  value) reads freed memory. Both were real defects in this adapter.

Result: all four breakout candidates pass the gate (opens 32 to 30, non-silk DRC 0 to
0, no new open item, no new violation, nothing peeled); the kept one couples 72.6 of
82.3 mm. Not solved here: the two nets end 82 and 97 mm long. That mismatch is length
tuning's job. The pair's breakout "finish" never fits on this board; the legs start
where the committed coupled copper ends.

Plain routing is unaffected: the 24 recorded trials replay identically on the final
router binary, and the WSL binary rebuilt from the same source reproduces four
spot-checked trials (three with copper, 24/24/32 objects).

Re-check: `python -m kicad_fusion.autoroute.diffpair <bare board> <work> <out> --net <net>`
(exit 0 routed, 5 no candidate passed, 2 tooling); `tests/test_diffpair.py`.

## Length matching: three length figures, and a pair with no uncoupled room (2026-11-20)

The adapter's `tune` operation drives KiCad's `MEANDER_PLACER` headless;
`autoroute.tuning` decides where and how much, and gates the result. The GUI's
tuning-pattern object is a mock in this link and is not used, so the result is plain
tracks, not a pattern KiCad can re-edit. Measured on the pair routed in the entry above:

- **The placer needs the netclass set by hand.** The GUI sets
  `m_settings.m_netClass` from the track before tuning. Without it, the placer's length
  calculation dereferences null: an access violation in `Move`.
- **The default target is "unconstrained".** A run without an explicit window would
  call anything TUNED, so the operation requires min/opt/max.
- **KiCad has more than one length.** The copper centreline of one net was 82.254 mm;
  KiCad's length-matching figure was 82.088 mm (paths inside pads straightened). A
  length rule is judged by the matched-length DRC, whose figure is route + via +
  pad-to-die, so that is the one matched. A first version left pad-to-die out and
  would have called a pair with unequal pad-to-die lengths matched while the DRC still
  saw skew (found by review; this board has none, so its numbers did not change).
- **`BOARD::GetTrackLength` measures one island, not the net.** It sums the copper
  connected to the track it is given. On a partly routed net that is a fragment, so
  the adapter refuses a net with an open edge: "Net is not fully routed", exit 2.
- **A well-coupled pair has no uncoupled room.** The pair was coupled for 72.6 of 82 mm;
  the shorter net had 3.1 and 2.5 mm of uncoupled straight track, against 14.4 mm to
  gain. Every amplitude up to 5 mm ended `too_short` there. With no permission to touch
  coupled track the run ends exit 5 and writes nothing.
- **Meandering coupled track is the caller's decision.** Compensating skew on the
  coupled track at the breakout end is what KiCad's skew tuner does (it is the same
  placer with its target taken from the partner). It gives up coupling along the span,
  so it happens only with `--max-coupled-span-mm`, shortest span first (4, 6, 8, 12 mm)
  and never beyond the allowance. With 4 mm allowed, 4 mm and 3 mm meanders tuned.

Result with a 4 mm allowance: the shorter net went from 82.088 to 96.4647 mm against
96.4646 mm, a skew of 0.0001 mm in the rule's terms. Because that is suspiciously good,
two instruments were compared: the gain in KiCad's rule length and the gain in the
centreline measured here are both 14.3766 mm. Coupling went from 72.63 to 72.06 mm.
The gate also held: partner length and every other net's copper unchanged (multiset),
end points unchanged, no length or skew violation on the pair, no new open item, no
new non-silkscreen violation.

How close is close enough (`--max-skew-mm`) is a design decision and has no default.
The 2 mm minimum stretch, the 0.3 mm inset, the span ladder and the amplitude ladder
are search choices of this tool, not rules of the board. A crash, timeout or refusal of
the adapter ends the run as tooling (exit 2), never as "no candidate passed".

Not covered: a pair whose first tuning call does not end tuned gets no corrected
second call; nets with arcs; more than one pair per run. The WSL binary was rebuilt
from this adapter source afterwards; it reproduces four recorded routing trials and
reports the same two rule lengths as the Windows build (82.088 and 96.4646 mm).

Also in this change: the adapter refuses boards that hold generator items (tuning
patterns). Its link uses a QA mock for them that drops their properties on load, so
saving such a board would silently strip every existing pattern.

Re-check: `python -m kicad_fusion.autoroute.tuning <routed board> <work> <out>
--max-skew-mm <limit> --net <net> [--max-coupled-span-mm <span>]` (exit 0 matched, 5
no candidate passed, 6 a length could not be confirmed, 2 tooling or bad input);
`tests/test_tuning.py`.

## Keepouts lost a face on import and multiplied on export (2026-11-20)

A board that had been through Fusion and back twice showed 27 keepouts. The count
looked plausible; the multiset did not. Read per position, with layers and rules, the
keepouts of the design had changed in two independent ways, and a count alone hid both.

- **Fusion states a copper restrict's layers in an attribute.** Its layer 41 is
  `RestrictCopper`, and `restrictlayers` lists the copper layers the shape binds, in the
  `layerSetup` numbering: `"1"` is the top, `"1,64"` both faces on a stack whose bottom
  is 64 (the layer *table* calls that layer 304). KiCad's importer reads the layer
  number only, where 41 means top. Measured: a mounting-hole footprint with
  `restrictlayers="1,64"` arrived with a top copper keepout and no bottom one, on four
  of four holes.
- **The importer discards the form Fusion saves board-level restricts in.** A
  `<polygonshape>` on layer 41, 42 or 43 becomes nothing, with no warning. Given a board
  saved by Fusion directly, the importer returned 0 of 27 keepouts. Per form, on the
  three restrict layers: circle and polygon are kept in a footprint and on the board;
  a rectangle is kept in a footprint and dropped on the board; a wire is dropped in
  both.
- **The projection that makes `<polygonshape>` importable dropped the attribute.** It
  rebuilt each polygon from its layer number, so the three shapes Fusion had marked
  `"1,64"` came back top-only. That was the second loss of the same bottom keepouts.
- **The exporter wrote a via restrict for every copper keepout.** A copper keepout
  forbids vias too, and the exporter drew a layer-43 shape for anything that forbade
  vias. Each came back as its own via keepout. Measured over two round trips of one
  board with 10 via keepouts and 10 copper keepouts: the via keepouts read 10, then
  20, then 30, while the copper keepouts stayed at 10.

What changed. `ir/eagle_compat.py` resolves `restrictlayers` before the import: the
shape goes to 41 for the top, 42 for the bottom, twice for both; a mirrored footprint
then carries it to the other face as the importer mirrors everything else. Restrict
`<polygonshape>`s become polygons there too, so the direct route and the projected one
give the same result. An inner copper layer, a layer the stack does not have, and the
attribute on a wire are refused (tooling, exit 2), not dropped. `emit/fusion_board.py`
writes one restrict per rule area and layer, and 43 only for a via keepout.

Which layer is a face is read from the stack, not from where a number stands in
`layerSetup`. A blind-via stack writes the layers its vias reach *around* the stack,
`[2:1+2*63+64:63]`; taking the first number as the top and the last as the bottom made
layer 2 the top there, so `restrictlayers="2"` arrived as a top keepout with no report
and `"1,64"` was refused as inner. Those depth numbers are removed before the stack is
read, and a setup that is still not a plain stack afterwards is refused. The bracket
form is the format's documented syntax; no file carrying both it and `restrictlayers`
has been measured. Observed on the way and not changed: the stack remap in the same
module reads `layerSetup` with the naive rule and gives up on such a setup, so a
synthetic four-layer blind-via board arrived with two copper layers.

What the round trip guarantees is narrower than "the same multiset or no export". A
restrict is an outline on a layer and nothing else, so a rule area falls into one of
three classes:

- *Returned as the same rule area* (outline, layers, five rules): unnamed, one
  straight-edged outline, a copper keepout on one face or a via keepout on every copper
  layer. Every rule area the measured imports produced is of this class.
- *Returned as the same constraints in more rule areas*: a copper keepout on both faces
  comes back as one per face, a rule area with several outlines as one per outline.
  Only the first trip splits. A rule area that forbids nothing is not written and does
  not come back. All three are listed in the export report's `limitations`.
- *Refused*, with the rule area's uuid and bounding box in the message: partial copper
  rules, a copper keepout that allows vias, a via keepout on fewer than all copper
  layers, a placement keepout, an inner-layer copper keepout, a named rule area (a
  restrict has no name, and a rule addressing the area by name would stop matching),
  an outline with an arc (only its straight vertices would be written).

After the change, the same source board imports with a top and a bottom copper keepout
and one via keepout per hole, and one copper keepout on its own face and one via
keepout per fiducial (24 rule areas where the earlier import gave 20). Exported and
imported again, twice, the multiset is identical at one nanometre both times. That is
a better number than a conversion usually gives, so the instrument was tested: the
same comparison reports 10 extra via keepouts per trip on the earlier exporter, and
the tests fail when either fix is switched off.

Two things about that measurement. The comparison takes coordinates as written, so a
board drawn on a page frame reads "27 missing, 27 extra" against its own round trip,
which comes back in the export's frame; the shift is the export report's `frame_mm`
and is stated with `--offset-mm`, never fitted. And the round trip was run on boards
with their copper pours removed: the exporter fails on a freshly imported board's
rebuilt pour (`KeyError: 'None'`; the pour is written with `(layers ...)` and the
exporter reads `(layer ...)`). That is a separate defect, observed and not fixed here.

Not repaired, on purpose. A board already damaged keeps its damage: its missing
bottom keepouts are not guessed back. `autoroute.boards.dedupe_rule_areas` removes
only rule areas that repeat another exactly (same owner, name, layers, five rules and
outline at one nanometre), writes a new file and lists each removal; on the damaged
board it took 13 of 27, all via keepouts. It cannot tell a conversion's duplicate from
the second of two stacked footprints' own keepouts once an export has put both at
board level: the repaired board holds one via keepout per position where a fresh
import of the source holds two at the stacked ones. Same constraints, different
multiset, which is why removing anything is exit 5 and not 0. Also not changed: a wire
or a board-level rectangle on a restrict layer *without* the attribute is still dropped
by the importer as before. The export still writes a footprint's rule areas at board
level, so the multiset survives the trip and the ownership does not.

Not verified: that a mirrored part's package-level `restrictlayers="1"` means the
bottom in Fusion itself. The resolution keeps the attribute in the footprint's own
frame, which is how the importer mirrors everything else and what the one measured
design is consistent with (its bottom-side parts arrive with a bottom keepout); it was
not checked against Fusion's own display. Nor was Fusion reopening the new export.

Re-check: `PYTHONPATH=src python -m unittest tests.test_keepouts` (the engine tier
needs `KFR_KICAD_ROOT`); `python -m kicad_fusion.verify.keepouts <board>
[--against <other board> [--offset-mm <dx> <dy>]]` prints the multiset per position
(one board: exit 5 on exact duplicates; two boards: exit 5 when the multisets differ;
2 on unreadable input, which includes a board without a copper layer table);
`python -m kicad_fusion.autoroute.boards dedupe-rule-areas <board> <out>` (exit 0
nothing to remove, 5 rule areas removed and listed, 2 refused or unreadable).
The same census of a native board (`.brd`, `.fbrd`, `.f3z`: restrict shapes by kind and
resolved layer set, with the drawn forms) comes from the same command, and
`python -m kicad_fusion.verify.keepout_history <project-root> [--archives]` lists, in
modification order and bound by sha256, the board files where that census changes (exit
0 none, 5 changes, 6 a board could not be read, 2 bad root); `tests/test_keepout_history.py`.

## Pairs in the routing chain: five passes would undo a routed pair (2026-11-20)

`route-board` (`autoroute/pipeline.py`) can now route differential pairs as pairs and
match their lengths. Adding the two steps was the small part. Reading every pass for
what it does to copper that is already there showed that a routed pair would not have
survived the chain as it was:

| pass | what it would have done to a routed pair |
|---|---|
| bundle | Routed the pair's nets a second time. Groups are read from pads alone, and same-net copper never blocks a line. |
| general router | Finished an open pair net single-ended; its cleanup keeps copper by uuid, and a session import gives every track a new uuid. |
| link closer | Put the pair's nets in the movable set, so a shove could push the two tracks apart. No gate has a coupling clause. |
| rip-up | Could pick a pair net in the corridor as the blocker and delete it. |
| shortener | Re-routed any detoured net shorter. A meander is a detour on purpose. |

So an accepted pair's two nets (and every net under `protected_nets`) are handed to
each later pass as `protected`: not routed again, not finished single-ended, not
shoved, ripped, cut or shortened. The general router also no longer raises protected
copper to the netclass width (`floor_session_widths(skip=)`): a pair is routed at the
pair width its rules give, which can be below the class's track width.

The filters are one line of defence. The chain checks the outcome too
(`pipeline.same_copper`): a step whose result moved protected copper is not carried
forward, whatever that pass's own gate said. The comparison cannot use uuids or exact
segments, because a general-router round trip renames every track, may re-cut collinear
segments and rounds coordinates of 100 mm and more to 1 um. It compares geometry: points
along each side's wires lie on wires of the same width on the other side within 1 um,
lengths agree, and vias pair off by position, size, drill and layer.

Order: pairs first (the bundle step would otherwise route their nets as ordinary
lines, and a bare board gives the pair corridor the most room); length matching last
(after the shortener, and after the last general-router pass, whose rounding would
disturb a match made earlier).

What the profile says, and what stays a human decision:

- `diff_pairs: {"nets": [one net of each pair]}` -- pairs are named, not discovered.
- `length_match: {"max_skew_mm": X, "max_coupled_span_mm": Y}` -- the skew limit has no
  default; the coupled span is 0 unless given.
- `protected_nets: [...]` -- copper already on the board that no pass may alter.
- A name that is not a net of the board, a bare string for a list, a pair named in two
  places, or any of these with `protect_existing: false` stops the chain before its
  first step (exit 2). A misspelt name would otherwise protect nothing and say nothing.
- Only `route-board` honours these keys; every other command refuses a profile that
  carries them instead of ignoring them.

Exit codes: `route-board` used to exit 0 on "no opens" alone. A requested pair that was
not routed as a pair, a pair left open, or a pair not matched is now exit 5; a length
that could not be confirmed is 6; a pair or matching step that failed as tooling is 2.
Without the pair keys the chain is the one it was: a test compares every pass's exact
call with the calls before this change.

Found on the way, by the native router's speed: parallel candidates each started an
engine process on the same accepted board to read its clusters. The engine's project
lock file then failed to be removed, reported in a modal window that blocked the run.
Under WSL the candidates trickled in two at a time and the collision never showed. The
board is now read once per accepted board (`pns.OncePerBoard`).

Limits:

- The passes' gates outside the pair steps still compare violation totals, so one new
  violation near a pair can hide behind one removed elsewhere.
- Bundle, maze and general router model the Default (and Power) netclass only; a pair
  netclass with a larger clearance is not seen by them.
- A pair that fails its gate is routed single-ended by the general passes and reported
  as a finding; an accepted pair left partly open stays open and is reported.
- Earlier copper can take the room length matching needs; it then ends
  `no_candidate_passed`.
- Pairs route in walkaround only, and meanders are plain tracks.

Re-check: `tests/test_pipeline_pairs.py` (order, protection, the guard, exit codes, the
unchanged plain chain); `tests/test_pns_once_per_board.py`; a chain run with
`diff_pairs` in its profile lists `pairs` and `length_match` in `pipeline.json`.

## A candidate check: where its time went, and one process instead of three (2026-11-20)

"A candidate check costs 30 to 90 seconds, mostly DRC" was repeated in this file's
earlier entries and in planning. It was never measured per call. Measured now
(`autoroute.check_timing`, with two routing chains running beside it, so absolute
times are a little high):

| engine call of one check | six layers | two layers |
|---|---|---|
| worker: refill, save, count opens | 2.6 s | 0.7 s |
| kicad-cli DRC (inside `boards.verify`) | 4.0 s | 1.5 s |
| kicad-cli DRC with refill | 6.9 s | 3.0 s |
| worker: copper clusters | 1.3 s | 0.2 s |
| one check | 14.8 s | 5.5 s |

Two findings from that:

- **One whole DRC run was computed and thrown away.** `boards.verify` ran kicad-cli's
  DRC after the worker's refill, and every routing gate then ran its own DRC with a
  refill and read only the open count from `verify`. All seven gates now call
  `boards.refill_and_count`. A check is 10.8 s instead of 14.8 s on six layers, with
  nothing else changed.
- **The board is loaded by three processes that each start an engine.** One native
  process can answer all three questions. `kfr_native_ops`' `judge` op loads the board
  with KiCad's own loader, refills, counts opens and pad clusters, and runs the DRC as
  kicad-cli's `JobExportDrc` does, with KiCad's own report writer.

Is the native check the same check? `native_ops.judge_equivalence` runs both on copies
of one board and compares four answers: the open count, every net's cluster count, the
violation multiset, and the multiset of nets the unconnected rows name. On 28 routed
candidates taken at random from two real runs (14 six-layer, 14 two-layer, the rejected
ones included): 28 agree, 0 differ, in 111 s against 228 s.

Two things that looked like findings and were the instrument:

- **kicad-cli's unconnected rows are not repeatable.** The first comparison "differed"
  on one candidate: same counts, same clusters, all 584 violations equal, but 23 of 499
  unconnected rows named other items. Three kicad-cli runs on that one unchanged board
  gave three different lists, and so did three native runs. *Which* two items KiCad
  names for a missing connection is not stable; the nets named and the counts are. Open
  rows are therefore compared by net (`native_ops.open_nets`). The "no new open item"
  clause of the pair and length-matching gates compared item names too and now compares
  by net; when a list is at kicad-cli's cap of 499 rows it is a sample, the clause is
  not read, and the entry says `open_list_capped`.
- **The first corpus run failed 27 times of 28** on the reference side (the worker
  exited 3). Run again, and run alone, the same calls succeeded 28 times of 28. The
  cause was not established; other engine processes were running at the time.

Use: the link closer (`pns.close`) runs the native check first on each routed
candidate. It judges the candidate against its *own* reading of the starting board,
never against kicad-cli's: the exe runs under empty KiCad settings, without the user's
global footprint libraries, so its DRC can differ from kicad-cli's by a constant
(library findings) on a board that uses them. Against kicad-cli's baseline that constant
would have refused every candidate; against its own baseline it cancels (found by
review). A candidate it refuses is dropped without the engine check; one it passes is
still judged by the engine before it is kept. Every tenth candidate is judged by both
whatever the native verdict says, and one differing verdict switches the native check
off for the rest of the pass. The pass report counts all of it (`native_check`:
refused, confirmed, disagreed, failed). So every accepted board is judged exactly as
before, and the native check can only cost a candidate, never admit one. It is opt-in
(`"search": {"native_precheck": true}`), and then used only when the Windows build is
the backend and its executable is the recorded one -- see the trial below.

Also from the review: a gate clause that could not be checked (the open lists at
kicad-cli's cap) had counted as a pass. It is now `None`, reported as not verified
(exit 6), unless the native check's uncapped per-net open counts can answer it.

Re-measured on the final executable (`a6e90b38...`): fill 3/3 and 229/229 polygons
identical to kicad-cli; the check 28/28 candidates in agreement, 112 s against 234 s.

**The trial: same board, but slower, on this pass.** `autoroute.precheck_trial` ran the
link closer twice on a routed two-layer board. Same accepted links, same final state,
same copper. But 720 s with the pre-check against 572 s without (0.79x). Of 106
candidates, 99 failed inside the router (exit 2 or 3) and never reached a check; the
native check judged the rest, agreed with the engine 22 times out of 22, and refused
none of them -- they passed, or went on to the pour re-stitch escape. A check that
refuses nothing only adds its own cost, so the trial exits 6 ("not exercised") and the
pre-check was made opt-in. It can only pay on a pass where many *routed* candidates
are rejected (the 2026-11-18 replay saw 461 rejected of 788 routed on another pass); that
has not been measured with it yet.

Re-check: `python -m kicad_fusion.autoroute.check_timing <board> <work>`;
`python -m kicad_fusion.autoroute.native_ops judge-corpus <work> <board>...` (exit 0 all
agree, 5 one differs, 6 one could not be compared);
`python -m kicad_fusion.autoroute.precheck_trial <board> <profile> <work>`;
`tests/test_native_ops.py`, `tests/test_pns_precheck.py`.

## Where a link pass really spends its time: the pour re-stitch, not the router (2026-11-20)

After the native pre-check saved nothing (entry above), the same link pass was taken
apart. On the two-layer board: 106 candidates, 572 s wall time, 8 side by side.

- **Router calls took 64 s in total.** 99 of 106 candidates failed inside the router,
  71 of them "Via waypoint blocked" (a via site the maze model calls legal that KiCad's
  router cannot reach or place), but those fail in about a second each.
- **Four candidates took most of the pass.** Each had closed its link but split the
  ground pour, and went on to `contact_via.stitch`, which tried via sites one after
  another, 12 to 21 per candidate at about 10 s each (a refill, a DRC and two cluster
  reads per site): 149, 177, 192 and 82 s. Most sites sat on islands that could not
  lower the open count.

So `contact_via.stitch` now tries sites four at a time (`SITE_JOBS`, kept small because
a stitch also runs inside each of the link closer's parallel candidates), and reads the
round's unchanged starting board once instead of once per site. The first accepted
site *in site order* still wins. One subtlety, caught by a test before it ran: a site
judged after the winner of its batch was judged against a board that is no longer
current, so it must stay untried and be tried again in the next round, as the
one-at-a-time search does.

Re-run of the same pass on the same board: 426 s against 572 s (26% less), with the
same accepted links and the same final copper (multiset). The four stitches took 85,
135, 120 and 69 s. Less than four times faster because each site trial has fixed costs
and the stitches run inside candidates that are themselves running side by side.

Not touched yet: the 71 "Via waypoint blocked" requests. They are cheap one by one, but
each still costs a copy of the board's electronics and a router process; a pre-filter
using the router's own via-placement check could drop them before they are made.

Re-check: `tests/test_contact_via_stitch.py` (the same vias as one-at-a-time, the
first helping site in order, sites really side by side, one cluster read per round);
re-run a link pass and compare its copper with an earlier run's.

## A link pass filled a 2 TB drive with rejected candidates (2026-11-21)

The six-layer link closer (`pns.close`) copied the whole project into every
candidate folder and kept it. Measured on the drive afterwards: 2012 candidate
folders of one pass held 51.3 GB (about 25 MB each); the next pass made 6448 and
the drive reached 0 bytes free, so the run failed on a write mid-candidate. Only
an accepted candidate's board is read again; a rejected one is evidence through
its report rows and sha256.

Now (`autoroute/disk.py`): after each batch the link closer and the shortener keep
only the top-level `.json` files of every candidate folder (the accepted board was
copied to `accepted-NN` first), and mark the entry `board_pruned`;
`"search": {"keep_rejected_boards": true}` keeps them. Each chain step, link batch
and shortener net first checks free space against `search.min_free_gb` (default
5); below it the chain records `stopped_disk_space`, skips every later step, and
exits 2 with the last accepted board.

Re-check: `tests/test_disk.py`.

## Model fit is checked before a model is used, on both sides (2026-11-20)

`verify/model_fit.py` checks every assigned 3D model against its footprint: file
hash, units, plan position, pads reached, side, seat, height and orientation. It
reads only. The OpenCascade bindings it needs are now a recorded tool
(`toolchain.json` `ocp_bindings`, one PyPI wheel, every file re-hashed before
`import OCP`); `KFR_OCP_BINDINGS` is an explicit override only.

Measured while building it:

- **The placement law, against the engine.** A model point lands at footprint-local
  `(x, -y)` on top and `(x, y)` on the bottom, after scale, `Rz(-rz) Ry(-ry) Rx(-rx)`
  and the offset; its z is its height above the seat plane of its own side. KiCad
  10.0.6 exported a synthetic board (top and bottom parts, footprint angles 0, 30,
  90, 180, a model offset, model rotations about z and about x) and the read-back
  bounds equal the prediction within 0.002 mm in x, y and z.
- **The engine's seat planes are not the stated thickness apart.** On a 1.6 mm board
  without a stackup the exported board body is 1.51 mm thick (z 0 to 1.51) and
  models seat at z = 1.595 (top) and z = -0.085 (bottom): 1.68 mm apart. The same
  two numbers were already recorded above from the GLB export.
- **A footprint without a courtyard still has a body reference.** Converted
  footprints here carry a drawn Fab body and no courtyard; the check falls back to
  the Fab outline and names the reference it used. Without either, centre and
  outline are `not checked`, not passed.
- **Reaching a pad is not an orientation proof.** A connector body covers its pad
  row in a half turn as well, and a square package in all four quarter turns. The
  orientation check passes only when the assigned turn alone reaches every pad;
  otherwise it says `not checked: no orientation feature`.
- **Four captures can be one picture.** The first both-sides capture wrote four
  byte-identical images: the board panel was below the viewport, so every press of
  Top or Bottom was photographed as the page header. `shot_review_sides.mjs` now
  scrolls the view's own panel into the viewport and fails (exit 5) when two
  captures have the same sha256.

Re-check:

```bash
PYTHONPATH=src python -m kicad_fusion.toolchain verify ocp_bindings
PYTHONPATH=src python -m unittest tests.test_ocp_bindings tests.test_model_fit
# with KFR_KICAD_ROOT set: the law against the engine's STEP export
PYTHONPATH=src python -m unittest tests.test_model_fit_native
node tests/browser/shot_review_sides.mjs <served-url> <out-dir>
```

## Board thickness: the 1.6 mm nobody decided, and which face the 3D heights hang from (2026-11-20)

A board whose owner states 1.0 mm carried 1.6 mm everywhere, and nothing reported it as
a default. The value had three independent origins, none of them a decision:

- **The synthesis writer held a literal.** `emit/kicad_pcb.py` wrote
  `(general (thickness 1.6))` for every spec, and the generated facts file printed
  "board thickness: 1.6 mm" as a fact about the board.
- **The importer writes its default whatever the source says.** Measured with three
  invented two-layer sources: one stating no stack, one whose legacy parameters sum to
  0.536 mm, one whose layer stack table sums to 0.77 mm. All three arrived at 1.6 mm,
  with no `(stackup ...)` section. The importer does not read either statement.
- **A board file that states no thickness is exported at 1.6 mm too.** The engine
  supplies the default silently.

A source document can state its stack twice, and the two need not agree:

- The legacy design-rule parameters: `layerSetup` names the copper layers, entry *n* of
  `mtCopper` is layer *n*, entry *n* of `mtIsolate` the isolation below it. That rule is
  the documented one; it has not been checked against the source tool here.
- A native document numbers its layers past the end of those 16-entry lists
  (`(1+2*63+64)`), so the rule has no entry to read. That is reported as
  `not_resolvable`, with the same figures read by stack position given beside it and
  labelled as a reading. On one native four-layer document: 1.99 mm by position.
- The per-layer `layerstackup` table of a native document. On the same document:
  0.14 mm copper + 0.967 mm dielectric = 1.107 mm, 1.1978 mm with solder mask and
  surface finish. The slab of that document's 3D assembly is recorded as 1.037 mm (not
  re-measured here): the table's total less its two 0.035 mm outer copper layers.
  Whether the table is a designer's stack or a template default cannot be told from
  the file; the owner's stated value was neither.

What the engine does with a thickness (measured on synthetic boards, one stock model on
each face, through `kicad-cli pcb export glb`):

- Board thickness is copper + dielectric + solder mask of the stack. A board with no
  `(stackup ...)` gets a default stack around its general thickness: 0.035 mm per copper
  layer, 0.01 mm per mask.
- The exported body is everything between the two outer copper layers. Inner copper is
  inside it: a four-layer stack with 0.07 mm inner copper exports the same 0.91 mm body
  as one with 0.035 mm. Outer copper is not: 0.07 mm outer copper on a 1.0 mm board
  gives 0.84 mm. So the body is thinner than the declared thickness by the outer copper
  and both masks, 0.09 mm on the default stack. A check that compares a declared
  thickness with a measured slab is comparing two different lengths.
- **A detailed stack wins over the general thickness.** General 1.6 mm beside a stack
  summing to 1.0 mm exports a 0.91 mm body. Setting the general value alone on such a
  board changes nothing the export follows.
- **The export hangs the board upward from its bottom face.** The bottom dielectric face
  is at up = 0 for every thickness. A thinner board keeps every bottom-side height and
  lowers its top:

  | declared | body bottom | body top | top model origin | bottom model origin |
  |---|---|---|---|---|
  | 1.6 mm | 0 | 1.51 | 1.595 | -0.085 |
  | 1.0 mm | 0 | 0.91 | 0.995 | -0.085 |
  | 0.4 mm | 0 | 0.31 | 0.395 | -0.085 |

  The two model-origin planes are one board thickness plus 0.08 mm apart. This is the
  board-independent form of the "1.595 / -0.085" figures recorded above for a 1.6 mm
  stack; only the first of them depends on the thickness.
- The engine leaves a `.kicad_prl` beside any board it exports. Measuring a board in
  place writes into its project.

What changed:

- A spec states `board_thickness_mm` (a positive plain decimal; no default is filled
  in). The writer writes that value and the facts file prints it with its origin.
- A spec that states none still builds. Refusing it would stop every existing spec over
  a value that changes no netlist and no DRC result, and the engine applies its default
  to a silent file anyway. So the default is written explicitly and reported for what
  it is: the facts file says `not_verified`, `kfr route` exits 6 on an otherwise clean
  board, and the gate's new hard clause `F11_board_thickness` is `not_verified`. A hard
  clause takes no waiver; the way through is a person stating the value in the spec.
  The clause fails (exit 5) when the board carries another value than the spec, or when
  its stack and its general thickness disagree.
- An import reports `board_thickness` in its report and in
  `<board>.import-thickness.json`: the value the importer wrote, what the board
  carries (`engine default`), and either `not stated by source: engine default` or
  `source stack sum X mm` with the basis. `verified` is always false. The source sum is
  not applied to the board.
- `python -m kicad_fusion.board_thickness set` writes a new board with the thickness a
  person decided and a record beside it (who, when, old and new value, both hashes);
  `check` compares a board with its record (0 match, 5 differs, 6 no record; what a
  match requires was tightened afterwards, see the next section). The stack
  rule: nothing is scaled. A detailed stack that sums to another total is refused with
  every layer named, until `--dielectric-plan` names the new thickness of each
  dielectric layer that changes; copper and mask are not changed by this command. The
  rewrite is confined to the thickness tokens and that is checked by parsing both files.
- The import repair `thickness_mm` now refuses the same disagreement instead of writing
  a general value the export would not follow.
- `review/thickness3d.py` measures where an export puts the faces and each placed
  model, on a copy in a new directory, and compares two boards.

Limits, none of them repaired here:

- `review/glb_features.py` finds the board body as "taller than 0.5 mm". Measured on the
  default stack: boards declared 1.0, 0.6 and 0.59 mm pass that step, a 0.4 mm board
  (0.31 mm body) stops it with an assertion, and with it the review's 3D build.
  `thickness3d` takes the tallest non-metal surface instead.
- `review/step3d.py` and `review/assembly_models.py` compare the board's general
  thickness with a source assembly's slab. By the measurement above those are different
  lengths, and a board with a detailed stack is read by its general value there.
- A model offset taken from a source assembly as "origin above the slab" is added on
  top of the engine's own 0.085 mm. On one board with such offsets (0.0804 mm each) the
  model origins sit 0.1654 mm off the body faces, on both sides, at either thickness.
- The STEP export was not measured, only the GLB export.
- The record is the designer's requirement. A fabricator's confirmation of the stack is
  a separate fact and stays `not_verified`.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_board_thickness            # no KiCad
KFR_KICAD_ROOT=<kicad> PYTHONPATH=src python -m unittest tests.test_board_thickness_engine
python -m kicad_fusion.board_thickness source <source board document>   # both statements
python -m kicad_fusion.board_thickness check <board.kicad_pcb>          # 6 without a record
python -m kicad_fusion.review.thickness3d <board> --out <new dir> --compare <other board>
```

## Board thickness: three checks that could not fail (2026-11-21)

An independent reading of the work above found three places where a check passed
without having checked anything. Each is the same shape: the instrument was compared
with itself.

- **The height instrument judged the export against the value the export follows.**
  `review/thickness3d.py` derived its expected body from the stack sum, which is what
  the engine uses, so a board stating 1.6 mm beside a stack summing to 1.0 mm was
  `passed`, exit 0, and no test ever produced `findings`. Measured through the engine on
  that board: body 0.91 mm, the stack's; the general value would give 1.51 mm. It is now
  a finding (`declaration_inconsistent`, exit 5) carrying both numbers, the body each
  would give, and which of them the measured body follows. A body that is not the
  declared thickness less its outer copper and mask is a second finding
  (`body_not_as_declared`). The judgement is plain arithmetic (`judge`), driven to both
  findings without the engine by a stand-in exporter, and to the first one through the
  engine.
- **`check` matched any record whose number equalled the board's.** It asked for no
  author and no date beyond the keys existing (blank strings passed), compared no hash,
  and reported `board_changed_since_record` without acting on it. The engine default
  equals itself: measured, a default board beside a record with a blank person, a blank
  date, a hash of `x` and the number 1.6 was `match`, exit 0. Now exit 0 needs a record of the right kind that names a person and a real date and
  is bound to exactly these bytes. A record lacking any of that is exit 6. A board that
  is not the bytes the record is bound to is exit 5 with both hashes, also when its
  thickness is unchanged; `bind` appends the board's present hash to the record, by a
  named person on a date, and refuses (exit 5, record untouched) when the board no
  longer carries the recorded thickness. A board whose stack contradicts its general
  thickness is exit 5 with or without a record; before, a missing record hid it behind
  exit 6.
- **`set` read its argument with `float()`.** `1_0` became 10 mm and `1e0` 1 mm, and
  `2026-02-30` passed a digit pattern; both went into the decision record. The spec
  grammar already refused those spellings, so the two entry points disagreed. There is
  now one reader, `board_thickness.thickness_mm`, used by the spec key and the command
  line: digits and at most one point, ASCII only, inside an accepted range. The range is
  an input with defaults of 0.1 to 10 mm (`--min-mm` / `--max-mm`,
  `board_thickness_range_mm` in a spec); it is a guard against a slipped key and implies
  no fabricator's limits. The record carries the range used. A date must match
  `YYYY-MM-DD` and be a real calendar date: the pattern alone accepts 30 February, the
  calendar alone accepts `20260102` and week dates. A refusal is exit 2 before anything
  is read or written.

Smaller, found by reading the same diff:

- The spec grammar's number tokens used `\d`, which matches every script's digits; they
  are ASCII now, so the grammar and the command line accept the same spellings.
- A dielectric plan and a record state numbers as JSON numbers. Text is refused there
  too: `"0_91"` was read as 0.91 by the same `float()`.
- The import repair `thickness_mm` accepted `True` (finite and positive). It takes a
  number.
- `thickness3d` printed the general thickness as "declared" with nothing beside it; it
  now prints the thickness the engine works from as well.

Limits:

- A record is not a signature. Anyone who can write the file can write a name, a date
  and a hash; what changed is that doing so is now a deliberate act with a name on it,
  not something a default does by itself.
- The accepted range does not catch a plausible wrong value: 1.6 typed for 1.0 is
  inside it.
- `bind` trusts the person it names. It checks that the thickness is unchanged, not what
  else changed in the board.
- A date in the future is a real calendar date and is accepted.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_board_thickness            # no KiCad
KFR_KICAD_ROOT=<kicad> PYTHONPATH=src python -m unittest tests.test_board_thickness_engine
python -m kicad_fusion.board_thickness set <board> 1_0 --out <new> --authorized-by NAME --date YYYY-MM-DD   # 2
python -m kicad_fusion.board_thickness check <board.kicad_pcb>          # 5 after any later edit, until bound
python -m kicad_fusion.review.thickness3d <board stating two thicknesses> --out <new dir>   # 5
```

## Pour fill, KiCad against Fusion: the file stores the fill, and two real boards agree to 0.5 % (2026-11-20)

The claim to test was the designer's: a pour fills almost the same in KiCad and in
Fusion when the parameters are right. Everything about Fusion below is read from files
it saved and from this repository's code. Nothing was run in the application.

**A saved Fusion board holds its computed fill.** Each `<polygonpour>` carries the drawn
ring as its direct `<polygonoutlineobjects>` and the fill in `<polygonfilldetails>`: one
`<polygonshape>` per island, with `<polygonoutlinesegments>` (the closed boundary) and
`<polygonholelist>/<polygonholesegments>`. In three archives read, every stored shape is
a valid polygon of straight vertices, and its boundary is the copper edge itself, not a
centre line to be widened. So no Gerber export is needed to compare. A board this
repository exports carries no such element: the fill appears after Fusion has opened,
filled and saved it. One returned archive shows that happening for a pour the exporter
wrote (`isolate`, `rank`, `orphans` as written; Fusion added `hatchspacing="1.27"` and
the fill).

**The instrument.** `verify/pour_fill.py` reads KiCad's saved `filled_polygon` rings
(holes are cut in by slits; the ring's own signed area is the check on resolving them)
and the stored Fusion shapes, and reports per copper layer and net: both areas, the
symmetric difference, and the distance between the two edges sampled every 0.05 mm
(largest, median, 95th percentile, share beyond the tolerance). Fusion `(x, y)` is KiCad
`(x + dx, dy - y)`; the frame is the export report's or `0 0` after the importer, and
is never fitted. Stated tolerances: 0.05 mm at an edge, 2 % of the larger area. A file
with no stored fill is `not_verified`, exit 6.

**Two real boards, no export involved.** A four-layer design's Fusion board was imported
(the importer rebuilds its pours, `apply_design_rules` carries the source rules), KiCad
10.0.6 filled it, and that fill was compared with the fill stored in the same Fusion
file. Then the same for that design as Fusion returned it after an export.

| board | layer / net | KiCad mm2 | Fusion mm2 | area | sym. diff | edge p50 | edge p95 | edge max | edge beyond 0.05 mm | islands K / F |
|---|---|---|---|---|---|---|---|---|---|---|
| as designed in Fusion | top, pour net without pads | 1367.93 | 1366.53 | -0.10 % | 0.15 % | 0.0005 | 0.024 | 0.808 | 0.21 % | 7 / 8 |
| | bottom, same net | 1441.06 | 1439.60 | -0.10 % | 0.13 % | 0.0005 | 0.026 | 0.066 | 0.08 % | 8 / 8 |
| | inner 1, ground | 1544.01 | 1542.79 | -0.08 % | 0.10 % | 0.0005 | 0.036 | 0.058 | 0.13 % | 1 / 1 |
| returned after an export | top, ground | 1288.50 | 1282.35 | -0.48 % | 0.54 % | 0.0005 | 0.025 | 0.766 | 0.62 % | 4 / 2 |
| | bottom, ground | 1407.85 | 1401.91 | -0.42 % | 0.46 % | 0.0025 | 0.025 | 0.424 | 0.85 % | 3 / 1 |
| | inner 1, ground (two pours) | 1533.72 | 1527.44 | -0.41 % | 0.51 % | 0.0245 | 0.036 | 0.361 | 1.39 % | 1 / 1 |

Both exit 5: a largest edge distance is beyond 0.05 mm on every layer. What the numbers
say and what was traced:

- **The median of 0.0005 mm is KiCad's own margin**, not luck. KiCad's fill stands
  0.0005 mm further off than the clearance asked for (measured on the test board: 0.3005
  for 0.3, 1.0165 for 1.016). Fusion's stored edge sits on the clearance.
- **Fusion measures the edge clearance from the edge of the outline line; KiCad from its
  centre.** On the first board the outline is drawn with zero width and the two fills
  meet at 0.0005 mm. On the returned board the exporter had written the outline with its
  KiCad width of 0.05 mm, and KiCad's copper reaches 0.0244 mm further out along every
  board edge (0.025 less the margin). That band is most of the 0.4 % area difference.
  The exporter writes the line width as drawn and does not correct for this.
- **KiCad does not save a zero-width outline**: `(stroke (width 0))` on `Edge.Cuts` comes
  back as 0.1. A width of 0.002 is kept.
- **One speck.** On the first board's top layer Fusion keeps a 0.2 x 0.2 mm piece
  (0.033 mm2) that KiCad drops; without it the largest edge distance there is 0.096 mm.
  Cause not established.
- **Around mounting holes and fiducials KiCad's copper comes about 0.015 mm closer**
  (bands 0.014 and 0.016 mm thick that only KiCad has, at four holes and two
  fiducials). The other largest edge distances of that board, 0.058 and 0.066 mm, were
  not traced.
- **Through pads inside a pour.** On the returned board the stored Fusion fill covers
  the 0.35 mm drills of three pads of one part and KiCad's does not, and the copper
  between those pads differs (0.25 mm2 pieces, slivers of 0.1 mm2). That is where the
  largest edge distances of that board are. Not resolved; features A and B of the test
  board exist to measure it.

The comparison of the second board goes through an export and an import, so a
difference there can be a conversion difference and not a fill difference. One known:
the pads in question arrive in KiCad 0.058 mm larger than the Fusion file states them
(the native minimum annulus, recorded above).

**What the exporter carries per pour** is `fusion_board.POUR_SETTINGS`, bound to the
written attributes by a test: net, layer, outline, clearance (`isolate`), minimum width
(`width`), spoke width (`thermalwidth`), priority (`rank = 6 - priority`), island
removal (`orphans`), and per pad solid or relief (`thermals`). Not written: the thermal
gap, the edge clearance and the net class clearance, which stay the template's design
rules (`slThermalIsolate`, `mdCopperDimension`, `mdWireWire` and the like); the zone's
own pad connection mode; hatch fill; a pad's spoke angle. A zone on several layers is
written once per layer and reported; an outline with an arc is refused. The defect
recorded under the keepouts above is fixed: a pour written with `(layers ...)` no
longer fails the export with `KeyError: 'None'`.

**The test board** (`boards/pour-fill-test.json`, `verify/pour_fill_fixture.py`) is
generated: two layers, 50 x 30 mm, features A to K labelled in silkscreen, each with
its probes and the value the description intends. Its retained-rule values are set
equal to the template's rules, and the mapping table checks that from the two files.
KiCad fills every feature as intended: four spokes of 0.4 mm and a 0.254 mm gap; solid
pads; 0.3005 mm to another net's pad, track and via; the 0.30 mm neck present at
0.299 mm and the 0.20 mm neck gone; the enclosed island removed; the keep-out empty with
the copper stopping on its line; the lower-priority pour kept out of the overlap;
1.0165 mm to the board edge and to a cut-out drawn with a 0.2 mm line; the copper ending
on a drawn pour edge.

A new board has no native document. `fusion_board.new_board_template` derives one from
an archive that exists as data: stack, rules and settings kept; the other board's
elements, libraries, signals, sketch link and cached `boardshape` dropped, and the
shape written again from the new outline in the form read from saved documents. The
archive is repacked with only the board replaced, so it still holds the template's
schematic and 3D document; the board is also written alone as `.brd`.

The dry run proves the comparison and nothing about Fusion: KiCad's own fill written
into the exported board in the stored form compares at exactly zero (exit 0); the same
with one relief closed and one layer shrunk by 0.1 mm names features A, D and K and
both layers (exit 5); the untouched export is exit 6; a missing file is exit 2. An
agreement at exactly zero is what writing and reading the same polygons must give. It
says the two readers and the frame are consistent with the exporter's outline, which
is written by other code, and the tests read Fusion XML written by hand in Fusion's
frame.

Not verified: that Fusion opens the generated archive or the bare board; what it does
with a written `boardshape`; how it fills the test board. That is the measurement the
returned file gives. (The archive is no longer what is uploaded, and the dry run has
five cases: see the next section.)

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_pour_fill tests.test_pour_fill_fixture tests.test_fusion_pour_export
# the engine tier of test_pour_fill_fixture needs KFR_KICAD_ROOT

python -m kicad_fusion.verify.pour_fill_fixture package boards/pour-fill-test.json <template.f3z> <new folder>
#   exit 6: built and self-checked, Fusion's side not verified; 5: KiCad's fill is not as intended; 2: tooling
python -m kicad_fusion.verify.pour_fill <filled.kicad_pcb> <returned .f3z|.fbrd|.brd> \
    --export-report export-report.json --features <name>.features.json --exported <exported file>
#   exit 0 within tolerance, 5 beyond, 6 no stored fill, 2 bad input
python -m kicad_fusion.verify.pour_fill_fixture import-compare <fusion .f3z|.brd> <new folder>
#   a real design: import, fill in KiCad, compare with the fill the file stores
```

## Pour fill test: upload the board alone, return a board file, check the design first (2026-11-20)

The first test package was judged not ready on four counts. Each is settled below from
files; everything about Fusion is read from files it saved. Nothing was run in the
application.

**A repacked design archive is the template design to whoever opens it.** Read from the
two-layer archive used as template: its design's name is stored in the design
description (12 times), in the manifests of the board (5), schematic (1) and project (9)
documents and in two streams of the project document (4 each), the last five as UTF-16
inside binary members; the project document embeds four pictures; and the members of the
3D document are zip-compressed with method 93, which the standard library of Python 3.11
does not read. `emit/fusion.repack` replaces the board and copies the rest, so the
archive would arrive under the other design's name with its schematic and 3D model. One
earlier round trip is consistent with Fusion taking the name from inside the archive:
every archive exported there carried a generic file name, and the design that came back
is named as the archive's inside says. Which file was uploaded under which name is not
recorded, so that is an observation, not a proof.

**The upload is therefore the board document alone, a `.brd`.** It holds no schematic,
no 3D document, no project and no name of the template; `pour_fill_fixture.export`
searches the written bytes for every name the template's design description states and
refuses to write a board that contains one. What it keeps of the template is listed per
section in the export report: design rules with the layer stack, layer table, net
classes, grid, editor, autorouter and preview-colour settings, each unchanged. The board
says what it is in silkscreen. Not verified: that Fusion opens a bare board document
written by this exporter, and what name it gives it.

**Which saved form holds the stored fill.** `pour_fill.stored_fill_survey`, on the files
available:

| form | files read | pours | pours with a stored fill |
|---|---|---|---|
| design archive `.f3z` | 4 | 14 | 14 |
| board file `.fbrd`, saved on its own | 1 | 5 | 5 |
| plain `.brd` written by Fusion | 0 | - | - |

The one board file holds the same board document, byte for byte, as the board inside
that design's archive exported a minute later. Its manifest is 444 bytes and does not
contain the design's name; the board document nested in an archive has one of 5 to 15 kB
that does. So the return form named to the designer is `.fbrd` (`pour_fill.RETURN_FORM`),
a plain `.brd` is "not proven", which is not "does not carry it", and a returned file
without a fill is told which form to export (`no_fill_advice`). One file is thin
evidence for a form; it is the only one there is.

**The design is compared before the fill.** `pour_fill.design_changes` holds the returned
file to the exported one as multisets of pads (where their part puts them), tracks,
vias, outline shapes and holes, keep-outs, pour outlines, pour settings and design
rules, lengths within 0.0001 mm. A change is the verdict `design_changed` (exit 5),
listed first, and the fill of each copper layer it bears on is `not_comparable` with its
numbers kept.

The instrument was pointed at one real pair first, an archive this repository exported
and the design Fusion returned: 145 of 145 pads, 36 of 36 vias, 8 of 8 outline shapes,
30 of 30 keep-outs and 4 of 4 pour outlines matched. What Fusion had re-spelled on
saving, and the comparison has to see through:

- a pour exported with `isolate="0"` and `orphans="no"` saved without either attribute;
  a rank and a non-zero isolate kept as written; `hatchspacing="1.27"` added;
- a pad's `rot="R0"`, `thermals="yes"`, `stop`, `cream` and `shape="round"` left out,
  `solderMask` added; a via's `shape="round"` left out;
- the library renamed and given a urn, package names upper-cased;
- a part's `x="-16.649999"` saved as `-16.65`;
- a restrict written as `<polygon layer="41">` saved as `<polygonshape layer="41"
  restrictlayers="1">` (read back through `eagle_compat`, as the importer does);
- eight airwires on layer 19 inside the signals, which are not tracks.

What was left on that pair: two tracks of one net gone and four new (a re-route), and
three annular-ring rule values, `0.2032mm` in every exported archive and `10mil` in the
return and in the original design. Whether Fusion or the designer set them back is not
established. A rule the export does not state at all is listed as written by Fusion, not
as a change.

The dry run now reaches five verdicts on synthetic returns: agreement as a bare document
and in the container form of the return (0), a different fill (5), an edited design --
a surface part moved 0.5 mm, a top track deleted, the top pour's isolate changed -- named
as pad, track and pour setting with only the top layer taken out of the comparison (5),
and the unfilled export (6) with the advice to export a board file.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_pour_fill tests.test_pour_fill_fixture
python -m kicad_fusion.verify.pour_fill_fixture forms <files Fusion saved> ...
#   exit 0: a board file holds the fill of every pour; 6: none of the files shows it
python -m kicad_fusion.verify.pour_fill_fixture package boards/pour-fill-test.json <template.f3z> <new folder> \
    --evidence <files Fusion saved> ...
#   exit 6: built and self-checked, Fusion's side not verified
```

## A net class without its schematic fields draws no wires (2026-11-21)

A converted schematic showed its symbols and labels and not one connection. The wires
were in the file: one sheet held 146 `(wire ...)` entries, 4.8 m of them, none of zero
length, and 22 junctions, written the normal way (`(stroke (width 0) (type default))`,
`(diameter 0)`), which means "use the default". The engine's own export of that sheet
(`kicad-cli sch export svg`) put all 146 wire paths into one group styled
`fill:none; stroke:none;` and drew each junction with `r="0.0001"`. Nothing was hidden
by the page: the picture the engine made was empty.

**The cause is in the project file, not in the sheet.** Its `Default` net class listed
the board fields only (clearance, track width, via size, differential pair).
`wire_width`, `bus_width` and `line_style` were absent. The engine writes all three into
every class of every project it saves, and it does not fill them in when it reads a
class that lacks them: such a class has no wire width, and "use the default" then means
no stroke. Measured on the 56 project files the installation ships: 54 of the 55
`Default` classes and all 40 other classes carry `wire_width 6`, `bus_width 12`,
`line_style 0`; one carries `bus_width 6`; none lacks a field. The bare new-project
template lists no class at all, and a project without any class is drawn correctly --
the engine then builds its own `Default`. So the defect is specific: a writer that adds a
net class for the board rules and stops there. The conversion did exactly that
(`emit/kicad_pcb.apply_design_rules`), so every project it converted was affected.

Measured through the engine on a converted fixture, the same sheet three times:

| project file | wires drawn | junctions drawn |
|---|---|---|
| as the conversion writes it now | all | all |
| the three fields taken out of its class | none (`stroke:none`) | none (`r=0.0001`) |
| that file after `schematic_defaults repair` | all | all |

**What changed.** Every writer of a net class adds the schematic fields
(`schematic_defaults.fill`; the values are data read from the shipped files, in
`schematic_defaults.json`, not numbers in code). An existing file is repaired by a
command that adds only what is absent: it first re-serialises the file unchanged and
writes nothing unless that reproduces it byte for byte, so the new file differs from the
old by the added members and nothing else -- no board rule moves. Exit 0 nothing to add,
5 fields added (a finding was repaired), 2 bad input. A step that copies a project file
(a playground, a linked import) still carries what its source carries; for those the
schematic evidence build now compares every wire and junction of each sheet with the
export, by end points and not by count, and a sheet whose wires are drawn with no stroke
is a failed check (`schematic_wire-drawing`), not an empty picture. A wire it cannot find
in the export at all is `not_verified`.

An earlier remedy stays as it is and is no longer needed for this cause: `--plot-template`
fills the drawing defaults on a plot-only copy and leaves the project itself deficient.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_schematic_defaults tests.test_schematic_wire_drawing
KFR_KICAD_ROOT=<installation> PYTHONPATH=src python -m unittest tests.test_schematic_defaults_engine
python -m kicad_fusion.schematic_defaults check <project.kicad_pro>    # 5: fields missing; writes nothing
python -m kicad_fusion.schematic_defaults repair <project.kicad_pro> --report <report.json>
```

## A reader that walks pads misses fiducials and holes that have none (2026-11-21)

Two things on one board were selectable in the 2D view and not drawn in it, and both for
the same reason: the view, like most readers of a board file, walked pads and drills.

**A fiducial can be a drawing.** Six fiducial footprints, three on each side, had no pad.
Each was a filled circle on the copper layer of its side (centre-line radius 0.375 mm
with a 0.75 mm stroke, so a 1.5 mm dot), a filled circle on the mask layer (a 4 mm
opening) and a courtyard circle. The 3D export showed them, because it renders copper;
the 2D view did not, because it rendered pads. It now draws graphics on the outer copper
layers with their own stroke and fill, in the copper group of their side, and their mask
circles in the mask-edge layer.

**A hole can be a drawing too, and then it is not a drill.** The same board had four
mounting holes and "two drilled holes". The two were the 0.35 mm pad drills of two
thermal pads. Each mounting hole was a circle on the outline layer inside a footprint
without a pad: a cut-out, 1.6 mm across, in a footprint whose name and value both say
1.8 mm. It is cut with the outline, so it is in no drill file, no drill table and no
"drilled holes" layer. The 2D view lists such circles as a layer of their own, drawn as a
dashed ring and labelled *cut-out in the outline, not a drill*; `verify/holes.py` lists
every hole-like feature with its kind and reports a hole that is only a cut-out and a
diameter that contradicts the footprint's own name, with both numbers and without
choosing between them.

The circle law both rest on: a circle is stored as its centre and a point on its centre
line; with stroke width `w` and centre-line radius `r` the drawn disc reaches `r + w/2`.
On the outline layer the stroke does not count -- the board edge is the centre line.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_review_board_graphics tests.test_verify_holes tests.test_verify_fiducials
python -m kicad_fusion.verify.holes <board.kicad_pcb>            # 5: findings; the board is never written
python -m kicad_fusion.verify.fiducials check <board.kicad_pcb>  # 6 without the required numbers and their source
```

## A Fusion board outline lives in three places, and the 3D PCB follows the sketch link (2026-11-25)

Replacing only the outline wires (layer 20, "Dimension") of a Fusion board document is
not enough. The document holds the outline three times:

1. the layer-20 `wire`/`circle` elements in `drawing/board/plain` -- what the 2D editor draws;
2. `drawing/board/boardshape` -- a cache: the outer ring counter-clockwise as
   `polygonoutlinesegments`, each cut-out as `polygonholesegments` under
   `polygonholelist`, arcs as straight pieces, each ring closed by repeating its first vertex;
3. `drawing/board/sketches/sketch[@type="outline"]` -- a link from the outline to a
   sketch in the archive's 3D PCB document (`constrained="yes"`). The archive's
   `DesignDescription.json` gives the 3D document `BoardOutlineLinkType: "1"`.

**Observed:** with (1) replaced and (2)/(3) kept, the owner opened the file, placed parts,
saved and pushed to 3D: the 2D editor showed the new outline, Fusion had recomputed (2)
from it on save, and the 3D PCB still extruded the old 160 x 100 mm rectangle. That was
read from the 3D document's own preview image (the members of the `.f3d` are zstd,
ZIP method 93). The link (3) is what remained of the old shape, so the conclusion is
that the 3D board follows the linked sketch, not the 2D outline. `fusion_board.new_board_template` already drops (3) and rewrites (2)
for the same reason; `emit.fusion_outline` re-derived the outline write without it.

`emit.fusion_outline` now replaces all three: wires from the DXF, `boardshape` written
from the same contours (arcs in steps of at most 5 degrees), the outline sketch link
dropped. Its `boardshape` for the test sensor matched the one Fusion computed itself
on save: same vertex counts (86 outline, 146 hole), areas within 0.005 mm^2.

Not verified: that Fusion regenerates the 3D PCB from a file written this way. The
tool's report says so (`not_verified`) until an owner's push-to-3D confirms it; update
this entry with that result.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_dxf_outline
python -m kicad_fusion.emit.fusion_outline DESIGN.f3z DRAWING.dxf OUT.f3z   # report: board_cache.sketch_link
python -m kicad_fusion.emit.dxf_outline BOARD.kicad_pcb DRAWING.dxf NEW.kicad_pcb  # same contours into KiCad
```

## An owner's return carries library identity, a renamed part and schematic drawing -- read it back whole (2026-11-25)

Measured over one afternoon of owner returns from Fusion on a 2-layer board:

- **Library identity.** The owner bound ten fiducial/hole parts to his managed library
  (a managed library with a cloud URN and `package3d_urn`); the export, built from an older template, put
  them back into the generated `CurrentDesign` library and the owner lost them. The mechanism
  existed (`library_binding_registry` in the export config, `emit.fusion_bindings.restore`)
  but was never configured, and nothing refreshed template or registry after a return.
  `review.fusion_readback` now makes every returned archive the export template and captures
  the registry against the project it publishes (`refresh_native_library`); a `.flbr` beside
  the returned file becomes `models3d_library`; `standalone_library` names `CurrentDesign`.
- **A renamed part.** Fusion saved `U$1`..`U$10` back as `1`..`10`. KiCad's EAGLE importer
  writes a reference with no letter prefix as `UNK1`. `fusion_bindings.native_name` binds all
  three spellings to one part (exact, after the `$`, after `UNK`); `roundtrip.merge.frame`
  compares under the native name.
- **Schematic drawing.** The owner's connection lines were dropped for several revisions
  because a hand recipe drew only pin stubs and labels; the netlist was right and the drawing
  was not. `fusion_readback` redraws every net whose terminals or wires differ from the
  review's own last export, from the owner's wires, labels and junctions (Fusion frame x, -y).
- **Element attributes.** Binding a managed part restored its library, package and 3D link on the
  board element but not the element's own `<attribute>` children (MPN, VENDOR, VPN, PACKAGE ...):
  Fusion then reported 80 consistency errors (10 parts x 8 attributes, "Attribute VPN of part 9 not
  found in board"). `fusion_bindings.restore` now carries them, moved with the part; a regenerated
  export then matched the owner's file element for element and part for part (0 differences).
- **Moved symbols** cannot be read back this way (the owner's wires no longer land on the KiCad
  pins); the read-back refuses and names them. One return (an older base) was refused so.
- **Stale page, refusing KiCad button.** Each publication changes the KiCad package; a page left
  open then sent the old package's hash and `/api/kicad/open` refused it. The server now opens
  the current package and tells the page to reload.

Re-check:

```bash
PYTHONPATH=src python -m unittest tests.test_owner_readback tests.test_eagle_compat
python -m kicad_fusion.review.fusion_readback --root <playground> --design <returned.f3z> [--library <x.flbr>]   # dry run without --publish
python -m kicad_fusion.review.kicad_readback --root <playground>
```

## The ground truth must carry the Fusion side too -- and a check that rebuilds both from it alone (2026-11-25)

A ground-truth revision held only the KiCad project and its library catalog. The Fusion export
also needed the owner's native template (stack, rules, library identities), the library
binding registry and his managed library, which lived beside the record (`intake/`,
`fusion/returns/`): deleting one of them made the Fusion file with the owner's libraries
unreproducible. `ir.design_truth` now stores them under `native/` of each revision (they count
toward its identity), `review.fusion_sync` reads them from there, and
`review.truth_regenerate` copies ONLY the revision folder into an empty scratch root and
rebuilds: KiCad schematic and board byte-equal to the published ones, Fusion schematic and
board canonically equal to the published export (measured: both equal on the first revision
that carried `native/`).

How the two directions meet the record: an owner's Fusion return goes through
`fusion_readback` (wiring, drawing, copper, native template composed from all returns, pads that
follow the owner's library packages); a KiCad save through `kicad_readback`. Either publishes a
new revision; both exporters then generate from that revision. The binding registry pins only
library artwork (footprint and symbol drawings), not placement, nets or routing, so those edit
freely on either side; an artwork edit on one side that contradicts the owner's library on the
other is refused for an explicit decision.

Also measured: composing the template from all returns was needed because a return based on an
earlier export carries the exporter's generated identities (`CurrentDesign`, gate `G$1`), which
Fusion cannot swap to the owner's library ("Gate G$1 ... can't be mapped"); the earlier returns
still held the native ones (connectors in the owner's library, supply symbols in a Fusion
standard library).

Re-check:

```bash
python -m kicad_fusion.review.truth_regenerate --root <playground>   # 0 both rebuild, 5 difference, 6 no native/
```

## A Fusion bundle built on a template keeps the template's 3D design unless three links are cut (2026-11-25)

A KiCad project converted into a template's `.f3z` (`emit.kicad_to_fusion --f3z`) opened in
Fusion with the template's 3D design in a tab under the template's name, although the `f3d`
document had been dropped from `DesignDescription.json`. Three places carry the template:

- `DesignDescription.json`: names, the `f3d` object, its XREF and the 2D/3D sync metadata;
- the binary streams of the `.fprj`/`.fsch`/`.fbrd` containers: the design name as a
  length-prefixed UTF-16 string (u32 character count), alone or opening a document name
  ("<name> Schematic"). Offsets elsewhere in the streams point past it, so it is replaced only
  by a name of the **same length**; cloud cache paths (`.../F/_<folder> <name>.<id>.f3d`) are
  left alone;
- the board container's `Manifest.dat`: after the document ids a flag byte is `0` (no links, as
  in a schematic container) or `1` followed by link records -- here `LinkToPCB3DDocument` with
  the template 3D design's lineage URN. Fusion follows that link to the **cloud** design, i.e.
  the owner's original. `drop_3d_link` replaces the records by the `0` flag and refuses any
  other layout.

Also measured: the converter's pad-net check compared KiCad names (`/E+`) with the importer's
(`E+`); the board is written under native names, so the source is compared under the same map.
Not verified: Fusion building the new 3D board from the cut bundle (needs the application).

Re-check:

```bash
python -m kicad_fusion.emit.kicad_to_fusion <project.kicad_pro> <template.f3z> <new-dir> --name <name> --f3z   # 0 checks pass
PYTHONPATH=src python -m unittest tests.test_drop_3d_link tests.test_kicad_fusion_mapping
```

## Escape planning: global dimensions and board material (2026-11-27)

Default netclass dimensions alone do not enforce the global track, via, and
through-hole minima. Both escape entry points now use `autoroute.rule_dimensions`
to combine their existing defaults with explicitly stored global minima, including
the via annular width. Explicitly enlarging a drill must preserve that annulus.
The helper does not modify the project or infer missing native defaults; custom
rules and final acceptance still require native DRC.

Distance from Edge.Cuts is also insufficient: copper entirely inside a cutout
can be far from every edge. The slot planner polygonizes the outline, selects
board material by odd/even containment, and requires the whole escape copper to
be covered. It retains the separate edge-distance check. Open or malformed
present outlines are refused. Curves use the existing segmented approximation;
an absent outline still provides no board-material verification.

Re-check with synthetic global minima, cutouts, exterior points, crossing tracks,
separate board regions, circular outlines, and unchanged project bytes:

```bash
PYTHONPATH=src python -m unittest tests.test_escape_rule_boundaries
```

## Stored netclass priorities resolve each property (2026-11-27)

`campaign.class_profiles` honors the integer `priority` stored on each class.
Lower values take precedence; equal priorities use alphabetical class names.
Each routing property is selected independently, so a class that supplies only
track width does not hide another class's clearance or via dimensions. Default
is used only when the assigned classes leave a property unspecified. Global
minima and explicit power widening are applied after this selection.

The ordering follows KiCad's `NET_SETTINGS::makeEffectiveNetclass` in
[net_settings.cpp](https://docs.kicad.org/doxygen/net__settings_8cpp_source.html).
Conflicting values with incomplete or invalid integer priority metadata remain
an explicit refusal; legacy priority migration is not implemented here.
Synthetic tests check ordering, ties, per-property inheritance, global limits,
and unchanged project bytes. Native routing was not used to qualify this fix.

```bash
PYTHONPATH=src python -m unittest tests.test_netclass_priority
```

## Synthesis validates retained rules before replacing outputs (2026-11-27)

The output project's saved constraints are inputs to regeneration. Applying a
named profile must retain stricter global minima and Default dimensions, other
netclasses, and unrelated settings. Generated dimensions below retained limits
are refused; the project limits are not reduced to fit the generated board.
Schematic regeneration retains an existing valid project file byte-for-byte,
so it cannot erase board constraints before board generation reads them.

`write_board` prepares the merged project settings and renders the board before
writing either file. Profile and retained-dimension validation failures therefore
leave the previous board, project, board facts, and fabrication notes unchanged.
This is validation preflight, not a multi-file transaction against disk failures.
Native DRC remains necessary for geometric compliance beyond these dimension checks.

`SynthesisRuleError` is a design finding. The fabrication gate converts it into
an exit-5 failure manifest rather than letting it escape as an exception.

```bash
PYTHONPATH=src python -m unittest tests.test_synthesis_rule_safety
```

## Windows process tests: cancellation and native window fixtures (2026-11-27)

Under restricted Windows execution, `taskkill /T /F` returned access denied for
a child created by the test, while termination through its existing `Popen`
handle succeeded. Both chat providers now use `chat_process.terminate_chat_process`:
tree termination has a bounded timeout, and the owned child is terminated and
reaped even if that command fails or is unavailable. A failed tree operation is
reported as an activity warning: descendant termination remains not verified.

The native-window test had a separate dependency failure: importing Tk worked,
but constructing its window failed because Tcl could not load `init.tcl`.
The fixture now creates a real off-screen Win32 tool window directly. The same
watcher must still detect its title, kill the process, and meet the original
deadline; the test is neither skipped nor replaced with a mocked detection.

Re-check without elevated permissions:

```bash
PYTHONPATH=src python -m unittest tests.test_chat_process tests.test_claude_chat tests.test_codex_chat tests.test_pns_windows
```

## Headless DRC needs private writable application paths (2026-11-27)

Enabling the native acceptance tests exposed a KiCad 10.0.6 access violation
(`0xC0000005`) in `pcb drc` after its default Documents directory was denied.
The same generated board and command completed with private writable settings
and documents paths. `gate.run_drc` now allocates a temporary private profile
when its caller supplies none; explicit profiles are retained.

A fresh profile also needs stock symbol and footprint library tables. Without
them the same fixture returned six missing-library findings. Private profile
initialization now copies missing tables from the selected installation's
templates, preserving existing tables. With these tables the same generated
fixture reports zero violations and zero unconnected items. No board geometry,
rule, severity, or waiver was changed to achieve that result. This identifies
the triggering configuration; no native debugger stack trace was captured.

```bash
PYTHONPATH=src python -m unittest tests.test_drc_private_config
# With KFR_KICAD_ROOT pointing at the installation:
PYTHONPATH=src python -m unittest tests.test_autoroute.AutorouteOnBlinkTest
```

## Opt-in checks exposed review-page defects and stale assertions (2026-11-27)

Enabling the native and browser tests exposed six failures. Three native
assertions predated the gate contract: F10 geometry is an informational record,
and R1 requires a named rule profile even when all estimates are waived. The
native tests now check both the refusal without a profile and successful
qualification of a separate synthetic input with one. No gate definition or
project constraint was relaxed.

The browser checks used obsolete gate/check selectors and an old two-component
count for a five-component fixture. They now inspect the current gate cards and
check records, and compare component identities as well as counts. Viewer
readiness requires the renderer and the model loader to report ready, not just
an empty canvas or a status message disappearing.

Two production defects were also reproduced: selecting findings without optional
body polygons threw an exception, and a model-only review tried to call DOM
helpers that exist only when the 2D board is loaded. Missing polygon lists now
render as empty, while standalone 3D initializes its own loader, retry control,
and selection events. The combined 2D/3D controls remain on their existing path.
Browser exception reports retain their descriptions and stacks for diagnosis.

Re-check with the native and browser prerequisites documented in README:

```bash
PYTHONPATH=src python -m unittest tests.test_fab.GateOnBlinkTest tests.test_fab.GateWithoutThicknessTest
PYTHONPATH=src python -m unittest tests.test_review_browser tests.test_review_board_browser tests.test_review_gate_pages_browser tests.test_page_tools
```

## Review follow-up: pad edits, pour parsing, and truthful verdicts (2026-11-27)

The native pad synchronizer now validates a complete batch before changing its
input tree. A late unsupported drill change leaves every earlier pad unchanged;
changing a round drill's diameter retains its offset rather than replacing the
entire drill record. Non-finite positions and non-positive dimensions are refused.

Pour discovery and thermal-spoke corridors now read the parsed zone tree rather
than depending on newline/tab layout. Compact boards and numeric net IDs resolve
to the same named pours as pretty-printed boards. Keepouts and non-copper zones
do not supply thermal-corridor evidence.

A board revision's CLI result now reflects its native DRC, uncapped connectivity,
and imported-routing findings: findings are exit 5, missing verification exit 6,
and only verified clean board checks exit 0. Fusion application acceptance remains
a separately reported limitation outside that board-edit command's scope.

KiCad 10.0.6 position export includes a physical footprint marked `board_only`:
this flag excludes schematic membership, not assembly. BOM/CPL generation now
retains such parts unless the appropriate explicit exclusion or DNP applies.
The optional native regression compares the reference list against KiCad's export.

The Fusion consistency CLI no longer reports `consistent: true` when managed
attributes remain unchecked. A reference must contain the matching part, library
URN and package; merely supplying an unrelated reference archive leaves exit 6.

```bash
PYTHONPATH=src python -m unittest tests.test_latest_review_edges
# KFR_KICAD_ROOT additionally enables the native position-export comparison.
```

## Curved routing boundaries and DSN settings (2026-11-27)

A fixed 36-sided approximation of a circular cutout admitted a 0.6 mm via
with only 0.18 mm actual edge clearance against a 0.20 mm rule on a 10 mm
radius cutout. Circles now share the arc chord-error bound (0.001 mm), and
both maze and escape planners add that approximation error to their edge
guard. Refining the chords alone is insufficient: an inscribed chord can
still overestimate clearance outside a cutout by its remaining radial error.
Straight-only outlines retain their original margin.

DSN router settings must be inserted inside `structure`, after declared
layers and before its boundary. Searching for a preceding newline put the
settings outside the root on compact input. Layer validation now reads the
structure's child declarations, supports quoted names and property ordering,
and refuses requested layers even when no layer declarations exist. Refusal
does not write the input file.

```bash
PYTHONPATH=src python -m unittest tests.test_router_curve_review
```
