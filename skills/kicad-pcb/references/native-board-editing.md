<!-- provenance: predecessor — transcribed board-neutral from the sibling
     release's kicad-pcb SKILL.md "Native board editing" and conversion rows
     (source sha16 0d854ff28a971720), 2026-11-02; see vendor/PROVENANCE.md -->

# Native board editing: the engine API's measured laws

Rows measured in real edits on the sibling project's boards, transcribed
board-independent; each keeps its re-check in place. These govern
`LoadBoard`-based edits (the scripting surface the interactive router does
not expose).

## Editing an open board

Keep `.kicad_pcb`, `.kicad_pro` and applicable `.kicad_dru` together. Snapshot
net assignments, placement and existing copper before changing a design.
Assign every new copper item to the intended existing net and layer, in KiCad
units (use `FromMM`/`ToMM`, never raw integers); check rotations and
board-side mirroring explicitly — an unmeasured mirror is the classic way a
correct-looking edit lands mirrored.

For a known-good native edit sequence:

1. `LoadBoard` the isolated native file; verify its identity and expected nets.
2. Use `PCB_TRACK`/`PCB_VIA` for explicit geometry, dimensions in KiCad units.
3. Query a via's diameter with `GetWidth(layer)`, never the no-layer overload,
   which popped a blocking assert dialog per call in the tested 10.0.6 install;
   check all relevant padstack layers.
4. Rebuild connectivity, fill zones with `ZONE_FILLER`, and save a new board.
5. Run `kicad-cli pcb drc --format json --severity-all --exit-code-violations`.
   Inspect both `violations` and `unconnected_items`. Never reuse stale pours.

## Delete, do not Remove (SWIG wrappers)

For standalone headless edits, `container.Delete(item)` removed tracks and
footprint zones from a disposable copy; the `Remove(item)` wrapper calls the
GUI-dependent `IsActionRunning()` and disrupted SWIG object typing in the
measured session. And a deleted item's Python wrapper must never be used
again: the C++ object is gone; the wrapper is a dangling typed shell. (The
project's own DRC output caps live in [verification evidence discipline]
(verification-evidence-discipline.md).)

## Rebuilding an imported zone: minimum thickness, not only spokes

When rebuilding imported zones, set their **minimum thickness** as well as
thermal spoke width and gap. A default minimum thickness **larger than the
spokes can remove the intended connections** — the connection is the thin
web the spokes represent, and a thickness floor below nothing to connect
starves it. Two more overrides to match to the source policy before
refilling: imported pads can carry local solder-mask margins that override
the board settings, and project netclass clearances override the global
minimum.

## Importing: reference names gain numeric suffixes

Imported reference names can gain numeric suffixes ("J3" arriving as "J3_1");
an explicit reference mapping is the fix, never silent renaming — downstream
netlists, the review queue and assembly data all address parts by reference.

## Mirrored rotations: measure them independently

Check asymmetric mirrored rotations (MR90, MR270) against independent
measurements. In EAGLE's transform, **rotate happens before mirroring** — a
model that reversed the order missed a real short in the measured run.
Compare inner lands independently of the outer pad shapes. And do not call
agreement between two tools using the same transform independent validation:
the same order error in both instruments still reads as consensus.

## Re-checks

- The wrapper/`Delete` law and the `GetWidth(layer)` law: any headless edit
  script in the repo (`autoroute/` tests drive `Delete`-shaped removals on
  disposable copies; the assert is `GetWidth(pcbnew.F_Cu)` in place).
- DRC after any write:
  ```bash
  kicad-cli pcb drc --format json --severity-all --exit-code-violations
  ```