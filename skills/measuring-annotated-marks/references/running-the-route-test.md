# Running the route test — on your own arrangement, every time

A placement is a hypothesis. Net closure is the measurement. The reviewer's standing rule for a board
whose layout is under iteration is to route-test **every** arrangement, including one you placed
yourself, before calling it progress — and it earned its place the hard way: a re-placement that was
better on every geometric axis measured closed **21/50** nets where the arrangement it "fixed" closed
**26** and the untouched baseline closed **28**.

## Numbers worth remembering

| Arrangement | Nets closed | Note |
|---|---|---|
| Grouped baseline | **28 / 50** | the reference to beat |
| Incumbent agent's spread | **26 / 50** | +8 newly closed, −10 regressed |
| A cleaner re-placement | **21 / 50** | +5 newly, **−12 regressed, net −7** |

The clean one was better on: parts outside the region (22 → 0), keep-out violations (3 → 0),
interferences (28 → 1), side balance (23 → 35 of 68 west). **All of that was worth less than the
seven nets it cost.**

Mechanism, visible per net: an interference is cleared by moving a passive off its driver, and the
short local connection that made the net closable goes with it. Parts whose nets returned **zero maze
nodes** were closed before being tidied.

## Drive the incumbent's own tooling — do not write a second maze

A parallel agent working the same board usually already ships a fixture builder and a maze, and
re-implementing either means your numbers are not comparable to theirs. Two entry points, both taking
the group's placement as a **template**:

```bash
export PYTHONPATH="<worktree>/hardware/tools"          # the scripts import siblings from here
cd <group>/<respread-dir>
python build_fixture.py --template my-template.json --output bank4-mine-unrouted.brd
python route_test.py   --fixture bank4-mine-unrouted.brd --output bank4-mine-route-test.json
```

- **`ModuleNotFoundError` on a sibling module means PYTHONPATH, not a missing tool.** The shared
  modules live in `hardware/tools/`; the scripts were written to be run with it on the path. Search the
  worktree for the module filename before concluding anything is absent.
- **The region the maze clips to is declared inside the script**, so your run is comparable to the
  incumbent's *inside that window only*. Read it and state it — a full-board trial (40/49 local nets)
  and a clipped-region run (31/50) are not the same denominator, and side by side they imply a
  comparison that does not exist.

## The template trap: canonical refs, not the group's refs

The template is keyed by the **canonical (reference/designer) designators** — `R99`, `U51`, `J14` — and
the fixture builder translates them per group through its own map. Key it with the group's actual refs
(`R208`, `U83`, `J16`) and the builder dies on the anchor itself:

```
KeyError: 'J16'      move_element(pes[maps[3][r]], ...)
```

Build the template by inverting the group's map:

```python
bankmap = reference["recipe"]["maps"][3]      # canonical -> this group's refs
inv = {v: k for k, v in bankmap.items()}      # this group's refs -> canonical
out = {inv[r]: [p["x"] - ax, p["y"] - ay, rot] for ...}
```

- **Offsets are relative to the group's anchor part** (the one ruled fixed), so the anchor's own entry
  is `[0, 0, rot]`.
- **Take rotations unchanged from the incumbent's template.** A placement pass that moved x/y has no
  basis for re-deriving rotation, and inventing one silently changes the board.
- Parts not in the map are the fixed connectors — the builder keeps them itself; skip them.

## Compute the delta as a set

A net count is not a net delta. Compare the per-net `closed` field against the baseline and report:

- `newly closed` — closed now, open in the baseline;
- `regressions` — open now, closed in the baseline;
- `net` — the difference, which is the only honest headline.

State the regressions **by name**. A net gain of four built from eight wins against four losses reads
as "net-positive, none regress" unless the losses are named, and that sentence was published once
already.

## A closure count is not a bank routing test

"Can the maze reach this net?" and "does this net get routed?" are different questions, and a reviewer
asking for **a bank routing test** means the second: lay copper for **every** multi-terminal local net
the bank owns, then count what could not be completed. The closure count is the cheap screen; the bank
test is the measurement. Getting this wrong reads as reporting a routing result when you have only
reported reachability — the correction came back as five words: *"I am taking about a bank routing test."*

Measured on the same board, same maze, same clipped region:

| Measure | Grouped baseline |
|---|---|
| Per-net closure (`route_test.py`) | **28 / 50** reachable |
| Bank routing test (`export_routed.py`) | **24 / 50** completed |

Four nets the closure called reachable never complete once copper is actually laid. So the baseline is
not a solved bank either — **48 % routed** — and "match the baseline" was never the bar. Name the
unfinished nets: that list is the actual work.

The bank test routes with `grid_multilayer_routes.connect_groups` on layers 1/16/14/15 inside the
declared region, then writes the **routed board** as well as the report. `export_routed.py` hardcodes
its own fixture, so parametrise by fixture + label and run the identical test on every arrangement:

```bash
python bank_routing_test.py bank4-<label>-unrouted.brd <label>
#  -> bank4-<label>-routed.brd   +   bank4-<label>-bank-test.json
```

The routed board is the other half of the value: it is that arrangement's **own copper**, which is what
lets a review page stop saying *"this is a placement proposal and is not routed."*

### Verify the report against the board it wrote

A routing report is a self-report like any other. Two cheap checks, each of which fails loudly on a
vacuous run:

- **Prove it cannot be vacuous.** Assert the multi-terminal net set is real and non-empty on *each*
  fixture (measured: **50** on all three), that no net lacks an anchor on a routable layer (measured:
  **0**), and that the fixtures differ by hash — three identical inputs would produce three "results"
  that are one result.
- **Make the numbers match the file on disk.** Parse the routed board and confirm its wire/via counts
  equal the report's, and that it holds **more** of both than its own input — the only proof copper was
  laid rather than claimed. Measured: wires 378 → 694, vias 0 → 39, bytes 396 379 → 428 947, 72 elements
  kept, report agreed. Without this, a run that routed nothing reports a clean zero and looks like a
  board finding.

Minutes per arrangement is normal for the real maze. Report the arrangement that finished rather than
holding all of them back to batch, and say which are still running.

## What the result means for placement

Optimise for closure; treat containment, keep-out clearance and interference count as **constraints
that must hold**, not as the score. When a geometric fix costs closed nets, the geometry is what should
give — and the case for accepting the uglier arrangement is exactly the route test.

## When the router refuses: free space — never lower a rule

The reviewer's instruction, verbatim: *"we still have space on the board so if something can not be
finally routed you need to help the routing process as it may refuses to go on. So I want you only to
stop if all is done."* Two obligations in one sentence — the router gets **help** rather than an
"unroutable" report, and the work is **finished** rather than partially reported.

**Before blaming congestion, read the envelope.** The most common cause of a stalled router is an
artificial boundary, not density. The bank trial fenced the router into the bank's own 20x27 mm pocket
and declared the rest of a 95x95 board off-limits:

```python
r.keepouts.append(("bank4 envelope", "copper", layers,
                   box(0, 0, 95, 95).difference(box(*REGION))))   # everything else OFF-LIMITS
connect_groups(..., bounds=REGION)
```

Fifty nets in that pocket with the empty board fenced off is a task the router cannot win, and the wall
is yours, not the design's. Read every `bounds=` and `keepouts.append` before concluding anything about
the layout. Make it a **switch** (`BANK_ENVELOPE=region|whole`) so the fenced number stays reproducible
right next to the freed one — otherwise the fix is indistinguishable from a change of conditions.

**Freeing the fence is not free.** The search space grows with the area ratio — roughly 16x for a
20x27 mm pocket inside 95x95 — so whole-board runs take minutes per arrangement where the clipped runs
took 161–216 s. Launch them in the background; a long silence is not a hang, and no number is quoted
before the run writes its report.

### The repair order — cheapest first

1. Route with the priority order.
2. **Name every open net.** A count hides the one that matters.
3. **Diagnose each open: fenced in, or genuinely blocked by a part?** Different fixes; the first is much
   more common and costs nothing but the envelope.
4. **Free space in this order:** widen the envelope to the whole board → release an over-broad keepout →
   move the *blocking* part, never the whole group. A rearrangement is the most expensive repair and the
   route test above shows what tidying costs.
5. Re-route and re-measure. Iterate until every net closes, or until an iteration stops changing the
   count — then say so rather than looping quietly.
6. **Never** relax a clearance, a DRC severity or a netclass to make the number go up. "All routed"
   earned by lowering a rule is not routed, and the reviewer has said as much: *"no errors" must be
   earned by fixing the design.*
