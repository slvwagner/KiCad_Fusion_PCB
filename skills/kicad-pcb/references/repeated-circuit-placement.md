# Repeated circuit placement and MCU support

Use this when repeated channels or banks must share one arrangement: how group membership is
established, how one template is fitted at every anchor, how physical and electrical constraints are
checked separately, and how a routing trial is staged before it is replicated. Pair the placement
with a scoped routing trial; **component fit alone does not establish routing, thermal performance,
EMC or fabrication readiness.** Board-independent.

## Establish correspondence electrically

Build groups from schematic sheets and pad-to-net roles. **A reference designator or a nearby board
coordinate is not a membership test**: shared multi-channel ICs appear on several sheets, and a
connector's reference may not follow bank order. Match package, value, numbered-pad connections,
channel index and group rails. **Reject unmatched or ambiguous roles** instead of choosing by
reference sorting. Use explicit schematic-reviewed context for otherwise identical bypass parts — for
example the buffer and enable-gate capacitors on one shared supply sheet.

Keep the source footprint, model, variant population and net assignment for each destination. Copy
only the placement transform. Translate smashed board attributes with their component; **preserve
exact connector anchors, including the original decimal coordinates.** EAGLE applies rotation before
mirroring.

## Fit one template at every location

Anchor a template at each retained connector. Check every proposed relative position against fixed
obstacles and neighbouring groups at **all** locations. **The tightest location determines the shared
envelope**; do not silently make one bank different to bypass an encoder header or bulk capacitor.
Separate genuinely shared control parts from the repeated bank membership.

Arrange parts by their electrical role: connector/protection, output driver and bypasses, input
divider/filter and receiver, logic interface, and supply selection. Place large and sensitive parts
first. Pack small support parts around the pins they serve, then inspect the result visually.
**Minimum rectangle spacing alone does not produce a sound electrical layout.** Select nonpolar
capacitor orientation using both its supply and ground destinations; minimize switched-node reach for
the core inductor. Move MCU clocks and their load parts as coherent circuits.

For CPU bypassing, associate parts with actual power-ball clusters and measure pad-centre distance to
the intended rail. Reserve room for future signal escapes and return vias on both faces. **A short
straight-line distance is a placement metric, not a routed-loop, inductance or timing measurement.**
For a BGA processor, the vendor's hardware development user guide (NXP HDUG, sections 3 and 7.2) is
the placement reference. For a driver IC with an exposed pad, inspect its datasheet's local-bypassing
and exposed-pad return/thermal sections (sections 10–11) before routing.

## Check physical and electrical constraints separately

- Compare same-face package bodies and courtyard envelopes. A bounding box for a round electrolytic
  includes empty corners; inspect its actual circle and pad geometry before declaring an obstruction.
  Decorative pin markers and reference text are not the component body. **Do not count opposite-face
  bodies as same-face assembly collisions.**
- **Check and report outline coverage, not only an empty overlap list.** Measured on a real board: a
  body review exposed 22 components silently skipped by a layer-51-only check. The body-audit tool
  also reads a reviewed package body drawing on the documentation layer (48) and named closed
  silkscreen proxies. It records each outline's source, flags missing bodies, compares both faces
  separately and reports small gaps separately from overlaps. **Unknown silkscreen graphics must not
  silently become body dimensions.** This checks nominal 2D outlines, not model alignment or maximum
  manufacturing dimensions. Run it over the analysis board and a report path; the report includes
  overlaps, outline provenance, coverage gaps and close pairs. **The proximity threshold (0.25 mm) is
  a review aid, not a manufacturing rule.** Keep source hashes with saved evidence.
- Reconcile a 3D screenshot against the actual 2D component coordinates before moving parts. Native
  Fusion repacking preserves the old mechanical cache; regenerate/update the 3D PCB from the changed
  electronics to review current placement. **An unchanged cached 3D document is not a fresh placement
  preview.**
- Through-hole pads, holes and slots occupy both faces. A component placed under a USB shell can
  clear the top body and still hit its mounting lands.
- Use the source's own copper-to-edge, pad clearance and mask-expansion settings. Measured on a real
  board: the return used 1.016 mm copper-to-edge clearance and 0.1016 mm mask expansion per side,
  and a generic 0.2 mm intercomponent gap
  did not prevent mask bridges. **Fix the placement, not the rule.** Internal footprint mask bridges
  are a separate library/fabrication question.
- Verify full schematic/board pad-net parity, every repeated relative pose, connector positions,
  layer/profile preservation, unchanged caches and model coverage. Run fresh native DRC on a verified
  conversion and inspect both faces. Bind reports to exact board/project/rule hashes. **Retained
  metadata findings must be enumerated**, not described as a clean consistency pass.
- A newer Fusion return may legitimately change rules from the native seed. Reuse footprint geometry
  only after comparison; record an exact reviewed before/after rule delta. Reject extra changes
  outside that delta. **A layer-ID mapping used for analysis must never leak back into the user's
  upload profile.**

## Demonstrated implementation

### Native Fusion stack preservation

A list of active display rows and a `layerSetup` string **do not establish** that a Fusion import
retained the physical copper layers. Measured on a real board: a legacy normalizer removed
`designrules/layerstackup` and `V2_ExtendedLayers`, and the return then contained a default two-layer
stack while still showing the full set of layer names. For native extended-layer designs, return edits
through the original native containers with the native Fusion exchange tool. Compare physical stack
layerdefs, materials, version, display IDs and layerSetup; read back the archive and prove unrelated
members were preserved. **Keep compatibility normalization confined to internal analysis. Test the
real Fusion round trip before claiming the fix is application-verified.** Source mechanical cache and
preview preservation is not a freshly generated 3D board.

For repeated motor stages, the connector pitch need not equal the driver-IC pitch. Preserve the
selected anchors and match internal circuits about their driver/receiver anchors; otherwise adjacent
bulk capacitors can overlap ICs. **Check the receiver's real VCC pin before copying a bypass
position.** A visually similar but electrically misplaced bypass must not become the common template.

Mounting holes need screw-head/spacer room on both faces and copper/via restrictions, not just a
drill circle. Reserve their space before finalizing component groups. Model circular restrictions and
the NPTH hardware courtyard in the native check. **A whole-bank translation preserves the user's
relative arrangement better than scattered individual shifts.**

Finally, reserve BGA escapes and power/ground return candidates before packing the underside.
Measured on a real board: a diagnostic found candidates for all the connected balls with the earlier
fine-via rules and capacitors freed, but fewer with the capacitors fixed. **That is candidate-set
evidence, not completed routing or permission to change fabrication rules.**

The repeated-placement tool provides guarded role matching and attribute-aware movement. The
placement-policy script for a revision is source-hash-bound and refuses routed inputs; the placement
verifier checks the result and produces measurements. Measured on a real board: this demonstrates
equivalent multi-role banks on an unrouted board, **not a general autorouter or proof that future BGA
escape paths are legal.**

## Gather before replacing; insert groups from a frozen snapshot

When a user requests regrouping an already routed design, inventory the latest coherent user return or
published snapshot identified by content and hashes. **Reconcile a newer user return first**; do not
treat a stale published snapshot or another agent's changing working file as the source of truth. Pin
the schematic, board, library and rules as one source. If the planning variant already derives from
that exact snapshot, prove the identity and preserve its variant changes.

Capture group membership and pad/net roles **before** changing packages. Keep shared ICs in a single
owning group. Represent electrical banks as parents and movable cells as children: driver with its
bypasses, receiver/filter, selector and fuse, connector, shared readback. **Parent selection must not
duplicate parts.** Clone the placement only after matching numbered-pad roles, package and value;
identical bypasses need explicit circuit ownership. **Do not infer ownership from nearest position or
reference-number order.**

Reserve connector access, through-hole clearances across every copper layer, mounting hardware and
sensitive pin escape corridors before filling the board. Through-hole selectors can be more
constrained by retained routing than larger SMD cells. Include native courtyard polygons and
opposite-face restrictions; body rectangles alone missed a power-package underside courtyard on one
part. Allow cell-level movement and explicit per-component adjustments when the user permits them, but
**keep bypasses near their actual supply pins and report any departure from the repeated template**.
Do not scatter parts across the board merely to pass rectangle collision checks. If a group has no
acceptable checked position, retain it visibly in a labelled placement tray with a specific reason.

Store coordinates, anchor, rotation/side, electrical parent, member list and local routing ownership
in a versioned recipe. Moving a rigid cell transforms its owned complete local tracks with it. **An
individual-part adjustment invalidates incident local tracks**: regenerate/check them or reject the
move. **Never leave stale copper at the former pad positions.** Reject a move that crosses retained
boundary routing unless the boundary reroute is explicitly included.

Fanout is useful only with actual pad/net identity, available layer/clearance and return-path checks.
Distinguish reserved escape space, checked complete local connections and unfinished boundary routes.
Split same-net intersections into shared native vertices; **do not call overlapping copper a verified
junction**. Review both faces, pad-centred endpoints and fresh native DRC after insertion.

For Fusion, **do not invent a native XML group serialization.** A documented ULP selection helper may
use `clrgroup(board)` and `setgroup(element/wire/via)` to select exact members and owned copper; this
is a selection operation, **not proof of persistent group creation or a tested live application round
trip**. Keep the recipe authoritative and state whether the helper has been run in Fusion. See
[Autodesk ULP built-ins](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-ULP-BUILTINS-REF.htm).

Measured on a real board: a staged regrouping organized a large set of physical parts into a much
smaller set of electrical groups, with role-matched repeated input/output banks. Its source identity,
placement recipes, per-cell routing evidence and outstanding work are revision-specific; **read the
current report before reusing any measured result.**

## Test a complete bank before replicating its routing

For regrouping a routed board, pin the coherent schematic/board/library source and define ownership
before moving anything. Model the electrical bank as a parent with smaller functional cells: driver
and bypasses/current limit, receiver and input filter, logic interface, supply selection/protection
and connector. Keep genuinely shared control parts outside the repeated membership. **An IC used by
several channels is still one physical part, owned once.**

Place each cell around its actual pins and destinations. Fit the same component template at all fixed
connector anchors, including both-face lands and mounting clearances. Also overlay retained tracks:
**an empty body-overlap report can hide obstructions to USB, MCU access or other boundary routing.**
Show those conflicts in the placement preview instead of treating a visually clear region as empty.

**Test routing one complete electrical bank**, including its connector, supply, logic and shared
receiver. **A single driver fanout is not a bank-level test.** Reserve usable signal exits and local
bypass/return paths before filling the remaining corridors. Opposed pad rows can trap a pin even when
each component has ample body clearance. **Repeated same-net IC pins each require connectivity; one
via for a unique net does not prove all its pins are connected.** Use accessible shared ground returns
where appropriate and verify the resulting filled islands.

Repeated component placement **does not require identical copper**. Different fixed neighbours at each
connector can require different escape vias or boundary routes. Solve the first bank against its real
surroundings; then check replication at each other location. **Requiring every proposed via to fit at
all anchors during the first trial can overconstrain the search** and waste time without improving the
component template.

Judge the trial with fresh native fills/DRC, complete terminal partitions and independent exact
pad/via-centre endpoint checks. Keep local-net completion, native open items, clearance findings and
insertion conflicts separate. Preserve failed trials with their source/settings; choose the next
change from the named blocked terminals rather than repeating a broad autorouter pass. **A placement
approval records the user's preferred arrangement, not electrical completion.** Apply only owned
component/copper transforms; regenerate affected incident routes and validate all retained terminal
groups after insertion.

Measured on a real board: a matched-bank proposal covered every body outline with zero overlaps, but
its first-bank trial completed only **most of its local nets**, with several **native opens**, zero
copper-clearance/short findings, dangling vias and silk-over-copper findings. Its endpoint check also
caught a pad-edge-only attachment that electrical connectivity had missed; the final trial centres
that link. Retained nets outside the repeated function still conflicted with proposed lands. **This
demonstrates grouped placement and an informative routing trial, not a completed routing skill.** Keep
these revision-specific results separate from other variants or later full-board routing counts.

## Returned bank test: merge evidence and limits

Measured on a real board: a returned bank had been placed below the outline. **Match electrical roles
and restore the connector anchor before repeating it**: one connector's translation was not the same
as another's, and a single translation of every nearby component would have moved an encoder connector
incorrectly.

The checked review repeated the same roles across several banks and retained the MCU exits, spare
connections and bypass supplies/returns. **A smaller overall open count does not establish complete
retention**: earlier input/output groups still needed reconnection. **Report the per-terminal
regression audit alongside totals.** Both-face body checks also do not prove a pin has a legal via
exit. Larger buffer-cell experiments were rejected, not treated as a routing success.

When a component type changes, **compare physical schematic terminals as well as pinref names**.
Measured on a real board: a resistor device carried a capacitor value; restoring the part to the
standard capacitor symbol required shortening both wire landings by 2.54 mm — two steps of the 1.27 mm
schematic grid. Grid and logical pinref checks passed the initially disconnected drawing; the
independent native root-netlist/PCB link rejected it. Include that comparison before publishing a
library/schematic substitution.

Route reconnections between complete existing copper groups. **Restricting the search to two virtual
cut ends can miss routes through existing vias**; the full group search enabled the repairs the
partial one could not. Conversely, **removed internal junctions are not fixed physical terminals**:
collapse their graph before moving a cell instead of routing back to an obsolete point inside a newly
placed part. These are tested planning helpers, **not proof that all trial layouts are routable.**

Materialize decimal T junctions explicitly. **A mathematically coincident branch can miss exact
floating-point line intersection**; the bounded endpoint check in the junction-splitting tool fixes
the observed case without using copper width as a junction rule. Its regression includes a nearby
nonintersecting branch.

## Stage user-arranged I/O circuits for review

Derive complete group membership from schematic instances and pin/net roles, including supply
selectors, fuses, bypasses, readback and permission logic. **Coordinate proximity is not ownership.**
Keep a shared multi-unit IC with its other functions; account for it once and identify the remaining
group boundary. Use the user's existing circuit arrangement as the placement template, then align
repeated cells by their electrical roles and apply translation offsets.

When asked to place groups below the board, interpret this as XY staging and **preserve each
component's mounting face**. Check complete body/pad envelopes, not only origins, and reconcile
incident airwires. Preserve unrelated copper; **confirm whether moved pads actually have routed
connections before claiming that retained routes are unaffected**. Staging is not completed board
routing.

A KiCad review project must open the populated board from the project manager: place the `.kicad_pro`,
root `.kicad_sch`, `.kicad_pcb` and `.kicad_dru` under the same base name and directory. Read the
delivered PCB back, verify footprint and copper counts, and bind footprint paths to actual schematic
instance UUIDs. **A separate valid PCB elsewhere does not fix an empty board opened from the project.**
Preserve group membership in PCB groups where supported. **File checks do not establish live
application cross-probing or native Fusion acceptance.**

Measured on a real board: a staging pass kept the repeated input/output cells as labelled trays of
electrical groups and left the shared receiver on the board.
