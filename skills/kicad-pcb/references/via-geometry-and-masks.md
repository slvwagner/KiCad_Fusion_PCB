# Via size, clearance and solder-mask lessons

Use this when increasing drills, reviewing a wide power route, or comparing Fusion-created vias
with generated ones. Drill, copper diameter, span and mask opening are separate properties; similar
screenshots do not prove equivalence. Board-independent.

## Check the geometry and the active rule independently

A minimum drill is a **working agreement about one board**, not a default — one board's agreement
put it at 0.20 mm. Read the current working agreements before applying one board's minimum to
another. Check every actual via in the packaged
native board, as well as the enabled native and legacy minimum-drill rules. **Raising a rule does
not resize existing holes.** Confirm the checker with a deliberately undersized via on a disposable
copy; never insert that negative control into an upload.

Increasing a drill may require larger copper to preserve annular rings. Check the resulting annuli
on every traversed copper layer, plus drill-to-drill, same-net SMD/via, mask and opposite-face pad
clearances. Automatic diameter settings need evaluation under the actual rules, not comparison of
XML strings. Keep via centres, spans, sizes, nets and mask modes in the before/after audit.

An explicitly requested bulk drill change can be handed back for manual repair with the resulting
clearance errors listed. That is a scoped review, not a DRC pass. For automatic repair, use the
local shove method: move the via and neighboring short trace chains together, preserve the fixed
anchors, and check every affected layer and connected terminal group. Allow a positive numerical
margin where geometry permits; **do not waive tiny violations or change clearance rules to
eliminate them from the report.**

## An explicit diameter does not fix the inner land

An explicit outer diameter on a via does **not** determine the land on the inner layers. Where a
profile defines an annulus, the inner land is *calculated* from the drill and that annulus — so a
converter that maximizes every inner land against the explicit outer diameter will disagree with
the source it is converting, and the disagreement arrives as clearance errors that are the
converter's defect rather than the design's.

Measured on a real board: a profile whose default is an explicit outer diameter, converted by
maximizing each inner land, produced three apparent clearance errors which were conversion
defects. The source via's inner land was the calculated one, not the outer diameter carried inward.

So compute the ring from the profile rather than copying a per-via maximum, and **let an
unsupported diameter profile fail** until its semantics are established — a silent wrong land is
worse than a refusal. **Never resize the actual source copper to fix a converter defect**: the fix
belongs in the converter, and moving the copper turns a tooling bug into a design change.

Per-layer values read live from the source are the stronger measurement. Inferring them from the
source file, or from a default profile, is a weaker one, and the report has to say which was used.

## Power transitions need a current-path design

A 0.5 or 1 mm trace does not imply an equal-diameter drill, and the signal-via minimum does not
qualify a motor or supply path. Record branch/continuous/pulse current, copper weight, board
thickness, finished-hole/plating assumptions, permitted temperature rise and voltage drop before
choosing the transition. Use fabricator data and a documented electrical/thermal model rather than
a universal amperes-per-via rule. **Keep a missing assumption explicitly unresolved.**

Multiple vias are acceptable. Distribute them across the actual current path with adequate
entry/exit copper; a group behind a narrow neck or thermal spokes does not automatically share
equally or supply the sum of isolated-via ratings. Check the full path, returns and clearances
after adding an array. Minimum-hole compliance, native DRC and a larger visible via alone are not
ampacity evidence. Board-wide power-via sizing remains an open item; this skill does not claim to
have implemented or qualified it.

## Preserve native mask intent

Found here: an appearance difference between newly created and generated vias came from native
`solderMask` semantics — new Fusion Auto vias differed from generated vias that carried missing
attributes or legacy `alwaysstop`. The corrected board explicitly used `solderMask="auto"`.
Preserve deliberately tented/open modes; **do not normalize every future design to Auto solely to
make it look similar.**

A mask-contract checker maps explicit Auto/on/off and legacy STOP/limit behavior separately. The
native exchange converter rejects a loss of explicit intent when the source already has it. In the
tested board profile, Auto opens both faces with fixed 0.05 mm mask expansion. Variable/custom
expansion remains unsupported by that converter and is rejected. These are tested version/profile
semantics, not timeless defaults for all CAD software.

Run the mask-audit tool on the native check board and inspect fresh mask DRC. An earlier inherited
KiCad tenting default concealed openings; copper DRC alone could not catch that conversion gap.
Vias are board objects, so a via-only change does not require inventing a changed footprint library.
Prove library equivalence and state when the matching library file is byte-identical.

## Each rule here has a recorded review

- A minimum-drill migration: every actual drill enlarged, an active-rule negative control, retained
  geometry scope and explicit remaining clearance findings.
- A native mask correction: exact mask-only scope, readback audits, focused regressions and the
  cited CAD-version-specific explanation.
- A coordinated local-shove return: measured coordinated moves, enlarged power vias and fresh
  native clearance evidence.
- Focused checks for the mask contract, native via clearance and the native exchange. Read their
  invocation requirements before running; dated package/publish scripts are reproductions of their
  original source, not latest-input pickers.

Keep the report hash/version with every result. This skill records a repeatable review and repair
strategy; it does not implement Fusion's interactive shove engine or complete a board's
manufacturing qualification.
