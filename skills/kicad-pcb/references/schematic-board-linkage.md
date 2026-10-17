# Schematic to board linkage

What makes a footprint and a symbol the *same* object, how that link is written, and how it
fails while both files stay internally consistent. Board-independent.

Written after an imported board silently doubled itself.

## The link is a path, not a reference designator

Every footprint carries a `path`; every symbol has a uuid. The link is the pair joining them:

```
path  ==  /<sheet-uuid>/…/<sheet-uuid>/<symbol-uuid>
          └── the sheet chain, root sheet excluded ──┘ └─ the symbol ─┘
```

Matching is by this string. The reference designator is a *label*: it can be edited on either
side, it can be renumbered, and two different objects can carry the same one during a botched
update. Never use it as the key, and never assume the update did.

## The root sheet is not in the path

The chain starts at the **first sub-sheet**. The root sheet's own uuid is the one uuid a
footprint path must not begin with.

This is easy to get wrong, and the schematic invites the mistake. Its own instance records
carry that uuid:

- each sheet block stores its instance path as its **parent's** path, so a top-level sheet
  records `/<root-uuid>`;
- each symbol's instance record stores `/<root-uuid>/<sheet-uuid>`.

An importer that reads those records and appends the symbol uuid emits
`/<root-uuid>/<sheet-uuid>/<symbol-uuid>` — one segment too long. Everything it produces is
consistent with everything else it produces, and KiCad matches none of it.

## What a mismatched link does

*Update PCB from Schematic* matches on the path. When no path matches, it concludes that none
of the symbols are on the board, adds a footprint for every one of them, and clears the `path`
on the footprints it could not place.

Measured on one imported board, before and after a single update:

| | before | after |
|---|---|---|
| footprints | 592 | **1180** |
| references present twice | 0 | **588** |
| added copies placed **outside the board outline** | — | **531** of 588 |
| paths on the original footprints | 588 | **0** |

**Nothing reports an error.** The copies land off-board, where a routing pass, a DRC run and a
fabrication export all still succeed. The doubling is invisible to every check that does not
count objects, which is why it survives until someone counts them.

## The check that does not test this

`kicad-cli pcb drc --schematic-parity` answers *do the nets agree*, not *are these the same
objects*. On the board above, where every footprint path failed to match, it reported **zero**
parity findings — and on the doubled board it correctly reported 199 duplicate footprints.

Parity is worth running. It is not this check, and passing it says nothing about linkage.

Agreement between two of your own tools is not evidence either: two programs producing the same
path shape prove the transform is deterministic, not that KiCad will match it.

## The check that does test it

Ask KiCad, not a model of KiCad. Have it write the paths itself — open the project, run *Update
PCB from Schematic*, then compare what it wrote against what the importer had produced. That is
how the rule above was settled: the linking tool's path, with its first segment removed, equalled
KiCad's own path for 588 of 588 footprints, and differed for 588 of 588 without.

A cheaper standing detector, runnable anywhere, catches the same defect by shape alone:

```python
"""Flag footprint paths that begin with the root sheet's uuid. Exit 5 when any do."""
import re
import sys

import pcbnew

board = pcbnew.LoadBoard(sys.argv[1])
root = re.search(r'\(uuid "([0-9a-fA-F-]+)"\)',
                 open(sys.argv[2], encoding='utf-8').read()).group(1)

bad = [str(f.GetReference()) for f in board.GetFootprints()
       if f.GetPath().AsString().strip('/').split('/')[0] == root]
for ref in bad:
    print(f'{ref}: path begins with the root sheet uuid')
raise SystemExit(5 if bad else 0)
```

Run it on the source board **and** on the board a linker or importer just produced. The second
is the one that matters, because the defect is introduced by the tool, not by the design.

Acceptance for a fix is the update itself: run *Update PCB from Schematic* again and require it
to report no changes. A board whose copy of every symbol it adds every time is not linked,
however clean its netlist looks.

## A clean update log is not a clean update

The update's own summary counts footprint problems — added, deleted, not found, fields
re-synced. **It does not count net changes, and it does not fail on them.** Measured: an update
that reported

```
Total warnings: 0, errors: 0.
```

had just moved two pads off their schematic nets onto `unconnected-(…)`, producing two
`net_conflict` findings and three `shorting_items` that were not there before. Read the log as
"no footprint was added or lost" and nothing more.

So the acceptance run takes **both** readings:

- the update log free of warnings and errors — the board did not double itself; **and**
- `kicad-cli pcb drc --schematic-parity` reporting no `net_conflict` — the update did not quietly
  re-net anything.

Neither substitutes for the other, and they fail independently: the doubling shows up only in
the log, the re-netting only in parity.

Two further facts from that run, both worth keeping:

- **It repeats.** Running the update again from the same clean board moved the same two pads
  again, with the same counts. A repeatable defect is not a fluke of one session's state, and it
  cannot be dismissed by re-running.
- **The mechanism was not established.** The pads' pin numbers, pad counts, library links and
  footprints all checked out, and the board agreed with the schematic before the update. The
  lesson is not the cause; it is that a green update log is not evidence that nothing changed,
  and that the only way to know is to compare the nets afterwards.

## The fix

Strip the leading root-sheet uuid from every footprint path. Nothing else about the board
changes — geometry, nets, and pad assignments are untouched by this and by the defect alike.

## What this does not prove

- Every symbol in the measured design sat on a sub-sheet; the root sheet carried none. A symbol
  placed **directly on the root sheet** is therefore not covered, and whether its path is a bare
  `/<symbol-uuid>` or something else is unverified here. Confirm it before relying on it for a
  flat single-sheet design.
- Only one KiCad version was measured. The path *shape* is stable across recent versions, but
  check the pinned version before treating the detector as a contract.
- The detector catches a leading root uuid. It does not catch a stale, renumbered or otherwise
  wrong-but-present path — for that, only the update-and-compare acceptance run is decisive.
