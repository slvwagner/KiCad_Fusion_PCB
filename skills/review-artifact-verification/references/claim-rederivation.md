# Re-deriving a claim: worked collapses

Every case below is an agent- or self-produced claim that reached a human, or nearly did.

## A net gain hiding a swap

The published claim, on a generated review page and repeated in the run's README:

> *"Route test (same maze) is net-positive: 32 vs 28 nets close, 0 regressions; 2 of the 8 baseline
> opens close."*

Re-derived from the two artefacts the run itself wrote — `bank4-baseline-route-test.json` and
`bank4-route-test.json` — comparing the per-net result:

```python
b = json.loads(...)['nets']   # {'<NET>': {'closed': bool, 'groups_before': int, 'groups_after': int, ...}}
s = json.loads(...)['nets']
cb = sum(1 for v in b.values() if v.get('closed'))
cs = sum(1 for v in s.values() if v.get('closed'))
newly_closed = [k for k in b if not b[k].get('closed') and s.get(k, {}).get('closed')]
regressed    = [k for k in b if b[k].get('closed') and not s.get(k, {}).get('closed')]
```

Result: baseline **28/50**, spread **32/50** — the **+4 is real** — but **8 newly closed against 4
regressions**: `VIO_REF4`, `IO14_RX`, `IO16_EN`, `IO16_RX` went **closed → open**. The total was
honest; the "0 regressions" clause was false, and it was the clause a reader would rely on.

**Rule: compare the set, not the total.** A delta is exactly where a swap disappears. Publish a
`regressions` field alongside any delta so the two cannot be separated again.

Second-order lesson: the same run also carried an *earlier* claim that a pad was pinned by its own
0.5 mm pitch and could not be helped by placement. The spread closed it. A claim that a thing is
impossible ages badly — record it as a measurement with its conditions, not as a conclusion.

## My own three instrument errors

Each looked like a finding about the artifact. All three were the instrument.

| Symptom | Actual cause | Fix |
|---|---|---|
| Both boards exited **2** (tooling failure) | I had unset the variable that selects the toolchain, so the gate correctly reported missing KiCad | Set the variable; exit 2 there was the check reporting on itself |
| "0 of 50 nets closed" | Read `verdict`; the data's schema said **`closed`** | Re-read the JSON's own schema before reporting against it |
| All **30** exports "unbound" from the manifest | Manifest binds by path **relative to the board directory** (`fab/gerbers/x.gtl`); I looked up bare filenames | Use the key shape the producer used |

The third is the dangerous one: the page rendered perfectly and displayed a verdict column that could
only ever read "unbound". **A check that cannot fail is not a check** — make it fail once on purpose
(a file known to be absent, a hash deliberately wrong) before trusting its green.

## Reporting shape

When relaying a claim, separate three things:

1. **What I re-derived** — with the command and the number. *"Counted from the DRC JSON: 412
   violations, breakdown X…Z, zero of type `shorting_items`."*
2. **What I verified by inspection** — *"the link targets all exist with matching sizes; I loaded one
   through the browser."*
3. **What I did not verify** — *"I tested the mechanism on the 2 KB file rather than pulling 42 MB, so
   the path is proven and a full-size transfer is not."*

Collapsing 1–3 into "it works" is how a reviewed deliverable becomes an unreviewed one.
