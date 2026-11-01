# Routing practice: placement, escapes, planes, and exchanges

<!-- provenance: predecessor — adapted from the predecessor repository's
     routing-practice reference (see vendor/PROVENANCE.md). Their project-
     specific script paths and board revision labels were neutralized for the
     doctrine layer by the `provenance: predecessor` rule; the laws and their
     measured examples are kept as adopted. -->

These are lessons from the predecessor's native-archive routing work. They
describe a workflow, not a claim that a particular PCB is complete or
fabrication qualified. Read the current design's rules and evidence before
reusing any dimensions or scripts.

## Make the board routable

1. Inspect both faces of a BGA. A legal top-side dogbone can put its
   through-via into the back-side capacitor's land. Model the real inner and
   outer annuli, drill clearance, and same-net SMD/via clearance before
   choosing escape slots.
2. Allocate short escape slots at **both ends** before long interconnects.
   Prepare the amplifiers, drivers, receivers and PHY as well as the
   controller. Match pins to legal adjacent slots; reserve those slots before
   searching for longer escapes. A greedy long escape or early strap
   connection can fence in several neighboring pins. For a fine-pitch PHY,
   alternating via rows and a joint assignment of mutually compatible
   traces/vias resolved twelve ports that separate greedy searches had left
   partly blocked. Keep this step reproducible: a checked-in planner with
   behavioral tests replaces scratch generators whose recorded evidence
   drifts from their own code. This repository carries the planner as
   `autoroute/escape_slots.py` (config-driven, plan-only by default).
3. Move obstructing support components when necessary. Preserve their
   devices, packages, values, nets, and assembly side; check body spacing as
   well as copper. Keep decoupling paths short and assess the changed loop,
   rather than claiming that connectivity alone validates a capacitor
   relocation.
4. Fan supply pins into planes. A long surface connection between supply
   balls can surround a signal ball and prevent its escape. Do not mistake a
   supply net's connection count for a usable distribution layout. Reserve
   shared ground-stitch locations for component groups before the long
   routes fill their available space. A ground island can have room on its
   own face while signals on another layer block every through-via location.
5. Reserve explicit exits for oscillators and other critical signals. Route
   the escapes and external sections separately when a shortest-path search
   would cross another clock's exit. Verify clock direction before locating
   a series resistor: the DP83825I XI/50MHzIn pin is an input.
6. Choose routable layers deliberately. Keep return planes continuous and
   retain converter current paths. If another inner layer is used for
   signals, protect the power paths and recheck the resulting filled
   distribution copper.

Keep reviewed checkpoints while changing the routing strategy. Resolve local
connections and all required escapes before asking the global router to join
the remaining groups. Do not repeatedly extend an autorouter run when its
endpoints have no legal exit.

An escape that merely reaches the edge of a BGA bounding box can still end
in a closed pocket between other tracks. Check that it reaches a usable
routing corridor or a legal layer-change location. Reserve that access
before filling the surrounding space. When necessary, displace identified
generated routes, retain the original/reviewed copper, and explicitly queue
every displaced net for reconnection. A temporary increase in open
connections is not completion. Cut only the obstructing portions of
generated tracks when possible, retaining the rest of their escapes.
Removing a whole net's routing unnecessarily can reopen its dense pin-field
escape and create another routing dead end.

Place shared-return stitches outside busy escape exits when possible. A
legal via at an exit can trap several signals. Compare another accessible
position, or rotate a nonpolar support capacitor to align its ground with
the shared return. Preserve the device, package and value; reconnect both
pads and remove the obsolete private branch before refilling and checking.

## Check the geometry proposed by a router

For large BGA changes, use the additional
[checkpoint lessons](constrained-routing-checkpoints.md). Required grounds
must be present in the same constraint set as signals; a solver's
candidate-set result and a capped native error list do not establish
complete board connectivity.

- Raster or maze searches propose routes; exact copper geometry must accept
  every retained segment and via. Include net-class and object-pair
  clearances.
- A single-layer search can fail even with escaped endpoints. A multilayer
  search must model all-layer via obstacles, both-face SMD clearance, drill
  separation and reserved power/return regions. Penalize extra transitions;
  validate the final smoothed paths and mutual spacing of proposed vias
  before mutating the board. Grid resolution can hide narrow legal channels.
- Disable automatic neckdown unless its result is explicitly constrained and
  checked. One router run produced 0.0936 mm segments against the governing
  0.125 mm minimum; that result was rejected.
- Ground planes do not eliminate all ground vias. A fresh pour can leave a
  crystal and its load capacitor on an isolated surface island. Connect that
  group to the return plane; do not automatically add a via to every GND pad.
- At a footprint with a pre-existing hole-clearance problem, a pad-center
  route may be impossible even when a legal route can attach at the pad's
  outer edge. Check the new copper against the actual hole clearance and
  keep the original footprint finding visible. Do not change a rule to
  manufacture a pass.
- Differential routing requires a coupled path, compatible layer
  transitions, and measured endpoint lengths. A fixed width/gap and equal
  trace length do not establish impedance; use the actual fabrication stack
  and relevant guidance. Check both orientations of a USB-C connector's
  duplicated USB 2.0 pins. Include the connector branches when measuring
  mismatch; matching only the long paired section can miss a material
  difference at the connector.

### Declaring a net's join unroutable needs a blocker inventory, not a rule change

When a pad's own field and other nets' copper leave no legal escape
(observed in one VQFN comparator case: the VCC pad hemmed by its EP/IN−/IO
pads at 0.38–0.69 mm and neighbouring fanout vias at 0.32 mm, ~1 mm of legal
run on every layer), the finding only becomes evidence after exhausting the
strategy set and recording it: (a) a blocker inventory — every object within
~4.5 mm with kind, layer, net label and distance, same-net copper
separated; (b) a legal via census (ring scan by radius/angle with the
router's own clearance model); (c) single-layer maze reachability from the
pad to each legal via point; (d) multi-layer maze attempts with
coarse-first steps. If all fail, roll every attempted route back (no dead
copper may remain in the stem), bind the evidence to the stem digest, and
hand the corridor-opening options — relocating the hemming vias/lane copper,
a local escape redesign, or a plane moat the reviewer should refuse by
default — to the user as a layout-conflict decision. Never widen a
clearance or accept a detour to make the join.

### Revert whole rejected route networks, including their detours

A maze rejoin that succeeds electrically can still fail the review standard:
one first rejoin ran its 25–50 mm detour along the board's right edge,
through the connector area, clipping a chassis pad at 0.067 mm against
0.125 mm. Delete the whole detour network (identify it exactly — every
segment at that run's width class — and prove no conforming segment is
caught) rather than patching individual segments; re-present the original
user decision with the corridor evidence. Patching single segments leaves
the same corridor preference to re-offend.

### The router's pad model is optimistic for large shell lands

<!-- provenance: predecessor -- measured on their board's USB shell lands; the
     rule is not board-specific. -->

The natively-checked router's clearance verdicts are only as good as its
copper model. Large PTH shell lands (the USB-C pads SH3/SH4 of that board)
come out smaller in the router's model than in the board engine's DRC, so a
long corridor that slides along the board edge "passes" the router's
path-clearance check and then fails the engine's DRC with clearance/shorting
against the shell pad. The same corridor re-offended three separate maze
joins before it was fully barred. When a route runs near a big shell or
mounting land, treat the corridor as barred until a fresh native DRC on the
actual accepted copper proves it clean, and revert the whole network on the
first shell-pad finding.

### The maze helper needs at least one soft obstacle

`connect_groups(soft_obstacles=[])` crashes inside its `unary_union`; when a
layer set has no foreign fills (a plain surface layer with no pours), pass a
harmless sentinel geometry placed outside the routing bounds and say why in
a comment.

### Plane-pour layers are never a maze layer; per-join monitoring reads stale fills

Two related traps when joining pad clusters automatically:

- A plane layer (GND/pour) must never be in a signal net's maze layer set,
  even as an apparently "empty" layer — the maze takes it as a free lane,
  and the next refill slits the pour into islands (one pass alone produced
  3,600 plane segments; the ground group count rose 14). Surface pours are
  not free either: long surface routing split 19 pads off the main pour.
  Verify every routing pass by recounting the pour nets' group counts on the
  REFILLED stem, and repair the slits (reviewed stitch mechanism) before
  continuing.
- Per-join group-count monitoring computes groups against the fills of the
  source stem, so copper added by the running pass is invisible to it: a
  pass can slit pours and report "0 reverts". That monitoring is a guard
  against gross regressions only; the fresh-fill recount after the pass (and
  a repair pass if counts rose) is the actual standard.

## Preserve a routing exchange correctly

### Finish endpoints as well as connectivity

A maze search can reach a target's copper area without reaching its intended
anchor. Measured: a trace ending 0.20 mm short of a via centre and three
traces stopping near pad edges — all four had passed electrical continuity
checks. Preserve the requested pad/via centres and exact track junctions as
explicit routing goals; validate the final approach segments after
smoothing. Do not stop merely because two copper shapes overlap.

Exact T junctions on a receiving trace's centreline are valid. Straight/45°
runs and merged collinear segments are this project's finishing preference.
Preserve intentional thermal/plane attachments and individually reviewed
pad-edge exits, especially where an inherited connector hole makes the pad
centre inaccessible under the active clearance rule. Blindly snapping every
endpoint can create a real violation. Clearance and fresh pour checks still
apply after endpoint edits.

The terminal-endpoint audit (adopted in this repository's `verify/` layer as
`verify/endpoints.py`) reviews terminal ends, including width-only track
contacts. It excludes through-routing/shared internal vertices and does not
decide whether every pad-edge case is accidental. Its findings are review
candidates, not an open-net count. Use coordinate tolerance appropriate to
the export precision: 1–2 nm rounding changes in a round-trip export are not
manual reroutes.

### Preserve physical polygon boundaries

Fusion native pours store an outside contour. Legacy EAGLE polygons have a
width-bearing contour; Fusion expands it on import. Copying the same
coordinates between formats can therefore change the physical region on
every round trip. The checker must model the same boundary convention as the
destination.

The predecessor's `pour_boundaries.py` implements the verified rectilinear
case: inset native boundaries by half the width when writing legacy
vertices, then expand them by half the width for native verification.
Historical default modes do not establish this equivalence. Preserve widths,
clearances and ranks; compare the recovered polygon areas, not just vertex
counts or their ordering.

The implemented support rejects arcs, diagonals, topology-changing offsets,
cutouts and distinct thermal/minimum widths. Do not extend the same offset
formula to untested geometry without evidence. Seventeen actual return
contours passed the comparison and repeated-cycle tests showed no growth.
This verifies the geometry conversion, not an entire live Fusion update
workflow.

If a return develops opens despite a clean earlier check, compare saved
Fusion fills and fresh native fills. Isolate changes in a diagnostic copy:
one case kept the user's corrected routes while restoring only the former
pour definitions and removed two opens. That identified a conversion
coverage gap; reverting to the stale pour definitions was not a production
fix. The repair retained the current physical contours and connected the two
supply groups between existing via centres.

### Retain the chosen routing and evidence

- Bind the input board, exported routing design, session, layer map, and
  imported result with hashes. Preserve the user's original CAD archive.
- Distinguish retained fixed copper from movable seed copper. A movable via
  needs a validated routing padstack and must be imported from the result.
- Never silently skip a `FIXED_VIA_*` session entry unless the source board
  still contains that net's via at that location. A warm-start experiment
  had removed seed vias from the retained board while its importer skipped
  them as fixed; restoring 81 validated seed vias changed the reported
  missing links from 85 to 43. The importer now rejects an absent fixed via.
- Resume from a fresh, validated design export. A trial that loaded a
  previous design and session together produced overlapping routes and was
  rejected; its exact upstream cause was not established.
- Preserve a tested candidate before trying another routing strategy. Do not
  publish a session import whose validation report contains errors.

## Join isolated same-net groups by agglomeration

A strategy lesson for closing the remaining pad-to-plane groups after all
real escapes exist:

- Joining every isolated group onto the single largest (main) group stalls:
  once the stragglers are far from that group, nearest-anchor direct hops
  get rare and every maze search faces the whole board span. One pass
  stalled at 81 pending groups after only 28 closures, even though plenty of
  groups sat close *to each other*.
- Join the two closest same-net groups instead (nearest-pair agglomeration,
  Kruskal-style): the per-join distance is short, the same-layer direct hop
  stays the common case, and any same-net plane island also counts as a maze
  target. Group count falls the same way — merges are what count, not which
  group is "main".
- A soft-obstacle entry in the multilayer maze helper must carry the fields
  the candidate validator reads (`layer`, `shape`, and `kind`/`net` for the
  same-net return gap); filling dicts with geometry only raises inside the
  router instead of softly avoiding the pour.
- Refill churn is not a regression: after refilling, joined vias become
  their own copper islands that are counted as groups until the next
  refill's polygons merge them, so a net's pending-group count can rise
  (34 → 38 after 28 successful joins) while the true open-connection count
  falls. Compare the authoritative filled-connectivity audit between states,
  never per-net group counts across different refills.
- A same-net trace does not have to be wrong to be harmful: where it crosses
  between the pads of an isolated cluster *over a same-net pour*, the
  trace's outline can cut the pour into two islands and the group count
  rises within one state. Before attributing such a regression, check the
  counting basis: one signal pass initially looked like it raised a fault
  net 17 → 18, but 17 were *missing joins* and 18 were *group counts* from
  different audit styles — like-for-like group counts showed every touched
  net improved. Re-run the per-net group count with one audit method and
  revert only joins the identical method proves harmful.
- Every join is an electrical decision, not just a closure. Prefer one short
  via into the plane over long equal-width traces: the plane carries the
  current and the loop stays short. Size a trace bridge by what current can
  flow through it: bypass-cap attachments differ from bridges that carry
  rail current between separated plane islands, which must be sized for the
  rail (the motor-side current budget of that board). The native DRC has no
  per-net minimum width and schematic supply classes carry width 0, so
  width compliance is not machine-checked anywhere else — keep a
  width/purpose audit of every generated supply join until the routing
  finish review, and treat provisional widths as unreviewed, not approved.

## Merge a returned library's 3D assignments under the guards

When a user returns a Fusion-updated library, the cloud round-trip
re-encodes some facts that the footprint/assignment signature guards then
treat as real changes. Do not bypass the guards; normalize semantically
identical encodings symmetrically on both sides, under set-equality checks,
and record every normalization in the merge report:

- `-0` versus `0` pad coordinates (numerically identical; rewrite both
  sides).
- The EP paste suppression: EAGLE `cream="no"` versus Fusion's
  `solderPaste="off"`.
- Fusion drops EAGLE `route="all"` on thermal connects: copy the retained
  cache's connects back onto the donor only when the (gate, pad, pin) sets
  are strictly equal.
- Reordered `<connect>`/`<smd>` child ordering is handled by canonical
  comparison already; do not reorder the cache to match the donor.

If Fusion reports the schematic and PCB "not in sync" while the pair's
consistency checker proves them consistent, check every retained generation
before touching CAD. A generation gap (one stale export pairing old and new
documents in one session) reproduces the report from a stale Fusion session.
Deliver the proven-consistent evidence and import instructions instead of
inventing electrical changes.

Publishing an inspection copy of a board a background pass is still writing
needs a parse-verified snapshot copy (retry on torn reads) and a manifest
that records the snapshot hash, the live pass state, and what verification
is still pending. Retain the previous upload before replacing the exchange
files.

## Interference and raster checks the native DRC misses

Two user-found defects on predecessor inspection uploads both fell between
the mechanical checks native tooling runs. Enforce both classes explicitly
before another Fusion upload.

### Courtyard clearance is not body clearance — check THT rings against physical bodies

Footprint courtyards are drafting outlines smaller than the physical body; a
native DRC that runs on pad/courtyard geometry never sees a THT pad's copper
ring passing through a neighbouring body, yet the 3D view shows it
immediately (user-reported: one electrolytic's pad-2 ring, outer Ø1.45,
crossed a bottom-side SOT-23 body by 0.115 mm in plan). A body-interference
checker closes this class:

- It resolves each element's body outline from the package 3D metadata
  (body length/width/height/mounting type) and falls back to the tPlace /
  tSilk / tKeepout extents when no metadata exists, noting which source was
  used — a connector with no package 3D body yielded only an
  outline-circle finding and needs a 3D visual disposition, not an automatic
  move.
- It transforms bodies with the EAGLE rot semantics (angle + mirror flag);
  THT pads (drill > 0) become outer-ring circles (diameter attribute else
  drill + 1.8) and a finding is the ring/foreign-body plan intersection.
  THT pad rings exist on BOTH faces, so a bottom-side body collides with a
  top component's ring.
- It reports body-body overlaps as data — dense two-sided assembly has many
  legitimate top-over-bottom plan overlaps — while THT-ring-through-body is
  a hard finding. Do not report the overlaps as violations; do not hide them
  either: name each finding (single-count findings must be named, they are
  exactly the ones the user has to go find manually otherwise).

A placement fix is judged on the plan-overlap rule, but candidate moves must
then be swept against ALL same-face exposed foreign copper — foreign SMD
pads, via annuli of other nets, and foreign tracks — before the stage is
checked by a fresh native DRC. One first repair attempt (+0.4 mm x) hit both
halves of this: the move cleared the ring but put the diode's pads on a
foreign via and track (5 shorting_items, 4 clearance on a board that had 0),
because the pre-move sweep looked at fills only. And micro-shifts of a part
in a congested cluster are not free: a diode was hemmed in all four
directions while its 8 mm can could not move onto neighbouring passives'
pads. When every direction is blocked, stop proposing micro-moves and take
the placement-conflict decision to the user with the blocker inventory —
that is a cluster decision, not an algorithm one.

### Repairs of a schematic's raster must verify netlist, contacts and raster together

When an integration pass draws new schematic content at plain-mm
coordinates while the user's originals sit on the 1.27 mm (0.05 in) raster,
a raster regression appears in Fusion even though the netlist is untouched.
Close it with four checks that must all run together: netlist identity
(parts + pinrefs), every instance/junction/label and every sheet-net segment
endpoint on the raster lattice, every junction lying on its own net's wire,
and the schematic geometry audit baseline. Two semantics matter in EAGLE
schematics and both are the user's idiom, not errors:

- A wire-less net segment whose pinrefs all land at one identical coordinate
  is a coincident-pin connection; verifiers must exempt it and re-snapping
  must not invent wires for it.
- Sheet net segments and library symbol graphics share the `wire` tag;
  raster checks scope to sheet net segments only. Symbol graphics are
  arbitrary and are not violations.

Classify any remaining pinref-without-wire segments as coincident-pins vs
MISSING-WIRE so a real dropped wire cannot hide behind the idiom.

## Use filled connectivity as the finishing check

After moving a power region, check how its connecting traces and vias enter
the actual fill. Measured: one axis revision passed width-based
connectivity with a 1 mm trace centre 0.375 mm outside its pour, and a
supply via whose annulus overlapped its plane by only 0.0125 mm. Per-pad
endpoint checks did not expose these sole connections. Use an all-net
point/plane diagnostic, matching fresh fills, inspect any edge-only entry,
and provide a deliberate connection into the region.

Explicit-copper connectivity omits planes. A router also sees only what its
exchange file represents: ignored fills can create false opens, while solid
outlines can falsely join clipped plane islands. Export actual filled
polygons with their holes when analyzing islands, and distinguish this from
outline data. Use the actual connected island as both a possible start and a
destination; restricting searches to pad centres can overlook usable copper.
A plane-to-plane connection may require only a via, which must still be
reported as a successful mutation even when it adds no track segments.

Do not rely on an unprotected filled neck while rerouting nearby signals.
Preserve critical paths with explicit copper or a reviewed routing
reservation, and connect to stable pads/vias where possible. Re-evaluate a
reservation when it blocks a better power-layer connection: one short supply
bridge was checked against actual copper, followed by a fresh check of the
surrounding fill. Connectivity alone does not qualify its power capacity.

Rebuild the exact candidate in the native CAD engine, refill its zones, and
run DRC. Inspect isolated pad groups, dangling vias, and supply/return
islands as well as signal air wires. A routed signal can split a previously
connected pour. Repair the resulting connection and rerun the native check
on the changed file.

A one-layer dangling-via finding does not prove the annulus is dispensable:
it can join two otherwise separated traces on that layer. Replace the copper
join before removing the drill. A dangling track may have live interior
junctions; trim its unused ends instead of deleting the whole segment when
needed. Compare terminal groups, refill, and rerun native DRC after cleanup.

When displacing a short chain of routes, reconnect the surviving copper
groups. Recreating every deleted bend can fail because the new ground return
occupies those old bend coordinates. Preserve the external anchors, verify
the new paths, and check every affected net, including power planes cut by
the new copper.

Mask-opening checks need filled copper as well as pads/tracks. A warning
about an unassigned mask graphic may be a representation issue, but it can
also expose another net at a corner. Enumerate the copper nets under each
aperture before classifying a warning; do not suppress it based on its name.

Report source clearance checks, the router's remaining connections, native
unconnected items, and Fusion DRC as separate measurements. They are not
interchangeable counts. Keep the matching source and report hashes with the
handoff; never substitute a report from an earlier candidate.

## Check the actual handoff, not just its generator

- Recheck the returned schematic's visible supply labels. Fusion changed
  newly added GND symbols to `smashed` without retaining VALUE attributes,
  hiding 15 labels even though the earlier source renderer showed them.
  Restore the selected symbol's instance text without moving wires or
  replacing the symbol.
- A standalone library owns its display settings. Preserve all available
  copper layers there while keeping the board's physical stack separate.
  Prune unused dependencies and compare the embedded LBR, schematic cache
  and board packages; correct component counts alone do not prove that
  footprints are visible.
- Preserve byte-bound CAD and reports through Git. Check attributes before
  staging; a Windows line-ending conversion can invalidate recorded hashes.
  If attributes change after staging, refresh the intended paths and compare
  their index blobs with the verified artifact bytes before committing.
- Publish a complete matching SCH/BRD/FLBR set only after the checks refer
  to its exact contents. On receipt of another user export, treat it as
  authoritative and clearly identify any older upload set until its
  replacement is prepared.

## Learn from a manual routing revision

Use read-only return/routing helpers to identify actual incoming documents
and compare complete authored track chains. Inspect their review candidates
with real obstacles and filled copper before editing. Keep each proven local
circuit together when moving a group; enumerate its component references,
net connections, custom lands and full via banks. A bounding rectangle alone
can split a current path or leave an old interface branch behind.
Reconnect group boundaries, then review the whole affected path.

After relocating a functional group, review complete routes across the moved
boundary. Joining the retained fragments and passing DRC can still leave a
large detour. One cleanup round shortened a 13.79 mm motor-connector branch
to 6.47 mm at unchanged width; repositioning a displaced encoder termination
removed a long receiver-side loop. Compare branch topology and length,
inspect both faces, and preserve local Kelvin pickups and the user's latest
repairs. For a three-terminal net, share a suitable pad/via junction instead
of drawing nearly parallel independent legs. Total copper length is not
endpoint delay.

Compare the user's latest authoritative export with the previous candidate
before editing it. Separate topology, placement, plane distribution and
manufacturing findings. Do not replay older generated routes over manual
work merely because the metrics changed.

One measured revision demonstrates these lessons:

- Remove detours before polishing angles. With only eight component
  placements changed, the explicit centreline sum for one drive-fault net
  fell from 176.90 to 105.98 mm, an MCU branch from 136.59 to 79.49 mm, and
  a flash-clock net from 22.96 to 11.40 mm. Review the actual topology and
  signal role; these sums are not propagation-delay measurements.
- Use coherent horizontal, vertical and 45-degree paths where practical.
  Their share rose from 75.3% to 89.3% of segments at least 0.05 mm long,
  using a 0.1-degree tolerance. This improves readability, but does not
  excuse poorer pair coupling, supply width or return continuity.
- Judge ground stitching by the connected component group and return path.
  GND vias fell from 153 to 132; a fresh native fill reported no ground
  opens. This supports shared returns in that revision, not indiscriminate
  removal of thermal or high-current stitches, nor a claim of measured
  return quality.
- Separate power-distribution changes from route shortening. Replacing one
  filtered supply plane with explicit branches added about 246 mm of trace;
  the whole-board length increase therefore conceals several shorter
  signals. Check branch width, loads and decoupling independently of total
  length.
- Inspect actual filled copper across every affected layer after a plane
  edit. One new supply plane entered the area marked "KEEP PLANES OUT";
  both saved Fusion fill and fresh native fill showed it. A note on the
  board does not enforce a copper keepout. Do not rely on raw plane outlines
  alone.

Do not adopt every change as an accepted example: that revision still had an
isolated supply group, new via/pad clearance findings, dangling transitions,
narrower converter paths and changed pair lengths. Keep these findings
separate from the lessons above. Refill and check both faces before
accepting a routing cleanup.

## Datasheet-driven local layout review

- Inventory every placed reference, but share documents for repeated parts.
  Separate verified manufacturer data from nominal generic-passive
  requirements; a value and package do not establish DC-bias, ESR, ripple or
  thermal ratings.
- Judge bypass placement with its complete supply/return path. Projected pad
  separation across board faces is not routed loop length. A shorter supply
  branch can isolate the ground pad; refill and check both paths after every
  move.
- If a dense processor escape blocks a bypass, first consider repacking
  nearby passives and the bulk capacitor by its inductor. Retain signal
  escape anchors, check displaced net connectivity, and remove the obsolete
  private branch only after its replacement is verified.
- Check both USB-C duplicate contact branches. Matching one endpoint pair
  can leave the other orientation mismatched. State whether lengths include
  vias; geometric matching alone does not establish delay or controlled
  impedance.
- A magnetics plane exclusion can disconnect connector LED/ground pins.
  Check actual filled copper on every plane layer and provide a deliberate
  return.
- Mark optional terminations DNP explicitly. A custom ASSEMBLY attribute
  does not create a native CAD population variant; verify the assembly
  export.

## Project implementations

Exchange checks measured on the predecessor's connector update:

- After user reannotation, map identities using package, pad-to-net
  assignments and unchanged placement where needed; do not compare only
  reference strings. A complete bijection permits swaps without losing
  terminals. Keep the user's current names in outgoing CAD.
- Recognize exceptional footprint geometry by package identity; a shell-slot
  conversion must survive the part being renamed.
- Similar-pitch connector families can require different holes and body
  outlines. Use the selected revision's manufacturer drawing and verify the
  actual native plated padstack, not just the displayed footprint name.
- A local STEP download is not a Fusion cloud package assignment. Preserve
  unaffected models, remove incorrect superseded assignments, and identify
  the exact manual model step instead of relabelling a different
  manufacturer's body.

These are project-specific helpers. Configurable bounds/exclusions were
added for the compact board; several defaults still describe the predecessor's
older, larger board. Supply actual bounds, exclusions and active layers
explicitly, and verify the current via/clearance assumptions before another
routing pass.

## Diagnose search scope and preserve accepted progress

A bounded no-path result is not proof of physical unroutability. Inspect the
actual window, endpoint access and expansion diagnostics. If legal access
exists, try a timed full-board fallback before changing placement or design
rules. Measured: shifted-grid and planning-exclusion changes did not help
one bounded experiment, while a full-board window found a candidate. The
longer detour then needed the usual native/retention checks. This is
improved search coverage, not evidence of a general speedup; retain failed
attempts and their timings.

Wide auxiliary feeds must be checked as power paths. Search to the actual
connected plane, not an arbitrary nearby region. Keep independent feeder
branches separate outside that plane so several loads do not silently share
a long thin trace. Match bulk-capacitor ground repairs to their power-loop
requirements instead of using the default signal trace/via.

An accepted pass must retain every previous terminal relationship and
exterior access after fresh fill. If a new signal severs a ground neck,
reserve the ground first and retry that signal; if necessary defer only that
new signal and retain the other checked gains. One pass withdrew a signal
after it isolated a resistor's ground island, then added an explicit ground
path. A lower total open count alone would have hidden this fault-path
regression.

For a shove-routing exchange, verify initial model terminal partitions
against the native source before routing. Hold an unsupported net fixed and
record it as unresolved; do not waive a mismatch. Keep original native
copper for unselected nets, import only improved nets and required
dependencies through the guarded importer, then apply the full
native/retention and uncapped changed-aperture checks. An empty-selection
identity check proves preservation of original CAD; it does not qualify
replaying every normalized model trace. GND/Power remain disabled for signal
routing even if a model loader warns that an unpopulated power layer is
treated as signal.

Native mask counts can be capped: a check with an uncapped report compares
changed exposed via/pad apertures without that report cap and separately
identifies unchanged intrinsic package gaps. Passing that delta check does
not resolve older mask findings or qualify manual stop artwork.

Exact-centre snapping during SES import can collapse a newly reconstructed
span to zero length. Remove only that newly inserted zero-length wire;
preserve original native geometry, nonzero short segments and vias, and test
path continuity. A model improvement is not accepted CAD: one candidate's
new vias failed real six-layer geometry. Conservative model-only via
exclusion padding may guide the search, but record and validate it against
source rules, reconstruct the physical via separately, and retain the
complete native and mask gates.

For a signal-induced ground island, repairing the island after routing may
be harder than reserving its return first. One receiver route isolated a
connector pin with no copper-clearance error. Restoring the accepted source,
reserving debug ground access, then rerouting those same two signals passed
the full native gate. Preserve this ordering lesson and the rejected trial:
do not accept a lower open count with a newly disconnected ground terminal.

## Local transfers and bounded shove

Bind component specification reviews to circuit roles and actual net pairs
across renumbering; replaying an old reference table incorrectly flags
unrelated parts. Retain the original electrical/MPN/package requirements,
verify both SCH and BRD, and reject missing or ambiguous roles. Do not adopt
current CAD values as their own approval evidence.

A failed broad rip-up route can still contain reusable individual routes.
Transfer only explicitly selected nets whose poses and terminal relations
agree, remove only their actual conflicting sections, reconnect locally,
then rerun native/fill/endpoint/aperture and whole-board retention gates. A
donor's lower open count is not evidence that it is safe as a whole.

Reserve all local PHY pin access together. A compact set of legal vias does
not prove routability from those vias to the rest of the board. Keep
reference-clock and MDI pair geometry checked, and preserve support/reset/
powerdown connections while adding data paths. Count complete controller-to-
PHY paths separately from resistor-only branches. After signal routing,
test filled-ground membership: one resistor became isolated without a
clearance violation, and its return had to be restored before acceptance.

Use spatial indices for repeated candidate-clearance searches. Report timed
matched-input results when claiming a speedup; an interrupted unindexed scan
and a successful indexed scan are only diagnostic evidence.

## Bounded continuous shove

A tested local prototype approach: try angle-preserving parallel segment
displacement before a grid search when repairing a near-limit gap. Preserve
a neighbor's existing legal path before replacing it. Pulling a via lead and
pushing a trace must be one rollback transaction, followed by all-layer
geometry, fresh pours, full terminal/exterior-access retention and native
DRC.

Restrict final junction materialization to the actual edited neighborhood.
A whole-net cleanup introduced a distant zero-length trace in one real
trial; a regression now preserves that remote source geometry
byte-for-byte.

Filter both via position and incoming lead against fixed geometry before a
shove. Use spatially distinct candidates and actual pad-gap midpoints; a
narrow SOIC slot allowed a verified local layer transition that freed the
connector channel where a full-length layer replacement had failed.
Whole-process time must include selection, analysis and native checks, not
only the few-second successful local edit.

Inspect actual returned layer usage before freezing router exclusions.
New signal paths must preserve supply-plane terminal relations after native
refill. Reserve observed critical supply regions in the next search rather
than accepting traded opens. Native plated slots may exceed the
circle-only planning model. A headless ROUTED status can join only a
dangling branch, so require actual terminal-group reduction.

Routing completeness adds actual connectivity-cluster classification and
exact source mapping for padless-copper removal. This repository's own
engine lesson, measured here: `GetConnectedItems` includes whole
filled-zone clusters; `GetConnectedPads` only gives direct neighbours. A
zero-length generated span needs a tracks-crossing gate: fail closed on new
native errors. Ground stitching searched the actual island; new signal
paths must preserve supply-plane terminal relations after native refill.

For release/re-pick observations and paired checkpoint trials, read
[the repeated push/pull study](push-pull-research.md).