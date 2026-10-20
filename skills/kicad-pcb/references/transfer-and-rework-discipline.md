# Transfer and rework discipline

What survives when a board changes hands — another tool, another coordinate frame, another
round of placement — and the checks that make the change safe to trust. Board-independent.

Written after a placement rework on an imported six-layer board: it loaded, routed and looked
complete, while a full-board ground pour had never arrived and every inner layer carried a
numeric name instead of the one the source used.

## A transfer preserves structure, not meaning

Geometry and connectivity transfer. The semantics that are not wires do not: pours and planes,
layer roles, design rules and net classes, custom labels, keepouts and assembly constraints can
all be dropped while the board still loads and still matches a netlist.

- Enumerate what is **not** geometry after every transfer, and check each item explicitly.
- A pour is the common casualty. A plane stored as a pour object is not track copper, and an
  importer that understands wires will leave the layer empty without an error. Rebuild the zone
  from the source's own pour outline, then compare the filled area — not the vertex count.
- An importer's report is not evidence of what it kept. Count the source's objects and the
  output's objects for at least one destructive class, and fail on any mismatch. A reported zero
  can be a *wrong* number, not a missing warning: a real archive imported with every through via
  dropped while the report said none were lost.

## Identity outranks label

A tool's layer names are labels a person chose. The layer's identity is its identifier or
number. Transfers map identities and drop labels; a mapping derived from names is a guess.
Derive the map from the source's own definition, corroborate each name against the copper it
names, and believe the copper where they disagree. Restoring a functional name is worth doing,
but it repairs nothing — see [layer names](layer-names-and-identity.md).

## "Free" is a measurement

Available space is the complement of every occupancy class that matters: bodies, conductors on
that side, drilled holes, keepouts, probing or access requirements. A gap that looks empty is
not space until all of them are subtracted.

- Measure per candidate region; do not infer from the overview.
- Prefer the placement that requires no clearing at all. When clearing is unavoidable, remove
  only what lies under the new copper and record it.

## An anchor is not an extent

Packing from an object's registration point instead of its true extent places every object by
half a body in the wrong direction, and the error survives review because the *arithmetic* is
correct. Use the real extent transformed by the object's own origin offset, then verify against
the finished geometry rather than the numbers that produced it.

## Scope a constraint to its domain

Interference exists only where domains coincide: the same layer, the same side, the same
physical space, the same time. A check that ignores domains manufactures conflicts, and one
that checks only totals misses them. Two parts on opposite sides of a board may overlap in
projection; two parts on the same side may not.

## Compare invariants as multisets

Name the countable invariants before touching anything — reference set, per-net copper length,
per-net via count, the set of zones, the engine's unconnected count — and compare them after
every change. Equal totals with different membership is the failure a total cannot see.

The unconnected count is a health signal, not a target: a restored plane lowers it, cutting a
route raises it, and both are honest statements about the board.

## Every mutation gets a ledger

Record each removal with enough detail to redo or reverse it: kind, net, location, length. A
neutral transformation is still a record-breaking change — a rigid translation invalidates
every coordinate already written down, so rebase every ledger and report into the new frame or
the records will quietly mislead.

## The artifact is authoritative, including while it is open

Reload before each step and act on the file, not on a memory of it. Between two steps the
artifact may have changed, and those changes are the current truth.

The editor is part of this: writing to disk does not update an open session, and its next save
wins. Ask what the file contains, never whether a program is still running.

## An environment failure is not a domain failure

Hangs, modal dialogs and crashes belong to the tool, not the subject. A blocking assertion
looks exactly like a slow computation, and a crash on load looks like a corrupt board.

- Isolate the process before concluding anything about the design.
- When a library call has a context-dependent form, use the form that carries the context; when
  a modal can be raised by ordinary calls, wrap the call so it cannot recur.
- Treat a stale lock, an open handle or an unreloaded editor as environment state, and clear it
  deliberately rather than by reopening until it works.

## Substance before label

Fix what is missing before naming or documenting it. A functional name on an empty layer reads
as a repaired stackup and conceals the gap; a renamed file reads as a fixed one.

## A lesson that matters becomes a check

Prose does not fail a build. Every rule above should end as a predicate that runs, with a
positive control proving it can pass. A rule that is only remembered is a rule that will be
forgotten in the same shape it was first missed.
