---
name: bga-fanout
description: Plan and route BGA escapes with underside decoupling, per-ball access evidence, and matching schematic test connections. Use for dense MCU/FPGA fanout, trapped pins, or exposing unused usable signals; preserve manufacturer restrictions and existing PCB constraints.
---

# BGA fanout and pin accessibility

Identify the concrete board variant in scope before applying anything here. Variants of
the same product can differ in pin inventory, escape recipe and result, and evidence must
never be merged across them. This skill records the method rather than one run's numbers,
so that another agent or machine can apply it to a different board.

Establish routability before committing the surrounding placement. A short
pad-to-via dogbone inside the ball field is only a local escape: it does not
establish access outside the package or room for the later interconnect.

## Establish the actual problem

Use an identified, matching schematic/board/library snapshot. Record variant,
source hashes, package and ball orientation, stack, minimum trace/clearance,
finished drill and annular-ring rules. Work on a candidate when another agent
owns the active layout. Preserve original inputs and manually edited symbols.
Use the installed CAD integration skill for version-specific exchange/checks.

Create an inventory from the manufacturer ball table and actual library mapping,
including every physical ball, not just schematic nets. Expand multi-pad symbol
pins individually. Classify each ball as used signal, usable spare signal,
supply/ground, clock/analogue/special, or manufacturer NC/DNC/reserved. Verify
unused-pin recommendations for the exact package and part.

- Give each exposed spare signal its own named net and schematic access symbol.
  Never combine unrelated unused pins into a common net. A routed via has no
  schematic symbol by itself; represent intentional test access explicitly.
- Spare pins are not interchangeable. Record what each exposed spare actually is;
  a count of spares is not a set of equivalent user I/O.
- Keep mandatory pulls/straps and reset defaults. Routing a spare pin does not
  commission it, assign a firmware function or change its voltage tolerance.
- Leave pins disconnected when the manufacturer requires it. Record exceptions
  individually rather than silently omitting them from the inventory.
- Avoid unnecessary test stubs on clocks, differential/high-speed nets and
  sensitive analogue nodes. Prefer an existing on-path terminal or a documented
  local connection. Supply/ground accessibility uses the actual distribution
  network; do not add long individual signal-style power/ground stubs.

## Plan placement and escapes together

Model pads on both faces, component bodies, through-drills and annuli on every
layer, keepouts, existing copper, critical planes and return paths. Include
required power/ground connections in the same plan as signals. Reserve crystal,
flash and other constrained exits before general routing.

Inspect underside capacitors before assigning vias. Move obstructing parts
outside the signal escape field where a suitably short supply/return loop is
still possible. Keep manufacturer-required local/central decoupling near its
specified balls. Do not replace loop assessment with a straight-line distance
or reduce capacitance to create routing space. Preserve values and effective
capacitance requirements; connect both terminals and remove obsolete stubs after
an approved relocation. Check assembly and body clearance as well as copper.

Reserve continuation space between exterior vias too. Minimum via-to-via
clearance alone can create a wall through every copper layer. For equal circular
vias, a straight trace between them needs centre spacing of at least via
diameter + trace width + twice the trace-to-via clearance; allow routing and
fabrication margin. Check staggered arrangements with actual geometry.

Assign neighboring escapes jointly. A greedy via can block several other pins;
a legal via on top can collide with an underside land. Use the actual permitted
via technology: do not silently lower drill size, shrink annuli, adopt via-in-pad,
add layers or route through a reference plane to obtain completion.

Route to an exterior corridor, accessible test pad or existing circuit terminal.
A via just beyond the ball grid but still under the package is not externally
probeable. For spare access, ensure the exposed land lies beyond the package
body and has usable clearance for the intended probe/rework method. Via tenting
and soldermask openings are part of that definition. For used signals, a legal
continuation must remain available after surrounding fanout is present.

Bound each search experiment and retain its settings/results. A failed candidate
catalogue does not prove the board impossible. If progress stalls, inspect the
specific blocking pads/lands/drills and change placement or escape candidates;
do not repeatedly extend an unchanged search or weaken the rules.

## Apply the demonstrated staged strategy

For trapped pins or underside congestion, use the
[verified staged escape strategy](references/verified-escape-strategy.md).
It describes local seeding, exterior corridor reservation, limited neighborhood
rip-up, fresh-fill rail repair, spare test access and final cleanup. Read its
acceptance-evidence and regression-trap list before reporting a result, and adapt
any dimension it records to the actual board rather than copying it as a default.

## Verify and deliver

A plane outline is not proof that a supply via is connected. Antipads and the
minimum pour width can divide a nominal plane into isolated islands. Verify
every supply-ball group against the actual fresh fill and an external rail
anchor; retain short bypass returns while repairing those joins.

Refill zones and run the destination CAD's DRC, plus an independent connectivity
check over all terminals. A capped unconnected-item report is not a complete
count. Audit pad/via centre endpoints, layer transitions, accidental crossings,
plane islands and displaced nets. Compare against the baseline: new electrical
violations in the changed scope are a failed candidate, not an accepted fanout.

Publish a per-ball table with function, net, classification, route/access endpoint,
layers, connected status and any manufacturer exception or remaining blocker.
Distinguish local dogbone, exterior escape, completed circuit connection and
physical test access. Never count a proposed or disconnected endpoint as done.
Include supply/ground and capacitor-loop evidence separately from signal counts.

Keep current schematic, board, library, previews and verification hashes together.
For a Fusion archive, report actual native import/ERC/DRC and 3D synchronization
separately from static or converted KiCad checks. Preserve rollback snapshots.
Do not call a partial fanout, clean local DRC or merely connected supply network
fabrication-ready or electrically qualified.
