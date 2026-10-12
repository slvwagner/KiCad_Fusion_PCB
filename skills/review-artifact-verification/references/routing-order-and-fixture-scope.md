# Routing order and fixture scope

Companion to the "Sequencing" section of SKILL.md. Use when a reviewer sets a **routing order**
("route X first, only then the rest") or asks why routing has not started.

The two ways this goes wrong are opposite and both expensive: starting routing on a placement that is
not frozen, and starting on an order that cannot be satisfied inside the artifact in hand.

---

## 1. Routing is corridor assignment — freeze the placement first

A net laid first keeps the corridor. Re-place the components afterwards and the routing is void: the
copper is no longer the copper for that layout.

The reviewer's own phrasing, as a check rather than an instruction:

> *"this is the next task you can only begin if the component positioning has finished, correct?"*

Yes — and the turn before had briefed an agent to begin routing while the position was still open. That
run was killed. Three runs in one session were killed for this class of reason:

| Killed | Because |
|---|---|
| a routing run on the other board | its parts were about to be rearranged |
| a re-brief of the placement agent | launched against a superseded region measurement |
| an agent briefed to start the priority routing | the placement was not yet chosen |

**Kill the run rather than let it produce work on a layout that will change.** The cost of killing is a
part-finished run; the cost of not killing is a routing result that must be discarded and a report that
looked like progress.

### "Frozen" means chosen, not geometrically clean

Every candidate placement was inside the reviewer's region, and every candidate regressed routing:

| Arrangement | Closure | Bank routing test |
|---|---|---|
| grouped baseline (untouched) | 28 / 50 | 24 / 50 |
| agent's west shift | 26 / 50 | — |
| mine (interferences cleared, region filled) | 21 / 50 | — |

No candidate had earned the freeze. **Name the criterion before starting** — here net closure — or the
freeze defaults to whatever the last run left on disk. A layout can be strictly better on every
geometric axis (parts outside the region 22 → 0, keep-out violations 3 → 0, interferences 28 → 1, the
empty side used 23 → 35) and still be the wrong layout to route.

---

## 2. Is the instruction satisfiable inside this artifact?

Before briefing or starting, check that the nets named first **exist and have more than one terminal
inside the fixture**. Read it off the board file, do not infer it:

```python
board = E.parse(fixture).getroot().find("drawing/board")
pads = {s.get("name"): len(s.findall("contactref")) for s in board.findall("signals/signal")}
single_pad = sorted(n for n, c in pads.items() if c == 1)
```

Measured on the bank-4 fixture: **18 of its 68 nets have exactly one pad, and they are precisely the
`ENC*` nets** — each encoder pair terminates at the connector (J5/J6/J7) and leaves for the MCU, which
sits outside the fixture's region. **A single-pad net cannot be routed.** The same fixture contains **no
SPI net at all** — its 68 nets are 18 encoder pairs, 11 ADC/sense/reference, 34 driver signals, 5
power/other.

So an order reading *"first route the SPI bus and all signals the drivers and encoders need"* was
unsatisfiable in the artifact being measured — **both** of its first two priorities. That is a **scope**
answer, not a routing failure, and it belongs in front of the person who set the priority. Report it as
a question with the net names and the pad counts, and do not invent a net to satisfy the instruction: if
the SPI exists in the schematic but not in the board file, that is itself a finding.

---

## 3. Closure is not completion

Two measures over the **same 50 nets**, giving different numbers:

| Measure | What it asks | Baseline |
|---|---|---|
| closure probe (maze per net) | can the maze *reach* between the pads | **28 / 50** |
| bank routing test (lay copper) | did the net *complete* | **24 / 50** |

Four reachable nets never complete — the closure probe counts a path, the bank test lays the copper and
finds the path unusable at width/clearance. Quote which measure you used, never mix them in one table.

A **bank routing test** also writes a **routed board per arrangement**. That board is that arrangement's
*own* copper, so it retires any "the context copper is unrouted" caveat on a review page — leaving that
caveat standing once the run exists tells the reviewer the page is stale.

---

## 4. Turn "route X first" into a rank function

A sentence in a brief is not an order; a sort key is. The one that worked:

```python
def net_rank(n):
    if n.startswith("ENC"):                                    # 0 the encoders' own signals
        return (0, n)
    if n.endswith(("_SENSE", "_ILIM")) or n in ("VIO_REF4", "VIO_SELECTED4", "VIN24_PROTECTED"):
        return (1, n)                                          # 1 the ADC reads + references
    if n.startswith(("FAST_IO", "FIELD_IO", "IO")):            # 2 everything the drivers need
        return (2, n)
    if n in ("+3V3_DIG", "+5V_SYS", "GND"):                    # 3 power
        return (3, n)
    return (4, n)                                              # 4 the rest

nets.sort(key=net_rank)
```

Two rules:

- **Module level, not nested in `main()`.** The test and the router must import the *same* function —
  two copies of a priority key drift, and the comparison silently stops meaning anything.
- **The classification must be checkable against the board.** It came out **18 / 11 / 34 / 3 / 2**,
  which matches the net inventory above. A rank function that quietly returned `4` for everything would
  route in an order nobody chose and still look like it ran.

---

## 5. Editing a script a loop re-reads splits the results

A three-invocation loop ran the baseline arrangement, then the next one. The script was edited for the
new ordering **between** those two invocations. The baseline would have been measured under the old
order and the rest under the new — one table, two instruments.

Kill and re-run the whole set, and treat the instrument as part of what must be frozen. This is the same
hazard as an artifact rendered from a live agent's files, one level up.

---

## 6. Verifying an order change: drive it, do not import it

Importing the rank function proves it exists. It does not prove `main()` still calls it, that the order
reaches the router, or that the report adds up. Stub the slow inner call so `main()` completes in
seconds:

```python
import bank_routing_test as B
calls = []
def fake_connect_groups(r, net, a, z, **kw):
    calls.append(net)                 # record the net, lay no copper
B.connect_groups = fake_connect_groups
sys.argv = ["bank_routing_test.py", "<fixture>.brd", "verify"]
B.main()

distinct = list(dict.fromkeys(calls))            # DISTINCT, not calls
ranks = [B.net_rank(n)[0] for n in distinct]
assert ranks == sorted(ranks)                    # non-decreasing priority
if not distinct[0].startswith(("ENC", "IO")): ...  # best available first
```

Four checks, each of which can actually fail:

1. **Distinct nets, not call count.** `connect_groups` is called once per net *per turn*, so the call
   count is roughly 15× the net count (750 calls for 50 nets). Counting calls "failed" a correct script.
2. **Monotonic rank** across the distinct sequence — a net laid first must never be lower priority than
   a later one.
3. **Net sets agree**: routed, reported, and per-net records must be the same set by content.
4. **Control names** — made-up names that must land in a known group (`ENC9_A_POS` → 0,
   `IO99_SENSE` → 1, `FAST_IO99_MCU` → 2, `SOMETHING_ELSE` → 4). Without them a rank function returning
   a constant passes checks 1–3.

Clean up the files the stub run writes (`bank4-verify-*`) so a later real run cannot be confused by
them.

### When your verification fails, ask whether your expectation was wrong first

The first attempt at the above failed on two assertions — and the code was correct both times. It had
assumed one router call per net (they are per turn), and that the encoder pairs would appear first (they
are single-pad and correctly skipped). **Re-read the data's own structure before accusing the
instrument** — the same discipline as suspecting your own instrument in the main skill. What the
"failure" actually produced was the fixture-scope finding in §2, which was worth more than the check.
