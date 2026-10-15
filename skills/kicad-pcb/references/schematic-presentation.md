# Schematic text, flags and passive groups

How to present schematic text, signal flags and grouped passive parts: rotation, justification and
anchors; flag placement and symbol collisions; drawing electrically parallel parts so they look
parallel; and what a native-output preview must check. Apply these as presentation choices while
**preserving electrical connections, values and physical PCB geometry.** Board-independent.

Found here: preferences recorded during a review of a crowded controller page; do not substitute
another variant, publisher or output filename for the reviewed one, and apply the native-format
checks below only where the active tool actually implements them.

## Text orientation and anchors

Use 90-degree counterclockwise text where vertical space makes it more readable than a horizontal
label. **Centered text and a centered anchor are allowed and preferred** for those arrangements when
they help. **Choose the rotation, justification and anchor explicitly; they are separate
properties.**

Rotate about the chosen anchor rather than compensating with arbitrary offsets. Keep component
reference and value distinct and legible. Preserve the existing Names/Values/documentation layers.
Use the editor's native text properties so the choice survives save/reopen and export, including
separated instance text.

**A centered text anchor does not relocate an electrical connection.** Signal flags must remain
attached at their electrical tip/connection point, even when their text or graphic is centered.
Confirm the visible counterclockwise direction after CAD-to-screen coordinate conversion.

## Flag placement and symbol collisions

Treat the user's blue start/end arrows as requests to move the flags into the indicated free space. In
the reviewed example, two status flags moved out of the crowded MCU/power area, taking a 90-degree
counterclockwise orientation along clear vertical stubs. **Keep the net names and sheet references
attached to the same signals**; redraw the actual wires to reach the new anchors.

**Reserve the full flag outline, text and destination-sheet suffixes.** Also reserve the full
power-symbol arrow or ground triangle and its text, not only the electrical terminal. A yellow
collision mark identifies a wire/power-symbol collision: **shift the symbol or reroute the wire to
clear the entire graphic.**

Keep flags, supply names, component names/values and pin labels away from unrelated wires, symbol
bodies and other annotations. **Allow only the intended wire-to-terminal contact.** A wire crossing
through a supply arrow can mislead a reader even when an electrical netlist checker reports no short.
**Prefer moving annotations and simplifying a wire path to shrinking text until it is unreadable.**

## Show the actual circuit arrangement

**Components are electrically parallel only when they connect across the same two nets.** Draw those
parts side by side, with aligned terminals and two shared, straight wire rails. Use explicit junctions
at branches and a nearby rail/circuit caption. This applies to resistor or capacitor banks; preserve
polarity and individual pin assignments where relevant.

**Read the connections before rearranging a group. Components sharing only one node are not
necessarily parallel.** Draw a voltage divider as an understandable series chain with a clear midpoint
branch to the sensing pin, avoiding a rectangular wire detour that makes the pair look like parallel
branches.

Found here: a verified divider and capacitor bank, by node pair:

| Component | First node | Second node | Preferred presentation |
| --- | --- | --- | --- |
| upper divider resistor | supply rail | divider midpoint | upper element of the series chain |
| lower divider resistor | divider midpoint | ground | lower element of the series chain |
| parallel capacitors | supply rail | ground | parallel bank on shared rails |

Draw supply rail -> upper resistor -> midpoint -> lower resistor -> ground as a vertical chain, with
the midpoint branching to the sensing pin. **Do not copy a hand-drawn parallel connection for the two
divider resistors**: that would change the circuit. The intended improvement is a clearer drawing of
the existing divider.

The schematic generator already carries capacitor-bank grouping — a page-level bank type and shared
ground groups, with a compact bank helper in the page build. Reuse that convention for actual parallel
parts; **component alignment alone does not prove a shared rail.**

## Check native output and preview

Inspect both the complete page and detailed crops of crowded areas after moving flags or changing
text. Verify complete bounding boxes, rotation, centering and anchors, not just wire/pin contact.
Confirm the schematic netlist is unchanged, with valid cross-sheet destinations and physical wires for
local connections. **A clean electrical geometry audit is not a text/graphic collision check.**

Implemented and verified on a real board:

- The preview tool rotates an entire flag about its electrical tip, honors separated instance-text
  rotation, and implements true centered text.
- The schematic exporter distinguishes explicit center from the implicit bottom-left default, and the
  wrapper that emits a crowded page honors explicit field rotation.
- The two divider resistors form a vertical series divider. The two status flags use separate downward
  flags (native R270, a 90-degree CCW turn from their former R180 orientation); readable text remains
  90 degrees CCW.
- The revised area was checked in both source and native KiCad PDFs; every sheet netlist and the root
  netlist match. Native Fusion XML/archive readback preserves the attributes. **Live Fusion import
  remains a separate, unverified step.**

Found here: a missing-green-wires defect was a display-profile error — the schematic Nets layer 91 was
marked hidden/inactive even though its wires still existed. **Keep schematic Nets 91 and Busses 92
visible and active.** Board and standalone library display profiles are separate. A source preview
must reject hidden connectivity layers rather than silently drawing wires the target application will
hide. A focused presentation-regression suite covers these.
