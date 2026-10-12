---
name: pcb-route-repair
description: "Use when a PCB router stalls: free space, never relax rules."
---

# Route-repair loop for PCB autorouting

Use when a router refuses to complete nets and the temptation is to report "unroutable", loosen a
clearance, or drop a net. The board is usually not full — the router is usually walled in.

## Before blaming congestion, read the envelope

The single most common cause of a stalled router is an **artificial boundary**, not density. In this
repo's bank trial the router was fenced into the bank's own 20x27 mm pocket:

```python
r.keepouts.append(("bank4 envelope", "copper", layers,
                   box(0, 0, 95, 95).difference(box(*REGION))))   # everything else OFF-LIMITS
connect_groups(..., bounds=REGION)
```

50 nets in 20x27 mm with a 95x95 board fenced off. Check `bounds=` and every `keepouts.append` before
concluding anything about congestion. Make the envelope a switch (`BANK_ENVELOPE=region|whole`) so the
fenced number stays reproducible as a comparison.

## A closure count is not a routing result

Two different measurements, routinely conflated:

| Measure | Question | Example |
|---|---|---|
| **Closure** (`route_test.py`) | can the maze *reach* the other pad? | 28/50 |
| **Bank routing test** | is copper actually *laid* for the net? | **24/50** |

Four nets the closure test called reachable never completed. Always report the bank test as the metric:
`export_routed.py`'s method — route every multi-terminal local net, count completed vs open.

## The loop

1. **Route** with the priority order (below).
2. **List the opens by name** — never a bare count.
3. **Diagnose each open**: is it fenced in, or is it genuinely blocked by a part?
4. **Free space, in this order** — cheapest first:
   - widen the envelope to the whole board (spare space beats any rearrangement);
   - release an over-broad keepout;
   - move the *blocking* part, not the whole group.
5. **Re-route and re-measure.** Iterate until every net closes or an iteration stops changing the count.
6. **Never** relax a clearance, a DRC severity, or a netclass to make a number go up.

## Priority order (reviewer's rule: signals before fill)

Route in this order; a net laid first keeps the corridor.

0. encoder differential pairs (`ENCn_A/B/Z_POS/NEG`)
1. ADC reads and references (`_SENSE`, `_ILIM`, `VIO_REF*`, `VIO_SELECTED*`, `VIN24_PROTECTED`)
2. everything the drivers need (`FAST_IO*`, `FIELD_IO*`, `IO*_EN/DIR/DIODE/NPN_BIAS/RX*`)
3. power (`+3V3_DIG`, `+5V_SYS`, `GND`)
4. everything else

Put the rank function at **module level** and import it from both the router and the test, or the two
orders drift and the comparison stops meaning anything.

## Fixture scope: the trap that wastes a run

A single-pad net cannot be routed in a fixture that does not contain its other end. Bank-4's fixture
holds 68 nets, **18 of which are single-pad** — precisely the `ENC*` pairs, which terminate at J5/J6/J7
and leave for the MCU outside the region. Same for any net whose counter-end is off-fixture.

Before promising to route a net group "first", count its pads **in the fixture**:

```python
pads = {s.get("name"): len(s.findall("contactref")) for s in board.findall("signals/signal")}
single = [n for n, c in pads.items() if c == 1]
```

If a group is single-pad, say so and name the fixture that does contain it. Do not invent the net.

## Verification that is fast and real

Full routing takes minutes per arrangement. To verify the *order* and the *reporting*, stub the router:

```python
order = []
def fake_connect_groups(r, net, a, z, **kw): order.append(net)
B.connect_groups = fake_connect_groups
B.main()
```

Then assert the **distinct** nets arrived in non-decreasing priority. Two traps this catches: the
router is called once per net **per turn** (750 calls for 50 nets is correct), and a group you expected
to see may be excluded because it is single-pad — assert that from the board, not from assumption.

## Route-test every arrangement

A placement is not progress until it is routed. Measured here: the **geometrically cleanest**
arrangement routed **worst** (21/50 vs the baseline's 28/50 closure, 24/50 bank test). Two independent
"balance the halves" west shifts both regressed. Tidying passives away from their drivers destroys the
short local connection that made the net closable.

## Reporting

- Name every open net. A count hides the one that matters.
- Separate *inherited* findings from *introduced* ones; say which, and verify it.
- A version-lock assertion (`pcbnew.Version() == '9.0.7'` vs an installed 10.0.6) is a fixable
  environment problem — find the matching install before reporting `not_verified`.
