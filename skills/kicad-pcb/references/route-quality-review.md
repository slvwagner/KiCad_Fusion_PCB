# Review incoming Fusion files and routing quality

Use these read-only helpers before a new Fusion exchange or after moving circuit groups: what arrived
in an exchange, what a route-quality comparison can and cannot tell you, and how to keep the
installed copy of this skill current. They use Python's standard library and do not open CAD
applications, extract files beside the originals, change copper, or establish DRC equivalence.
Board-independent.

The helpers are named `<skill>/scripts/…` rather than carried here: the method is the doctrine, a
tool is one implementation of it. Substitute whatever copy the project supplies — and check that
copy before trusting it, as the last section says.

## Identify what arrived

```powershell
python <skill>/scripts/inspect_fusion_inputs.py <incoming-dir> --manifest <manifest.json> --output <review>/fusion-inputs.json
```

The optional manifest supplies recorded input/output SHA-256 hashes. The output lists actual nested
document types and identities, counts, and saved airwire records. It recognizes a renamed copy by
bytes. **It does not select a design or prove that two documents match.** Choose the intended
revision from the contents, identities and context; timestamps and `to fusion` prefixes are clues,
not authority. **Inspect only the relevant locations supplied by the project or the user.**

A lone FSCH cannot replace a PCB return. It can still support schematic checks and comparison with
the previous board, **explicitly identified as that comparison**. Ask for the missing FBRD or the
complete electronics F3Z while continuing independent work. **Do not replay older generated routes
over unknown manual PCB changes.**

Measured on a real board: a Fusion return exposed half-width growth of non-electrical library
polygons on symbols and courtyards. **Compare physical regions across a round trip, not merely
vertex lists or pin mappings.** A rectilinear copper-pour conversion does not automatically cover
library graphics or diagonal polygons. **Keep unsupported conversions explicit and reconcile caches
before publishing.**

## Review full routing paths

```powershell
python <skill>/scripts/review_route_quality.py <before.brd> <after.brd> --net <name> --net <name> --output <review>/routing-comparison.json
```

Use compatible EAGLE XML boards, preserving the originals. The tool reports total explicit length,
segment/via counts and same-width authored chains ending at branches, vias or width changes. A
heuristic flags chains exceeding both 1.5 times the obstacle-free straight/45-degree bound and 2 mm
of excess. **It is a review filter, not an electrical design rule or proof that a shorter route is
legal.**

**The graph uses authored wire vertices.** It does not model pad surfaces, unsplit interior contacts,
zones, all layer transitions, stack impedance or delay. **Do not infer opens, new electrical
connections, impedance, or matched endpoint lengths from it.** A multi-terminal net's total includes
branches. Arc lengths are counted, but arcs are excluded from the straight-route detour heuristic.

Review each affected circuit against the retained design and the screenshot: look for old anchor
detours, repeated tiny bends, near-parallel duplicate legs, extra transitions and displaced
terminations/bypasses. **Check complete branch paths rather than polishing one segment at a time.**
**Share a suitable exact junction where three terminals join.** For coupled pairs and current
sensing, **verify the electrical constraints before changing geometry**; shortest alone is not the
acceptance criterion.

**Any proposed repair still requires legal widths/clearances, exact endpoints, source/netlist and
library checks, fresh native pours/DRC and before/after views.** **Retain accepted exceptions with
their reason.** Measured on a real board: a signal path stays flagged because local obstacles block
a direct shortcut; **the tool must not silently erase that constraint to get zero flags.**

## Keep the installed skill current

The skill is maintained in this repository under `skills/kicad-pcb`; discovery may use an installed
copy outside it instead. When asked to update the skill, **compare both copies first, preserve
unrelated local changes, validate the maintained version, synchronize the intended files and verify
matching bytes.** **A repository-only lesson is not automatically installed.**
