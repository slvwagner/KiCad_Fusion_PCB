# KiCad_Fusion_routing

This repository is a tool for developing an electronic product. One owner works with AI agents and follows the
**EPDP**, the Electronic Product Development Process. The intended path is:

1. A written project specification is the baseline.
2. The design is held as one design record, the "ground truth". The KiCad and Fusion projects are generated
   from it, and edits made in either tool are read back into it.
3. KiCad is the reference for fabrication output and rule checks. It is open source, and its router and zone
   fill are built here from that source.
4. Agents route, repair and check. The owner decides, on the EPDP page.
5. Manufacturing goes through manufacturer profiles, JLCPCB first.
6. The end point is a unit tested on the bench.

**Much of this path is decided direction and is not built yet.** The status tables below say which part is
which; read them before relying on anything. Four rules hold everywhere: evidence by hash, not verified stays
not verified, no rule is relaxed to pass a check, and the owner decides. They are in the last section.

## The name
- **EPDP** is the process: an electronic product (electronics, firmware, mechanics) developed with AI assistance
  from a written specification to a bench-tested unit. Typed `epdp`, it means the same. It is written down in
  [`docs/product-development-process.md`](docs/product-development-process.md), a draft for the owner's decision.
- **The EPDP page** is where the owner works: specification, schematic and board views, findings, plan, cost, gates
  and a chat with the project-lead agent. Two pages are committed here, both opened with `kfr review serve`: the
  review page, and beside it the EPDP page in its second slice, at `/epdp`, for a project that has bound a
  specification. It carries the name in its title; plan, cost and chat on it are explicit empty states
  ([`docs/workbench.md`](docs/workbench.md)).
- `kfr`, the command-line tool, keeps its name. No file, command or repository has been renamed: the page's files
  and module are still called `workbench`.

## Status
Status as of 2026-11-21. Table 1 is committed on the branch that carries this file, and each row names a command
or a guide (`kfr` is the shell function from [Setup](#setup)). Table 2 is decided and in progress; nothing in it is
finished. Table 3 is planned. No dates are promised. The feature ledger in [`docs/product-spec.md`](docs/product-spec.md)
has 132 rows (35 done, 2 not verified, 27 partial, 68 missing). Last changed 2026-11-18, it lags the routing work since.

### 1. Works today
| Spec to board (the sample is `boards/blink.yaml`) | Command or guide | Limit |
|---|---|---|
| Spec to a schematic: parts resolved to stock KiCad symbols; KiCad's own netlist and ERC judge it | `kfr synth sch boards/blink.yaml --outdir <dir>` | One sheet |
| Spec to a routed two-layer board that KiCad DRC judges | `kfr route boards/blink.yaml --outdir <dir>` | One row of footprints; anything beyond is refused |
| Fabrication gate: named clauses; rule-set diff against the previous run | `kfr gate fab boards/blink.yaml --outdir <dir>` | Sample exits 6 (12 pass, 5 `not_verified`). A waiver on a hard clause is refused. Synthesized boards only |
| Board thickness from the spec (`board_thickness_mm`), no longer hardcoded; on a board it is set by a person into a new file with a record, checked against that decision, and measured in the 3D export | `python -m kicad_fusion.board_thickness set <board.kicad_pcb> 1.0 --out <new.kicad_pcb> --authorized-by NAME --date YYYY-MM-DD`, then `check`; `python -m kicad_fusion.review.thickness3d <board.kicad_pcb> --out <new dir>` | A spec that states none still builds with the engine default, reported `not_verified` (gate clause `F11_board_thickness`, exit 6). An imported board carries the importer's default whatever its source says. A record is not a signature |
| Evidence re-checked by hash; netlists compared as multisets | `kfr evidence <root> <manifest.json>`; `kfr parity <expected.xml> <actual.xml>` | |

| Bring a design in, take edits back | Command or guide | Limit |
|---|---|---|
| Fusion archive to KiCad project, each sheet's netlist proven | `kfr convert <archive.f3z> --outdir <dir> --parity` | |
| Keep-out (restrict) areas survive the Fusion and KiCad round trip | `python -m kicad_fusion.verify.keepouts <board> --against <other-board>` | Not verified: that Fusion reopens the export as intended |
| Pour fill compared copper against copper: KiCad's fill against the fill a Fusion file stores, per layer and net, after the returned design is held to the exported one. A generated pour-fill test board with its upload package. A pour is exported whichever way KiCad wrote its layers | `python -m kicad_fusion.verify.pour_fill <filled.kicad_pcb> <fusion-file>`; `python -m kicad_fusion.verify.pour_fill_fixture package boards/pour-fill-test.json <template.f3z> <new-folder>` | `package` exits 6: whether Fusion opens the bare board file, and how it fills it, is not verified until a filled file comes back. A Fusion file with no stored fill is exit 6, never an agreement on nothing |
| Read-only inspection: what a Fusion design file holds; two connectors compared pin by pin across two designs | `python -m kicad_fusion.ir.inspect_design <design.f3z>`; `python -m kicad_fusion.verify.interface_pins <designA> <REF> <designB> <REF>` | The listing judges nothing |
| Saved KiCad edits: scan, immutable capture, bounded return candidate, copper comparison | `kfr exchange scan --archive A --workspace W --out O` | `prepare` stays exit 6: acceptance in Fusion is not verified |
| Schematic-to-board identity audit; repair to a new board copy | `kfr project-links audit --board B --project P` | Repair reports `not_verified` |
| Assembled STEP export with independent read-back; Fab outlines from STEP models | `kfr step export`, `kfr step inspect`, `kfr fab-outlines` | Within the limits in [`docs/exchange.md`](docs/exchange.md) |
| One immutable ground-truth revision per accepted project; KiCad package and Fusion archive generated from it | [`docs/exchange.md`](docs/exchange.md) | Partial; see table 2 |

| The review page | Command or guide | Limit |
|---|---|---|
| Playground (a project folder that holds data only) derived from a KiCad project or a Fusion archive | `kfr review playground --root <new-playground> --project <kicad-project>` | |
| Hash-bound build, re-check and loopback serve | `kfr review refresh --root <playground>`, then `verify`, `serve` | No background workers that resume after a restart |
| 2D board, 3D, findings queue, component review, release checklist, gate subpages | [`docs/board-review.md`](docs/board-review.md) | Applying changes back to the common source (the shared ground truth) is disabled |
| EPDP page beside the review page, second slice: the bound specification row by row (superseded rows, decided marks), the decision record and the owner's later statements linked to the rows both ways, a requirement selects the parts its text names in schematic and board, 3D model status of a part from a bound model check | `python -m kicad_fusion.review.workbench bind --root <project> --specification <specification.yaml>`, then `kfr review refresh` and `kfr review serve`; open `/epdp`. [`docs/workbench.md`](docs/workbench.md) | Read-only: no decision or answer is recorded. Every standing row is `not_verified`. A link from a row to a part is a literal reading of its text, not an approved allocation. Plan, cost and chat are empty states; the gate rail is fixed text |
| 3D model fit check on top and bottom: nine checks per modelled part (file, scale, centre, outline, pads, side, seat, height, orientation), each with measured values. The STEP geometry bindings are an owned, hash-checked tool | `python -m kicad_fusion.toolchain fetch ocp_bindings` once; `python -m kicad_fusion.verify.model_fit --board <board.kicad_pcb> --root <playground> --output <report.json>` | A fit screen: it does not qualify a model against a manufacturer drawing. The bindings are one wheel for CPython 3.11 on Windows x64; on another interpreter the STEP clause is `not_verified` |
| Schematic workspace, schematic revisions, added-pad connections, 3D from a [supplied STEP assembly](docs/board-review.md#supplied-step-assembly), linked import | [`docs/schematic-review.md`](docs/schematic-review.md) and the guides in the document table | `python -m` modules, not `kfr` subcommands |

| Route a placed board | Command or guide | Limit |
|---|---|---|
| Gated routing passes, and the whole chain in one command | `kfr route-board <board> --profile <p> --work <dir>` | Completion shown on a two-layer board only: 4 opens (connections not yet routed) to 0 |
| KiCad's own router and zone fill built from pinned source, in WSL and natively on Windows; the fill equals `kicad-cli`'s | `python -m kicad_fusion.autoroute.pns build`; `python -m kicad_fusion.autoroute.native_ops fill-equivalence <board> <work>` | One-time build; hashes in `toolchain.json` |
| One-process candidate check; agrees with the gates on 28 of 28 candidates | `python -m kicad_fusion.autoroute.native_ops judge-corpus <work> <board>...` | As a pre-check in the link closer it is opt-in (`"search": {"native_precheck": true}`, Windows build only): in the end-to-end trial it gave the same board and was slower (720 s against 572 s) |
| Differential pairs routed as pairs; their lengths matched with meanders | `python -m kicad_fusion.autoroute.diffpair <board> <work> <out_board>`; `python -m kicad_fusion.autoroute.tuning <board> <work> <out_board> --max-skew-mm X` | Measured on one pair, two layers. Result is plain tracks, not an editable tuning pattern |
| Signal groups routed as bundles; diagnosis of a caged (walled-in) pin; inner-layer trial; BGA escape planner | `python -m kicad_fusion.autoroute.groups <board>`; `python -m kicad_fusion.autoroute.cage <board> <REF.PAD>` | 24 of 27 pins escaped on six layers, 3 reported. No six-layer board routed to completion |
| Route-quality measurement; board rendering to look at a route | `python -m kicad_fusion.verify.route_quality <board>` | A measurement, not yet an acceptance criterion |
| Manufacturer rule profiles as data: two, from JLCPCB's published capabilities | `python -m kicad_fusion.rules list` | The only manufacturer-profile mechanism today |

### 2. Decided, being built
| Item | State |
|---|---|
| The EPDP itself | Draft. Every MUST in the process document is a proposal until the owner accepts it. No decision is recorded yet. |
| Layer-setup templates (2, 4, 6 layers; model up to 32) | In progress; nothing committed on any branch yet. Today the import path refuses a copper stack deeper than it can carry. |
| Design record ("ground truth") architecture | Assessed and planned, **not built**. Today the ground-truth folder is a captured copy of a KiCad project, and conversions still run tool to tool. |
| Six-layer board with a ball-grid part, routed to completion | Steps 0 and 2 of [`docs/large-board-routing-plan.md`](docs/large-board-routing-plan.md) are done; the rest are open. |

### 3. Planned
| Area | Planned | Today |
|---|---|---|
| Project specification | A hashed, owner-approved baseline with a requirement tree | "Spec" in the code means the parts-and-nets input, `boards/*.yaml` |
| Gates, records, release | Process gates, gate and change records, one revision identity, an immutable release | Release gates exist as doctrine only (procedures under `skills/`), with no tracking |
| Profiles | Market (CE first), discipline, product type, manufacturer, build stage | `rule_profiles.json` only. Nothing for firmware or mechanics |
| Full EPDP page | Specification tree, coverage, gate status, plan, cost, owner queue | The review page, and the EPDP page's second slice (table 1) |
| Cost and plan | Cost roll-up, supplier offers, task plan with Gantt | Draft BOM and placement-file code with no command; the event log |
| Bench end point | Bring-up procedure, verification test plan and record | Nothing |
| Placement and assembly checks | Support parts at their pins, repeated circuits, fiducials, orientation marks | Doctrine for repeated circuits; no tool |
| Routing | Patch record and replay, quality as an acceptance criterion, plane generation | Missing in the ledger |
| Round trip | Two-way Fusion editing; apply to the common source from the page | Return candidates stay exit 6 |

## Setup
Needs Python 3.11 or newer and KiCad 10.0.6. No path is hardcoded anywhere. Work from the repository root (Git Bash shown):

```bash
export KFR_KICAD_ROOT='<root-of-a-KiCad-install>'
export PYTHONPATH=src
kfr() { PYTHONPATH=src python -m kicad_fusion.cli "$@"; }
python -m kicad_fusion.toolchain fetch ocp_bindings   # once, for STEP read-back and the 3D model check: the OpenCascade bindings (about 46 MB)
python -m kicad_fusion.toolchain fetch     # from here down, only for routing a placed board: fetch every owned external tool
python -m kicad_fusion.toolchain verify    # re-check the fetched tools' sha256 (native builds are re-hashed when used)
python -m kicad_fusion.autoroute.pns build [--distro Ubuntu-24.04]         # optional, once: KiCad's own router in WSL, from pinned source
python -m kicad_fusion.autoroute.pns_windows all [--root DIR] [--jobs N]   # optional, once: native Windows; Visual Studio with C++
```

In PowerShell: `$env:KFR_KICAD_ROOT='<root-of-a-KiCad-install>'`, `$env:PYTHONPATH='src'` and
`function kfr { python -m kicad_fusion.cli @args }`. `kfr` is not an installed command: the function is what makes
`kfr ...` work. `kfr --help` lists every subcommand; where another document shows one that is not listed, the help
is right. Optional overrides: `KFR_KICAD_CLI`, `KFR_KICAD_PYTHON`, `KFR_KICAD_SYMBOLS`, `KFR_KICAD_FOOTPRINTS`
(`src/kicad_fusion/env.py`). KiCad 10.0.6 is pinned: the engine that writes an artifact is the one that judges it.

The first Windows dependency build took 73 min and 9.8 GB ([`docs/findings.md`](docs/findings.md)); set
`KFR_NATIVE_ROOT` to a drive with room. `KFR_PNS_BACKEND=wsl|windows` chooses the router. Unset, the Windows build
is used when `KFR_NATIVE_ROOT` is set and the build is recorded in `toolchain.json`; otherwise WSL. No silent fallback.

## Daily commands
### From a spec to a gated board
The first five lines are also the first run: they work as written once `<scratch-dir>` is a directory outside the repository.
```bash
kfr env                                                 # which KiCad is in use, and its version; --json for a machine-readable form
kfr resolve   boards/blink.yaml --out <scratch-dir>/resolve.json   # parts to symbols; without --out it writes beside the spec
kfr synth sch boards/blink.yaml --outdir <scratch-dir>  # one-sheet schematic, judged by KiCad's netlist and ERC; exit 0
kfr route     boards/blink.yaml --outdir <scratch-dir>  # two-layer board, judged by KiCad DRC; exit 0
kfr gate fab  boards/blink.yaml --outdir <scratch-dir>  # exits 6 (12 pass, 5 not verified): the correct result. Options: --waivers FILE, --registry FILE
kfr evidence <root> <manifest.json>                     # re-check a manifest's hashes, for example the gate's fabrication_manifest.json
kfr parity <expected.xml> <actual.xml> [--no-components] [--limit N]   # netlists as multisets
```

### Bring a design in, take edits back, export 3D, inspect
```bash
kfr convert <archive.f3z> --outdir <dir> [--name NAME] [--parity] [--schematic-only]
python -m kicad_fusion.verify.keepouts <board> [--against <other-board>] [--offset-mm DX DY]   # a board may be KiCad or native Fusion
python -m kicad_fusion.autoroute.boards dedupe-rule-areas <board> <out>   # removes exact duplicates only
python -m kicad_fusion.verify.pour_fill <filled.kicad_pcb> <fusion .f3z|.fbrd|.brd> [--export-report R | --frame-mm DX DY] \n    [--features F] [--exported <the file given to Fusion>] [--json O] [--markdown O]   # read-only; 6 when the Fusion file stores no fill
python -m kicad_fusion.verify.pour_fill_fixture package boards/pour-fill-test.json <template.f3z> <new-folder> [--evidence <file Fusion saved> ...]
python -m kicad_fusion.verify.pour_fill_fixture forms <file Fusion saved> ...   # which saved forms hold a stored fill; also: board, import-compare
kfr exchange scan|capture|prepare|verify-copper ...   # saved KiCad edits; arguments in docs/exchange.md
kfr project-links audit --board B --project P         # or: repair --board B --project P --netlist N --out O
kfr fusion-pack <archive.f3z> [--board XML] [--schematic XML] [-o OUT]    # unverified, by its own help
kfr step export --board B --expected E --expected-version V [--origin X Y] --out O
kfr step inspect --step S --expected E --out O
kfr fab-outlines --board B --models step-models.json [--models-dir D] [--output R] [--apply]   # plan only without --apply
python -m kicad_fusion.ir.inspect_design <design.f3z> [--parts] [--nets] [--restricts] [--all] [--out O]   # from here down: read-only inspection
python -m kicad_fusion.verify.interface_pins <designA> <REF> <designB> <REF> [--rule {straight,reversed,both}]   # two connectors, pin by pin
python -m kicad_fusion.verify.keepout_history <project-root> [--archives] [--changes-only]   # where the keep-outs changed
python -m kicad_fusion.document_page <draft.md> <draft.html>                 # a Markdown draft as one page
node tests/browser/shot_page.mjs <page.html-or-url> <out-dir> 1920x1080      # screenshots at given sizes
node tests/browser/screen_geometry.mjs                                       # the monitor, read from the operating system
```

### Open the review page
```bash
kfr review playground --root <new-playground> [--project <kicad-project>] [--fusion <archive.f3z>] [--strip-copper] [--no-publish] [--no-3d]
kfr review refresh --root <playground> [--source FILE] [--prepare-only]   # build and publish
kfr review verify  --root <playground>                                    # re-check every pinned hash
kfr review serve   --root <playground> [--port PORT] [--mode {board,review}]   # needs KFR_KICAD_ROOT for the native-project button
kfr review status  --root <playground>
kfr review board3d --root <playground> [--board B] [--model-map M]
python -m kicad_fusion.review.workbench bind --root <project> --specification <specification.yaml> [--decision-sheet S] [--decisions D] \n    [--statements T] [--model-map M] [--model-check <model-fit.json>]   # opt in to the EPDP page; then refresh, serve, open /epdp
node tests/browser/probe_workbench.mjs http://127.0.0.1:<port>/epdp <screenshot-folder>   # the EPDP page at four window sizes, both board sides
python -m kicad_fusion.verify.model_fit --board <board.kicad_pcb> --root <playground> [--model-map M] [--stated-thickness LABEL=MM] \n    [--height-limit-top-mm MM] [--height-limit-bottom-mm MM] [--set NAME=VALUE] --output <report.json>   # read-only; 0 all pass, 5 a mismatch, 6 a check not run
node tests/browser/shot_review_sides.mjs <served-url> <out-dir>          # top and bottom, 2D and 3D: four images; exit 5 when two are identical
```

### Set the rules, then route a placed board
Design rules are changed only by a person. A rule profile is applied with a name and a date, and never lowers a stricter rule.
```bash
python -m kicad_fusion.rules list          # high_bga, low_cost
python -m kicad_fusion.rules apply <project.kicad_pro> high_bga --authorized-by NAME --date YYYY-MM-DD
python -m kicad_fusion.rules check <project.kicad_pro>                     # exit 6 while a value is unconfirmed
```

A board's thickness is a board constraint and is set the same way: by a person, into a new board file, with a
record beside it. A spec states it as `board_thickness_mm`. The value is a plain decimal in millimetres inside an
accepted range of 0.1 to 10 mm (a guard against a slipped key, not a fabrication rule; `--min-mm` / `--max-mm`, or
`board_thickness_range_mm: [low, high]` in a spec, state another), and `--date` is a real calendar date; anything
else is exit 2 and nothing is written. `set` scales nothing: a detailed stackup that sums to another total is
refused (exit 5) until a `--dielectric-plan` says which dielectric layers change. `check` passes only for a
decision: a record that names a person and a date and is bound to exactly these board bytes. Later work on the
board moves its hash, which is exit 5 until a person binds the record again; `bind` refuses when the thickness changed.
```bash
python -m kicad_fusion.board_thickness show <board.kicad_pcb>              # what the file declares
python -m kicad_fusion.board_thickness source <board.brd>                  # what a source document states
python -m kicad_fusion.board_thickness set <board.kicad_pcb> 1.0 --out <new.kicad_pcb>     --authorized-by NAME --date YYYY-MM-DD [--dielectric-plan plan.json] [--min-mm MM] [--max-mm MM]
python -m kicad_fusion.board_thickness check <new.kicad_pcb>               # 0 decided and bound, 5 differs or other bytes, 6 no decision
python -m kicad_fusion.board_thickness bind <new.kicad_pcb> --authorized-by NAME --date YYYY-MM-DD
python -m kicad_fusion.review.thickness3d <board.kicad_pcb> --out <new dir> [--compare <other.kicad_pcb>]   # 5 when a board states two thicknesses
```

Route. Every pass is gated: opens fall or stay, no new non-silkscreen DRC object, no net's copper splits. A pass
never writes its input, and takes `--publish-root <playground>` to republish the review when it writes a board.
```bash
kfr route-board <board> --profile <profile.json> --work <dir>              # the whole chain
kfr autoroute <board> --profile <p> --work <dir> --out <board>             # one general-router pass
kfr stitch-islands <board> [--net NET] --work <dir> --out <board>          # contact vias for cut-off pour islands
kfr close-links <board> --profile <p> --work <dir> --out <board> [--max-seconds N]   # short-link closer
kfr pns-links <board> --profile <p> --work <dir> --out <board>             # KiCad's router, link by link
kfr pns-ripup <board> --net <net> --profile <p> --work <dir> --out <board> [--max-blockers N]   # rip one blocker
kfr pns-shorten <board> --profile <p> --work <dir> --out <board> [--net NET]   # re-route detours; --net is repeatable
kfr remove-loops <board> --work <dir> --out <board>                        # delete redundant loop branches
kfr silk-clear <board> --work <dir> --out <board>                          # clear silkscreen warnings, rules untouched
python -m kicad_fusion.autoroute.diffpair <board> <work> <out_board> [--net NAME]
python -m kicad_fusion.autoroute.tuning <board> <work> <out_board> --max-skew-mm X [--net NAME] [--max-coupled-span-mm Y]
python -m kicad_fusion.autoroute.bundle <board> <profile.json> <work> <out_board>    # groups as parallel bundles
python -m kicad_fusion.autoroute.native_ops fill <board> <out_dir>         # native zone fill
```

The routing profile (JSON) carries preferences, never board rules: power nets and width, ground nets, the pass
schedule, and `autoroute_settings` with layer directions `top` and `bottom`. These keys change `route-board`:

| Profile key | Effect |
|---|---|
| `"bundle": false` | Turns off routing [signal groups as bundles](skills/kicad-pcb/references/signal-group-bundles.md) first |
| `"diff_pairs": {"nets": [...]}` | Routes these pairs first and protects them from every later pass, as `"protected_nets": [...]` does for copper already on the board |
| `"length_match": {"max_skew_mm": X}` | Matches pair lengths last. Exit 5 when a pair is not routed as a pair or not matched, 6 when a length is unconfirmed |

Diagnose, look and measure. Look before you judge: [see the route](skills/kicad-pcb/references/see-the-route.md).
```bash
python -m kicad_fusion.autoroute.groups <board> [profile.json] [--through-series]   # signal groups (takes no --help)
python -m kicad_fusion.autoroute.cage <board> <REF.PAD> [--radius MM] [--out report.json]   # is a pin walled in?
python -m kicad_fusion.autoroute.pns inner-trial <board> <work> <layer> [net]       # can the router use that layer?
python -m kicad_fusion.autoroute.escape_slots --source <board> --config <cfg.json> --output <report> [--apply]
python -m kicad_fusion.autoroute.check_timing <board> <work> [--repeat N]           # where a candidate check spends time
python -m kicad_fusion.review.snapshot <board.kicad_pcb> <out.svg> both && node tests/browser/svg_to_png.mjs <out.svg> <out.png>
python -m kicad_fusion.verify.route_quality <board> [<board> ...]
```

### Test and keep house
```bash
PYTHONPATH=src python -m unittest discover -s tests   # default suite, no KiCad needed; KFR_BROWSER_TESTS opts in to the browser tests
KFR_KICAD_ROOT='<root-of-a-KiCad-install>' PYTHONPATH=src python -m unittest discover -s tests   # plus corpus and KiCad tests
KFR_PARITY_CORPUS='<dir with netlist-*.xml>' PYTHONPATH=src python -m unittest tests.test_parity   # the netlist judge at real scale
python -m kicad_fusion.project_data audit|archive|retire --root <project>   # external projects hold data only
python -m kicad_fusion.ledger --check      # exit 5 when the feature tables are stale; without --check it rewrites them
python tools/inventory.py <directory> [--check]   # index scripts by docstring into TOOLS.md
python tools/eventlog.py status            # the local engineering event log
```

## Where things live
```
src/kicad_fusion/
  ir/  libs/        format readers and writers, the ground-truth revision; spec part to KiCad symbol
  synth/  emit/     spec to schematic and the one-row board; design objects written out as KiCad files
  verify/  fab/     KiCad's own tools as judge (parity, ERC, keep-outs, route quality); the fabrication gate
  autoroute/        routing a placed board: general-router bridge, KiCad's own router, pairs, tuning, bundles, escapes
  review/  roundtrip/  procurement/   the review page; saved-edit exchange; draft BOM and placement-file code, no command yet
native/             C++ sources of the router adapter and the native operations
boards/  checks/    the sample spec and its part-number map, the pour-fill test description; registry.yaml, 35 failure modes with detectors
skills/             the doctrine: board-independent procedures. Read it before planning
tools/  tests/      script index generator and event log; unit tests, browser tests under tests/browser/
vendor/  toolchain.json   frozen predecessor code, hash-bound by PROVENANCE.md; the owned external tools with sha256
```

Only `emit/legacy_sch.py` may reach `vendor/`; it is the sanctioned adapter for `kfr convert`. No other module in
`src/` imports from `vendor/`. `vendor/PROVENANCE.md` is the one file permitted to name where code came from. Nothing
else names a board, a product or another checkout: two tests enforce that, for `src/` and for the doctrine and this file.

## Which document for what
| Read | For |
|---|---|
| [`AGENTS.md`](AGENTS.md), [`skills/README.md`](skills/README.md) | The working agreement: read it first. The doctrine: which skill is for what; read it before planning. |
| [`docs/product-development-process.md`](docs/product-development-process.md), [`docs/review-process.md`](docs/review-process.md), [`docs/process-research.md`](docs/process-research.md) | The EPDP as a draft: gates, specification tree, profiles, bench end point, page requirements, open decisions; Appendix A maps it to what exists. The earlier, electronics-only draft, kept for its gap analysis. The research behind both: research, not rules. |
| [`docs/product-spec.md`](docs/product-spec.md), [`docs/plan.md`](docs/plan.md), [`docs/large-board-routing-plan.md`](docs/large-board-routing-plan.md) | The specification of this tool, with the feature tables generated from the ledger; the roadmap and the reasoning behind the architecture; the plan for a six-layer board and which steps are done. |
| [`docs/findings.md`](docs/findings.md) | Verified facts and measurements, each with the command that re-checks it. Read before re-deriving anything. |
| [`docs/board-review.md`](docs/board-review.md), [`docs/schematic-review.md`](docs/schematic-review.md), [`docs/schematic-revisions.md`](docs/schematic-revisions.md), [`docs/pad-connections.md`](docs/pad-connections.md), [`docs/workbench.md`](docs/workbench.md) | The review page: board, 3D, findings, schematic workspace; declared electrical changes applied to a fresh project copy. The EPDP page: how to bind and open it, what is real, what is empty, what is not built. |
| [`docs/exchange.md`](docs/exchange.md), [`docs/common-source-workflow.md`](docs/common-source-workflow.md), [`docs/data-only-projects.md`](docs/data-only-projects.md) | Saved-edit exchange, the ground-truth revision, the return path and what is not verified; external projects as data only, and linked import. |
| [`docs/inspect-tools.md`](docs/inspect-tools.md); `TOOLS.md` in `tools/`, `docs/` and seven of the `src/kicad_fusion/` packages | The read-only inspection commands, one example each. The generated index of every script, with a status inferred from its docstring. |

## Rules that are not negotiable
| Code | Meaning |
|---|---|
| `0` | everything in scope passed |
| `5` | findings present: a violation or a mismatch, not a crash |
| `6` | a clause could not be verified and has not been waived |
| `2` | tooling failure: bad input, missing KiCad, a hash that moved |

- **Exit codes are the interface.** `5` and `6` are never folded into `0`.
- **Never relax a rule to pass a check.** No clearance, hole size, netclass or DRC severity. The gate diffs the rule set.
- **Never satisfy a clause by editing the clause.** A waiver needs a reason, an `authorized_by` and a date, from a person.
- **Not verified stays `not_verified`.** A clause that cannot be checked is exit 6, not a pass.
- **Evidence by hash.** Reports name the sha256 of each input. Compare hashes, never timestamps; multisets, not totals.
- **The judge is KiCad, not this code.** KiCad reads the output back and judges it; this code agreeing with itself proves nothing.
- **All code lives here.** Data projects hold data only, and nothing depends on another checkout: no path, tool or import.
- **Agents propose, the owner decides.** Commits only on request; a commit is not a push, and each is separately authorized.
