# Product specification — draft

**Status:** draft for the owner's decision, 2026-11-03. Every MUST / NICE-TO-HAVE
below is a *proposal*; a line becomes binding when the owner accepts it, and the
acceptance is recorded in the change log at the end of this file.

This file says **what the finished product is and how we will know it is
finished**. `plan.md` says how it is built and in what order; `findings.md` says
what has been measured. Where those disagree with this file, this file is the
one to fix — by the owner, not by the agent doing the work.

## 1. The product in one paragraph

An agent-operated toolchain, `kfr`, that works **alongside a human designer** on
an electronics design kept as **one revisioned common source** with matching
Fusion and KiCad projections. The designer edits in Fusion or KiCad; the agent
takes each saved return in against its exact parent, merges it without losing
anything the designer or reviewer did, repairs and routes what is open, re-runs
every check, and publishes a new numbered snapshot with a browser **review** in
which the human makes every decision that is a human's to make. When the design
is done, the same machinery carries it through the release gates to a
**manufacturing release package** a fabricator can build from.

KiCad 10 is the working format and the judge. The product's distinguishing
property is honesty: every claim is bound to the bytes it was made about, every
check that could not be run says `not_verified`, and no rule is ever relaxed to
make a check pass.

This framing is taken from how the predecessor work is actually used, as of
2026-11-03: dozens of numbered snapshot cycles on six-layer boards with hundreds
of parts and a ball-grid processor, the designer routing in Fusion and the agent
merging, verifying, repairing and reviewing. Fully autonomous spec-to-board is a
capability of the product, not its centre.

## 2. Who uses it

| Role | Does | Never does |
|---|---|---|
| **Owner / designer** (human) | writes or supplies the design, decides trade-offs, grants waivers, approves ordering | — |
| **Agent** (operator) | runs `kfr`, places, routes, repairs, prepares candidates and reviews | waive, relax a rule, edit a gate, approve an order |
| **Reviewer** (human, may be the owner) | inspects the review page and the native project, records decisions | — |
| **Fabricator / assembler** (external) | consumes the release package | — |

## 3. End-to-end workflows

The product is finished when each MUST workflow runs end to end on a project it
has never seen, from this checkout, with the external project holding data only.

| ID | Workflow | Priority |
|---|---|---|
| W1 | **Snapshot cycle.** Take in a saved Fusion or KiCad return against its exact parent; preserve the original; map every edit or block the whole transaction with an explicit reconciliation list; regenerate checks; publish a new numbered snapshot with matching Fusion archive, portable KiCad project, 3D and review, carrying every reviewer decision forward. | MUST |
| W2 | **Review and decide.** Serve a hash-bound review page of any snapshot; the human inspects board, schematic, 3D, findings and downloads, assigns work to the agent or themself, ignores with a reason, fills the checklist; decisions survive restarts and successor snapshots. | MUST |
| W3 | **Bounded agent work between returns.** On an assigned finding or open connection: diagnose, route, repair, shorten, stitch — each as an isolated candidate accepted only by refill + DRC + terminal-group retention, then published as a snapshot. | MUST |
| W4 | **Release.** Carry a snapshot through gates G0–G6 to an immutable, identified release package; ordering stays a human act. | MUST |
| W5 | **Spec → board.** Synthesise schematic and board from a written spec naming parts by MPN. | NICE beyond the vertical slice |
| W6 | **Commercial package.** Cost, shopping and quotation workbooks and supplier-format uploads from a frozen release. | *owner to decide* (§8) |

## 4. Product-wide invariants (all MUST, non-negotiable)

These are properties of every feature, not features. A feature that violates one
is not done, whatever else it does.

| ID | Invariant | How it is checked |
|---|---|---|
| I1 | Exit codes `0` pass / `5` findings / `6` not_verified / `2` tooling failure; 5 and 6 never become 0. | CLI tests per subcommand |
| I2 | No rule is relaxed to make a check pass — clearance, width, hole, netclass, DRC severity, board constraint. | gate rule-set diff against the previous run |
| I3 | A clause that cannot be checked is `not_verified`; only a human waiver with reason, `authorized_by` and date clears it. | gate refuses agent waivers and waivers on hard clauses |
| I4 | Every report names the sha256 of each input; consumers re-check before trusting; hashes, never timestamps. | evidence re-verification before and after each check |
| I5 | KiCad is the oracle: correctness is KiCad's own netlist / ERC / DRC agreeing with intent, never our reader agreeing with our writer. | oracle tests |
| I6 | Connectivity is compared as multisets; a lost connection is a regression even when the open count improves. | partition-superset regression check |
| I7 | External projects hold data only; all tooling runs from this checkout; no sibling-checkout dependency. | data-only audit |
| I8 | Owned toolchain: every external binary has an upstream URL and sha256, verified before use. | `kfr toolchain verify` |
| I9 | One pinned KiCad version, recorded in every manifest. | manifest field |
| I10 | Deterministic: same input and seed give byte-identical output. | determinism tests |
| I11 | Generic: no board, product, path or recorded hash in `src/` or the doctrine. | `test_no_literals`, `test_doctrine_generic` |
| I12 | Ordering and release approval are human acts recorded against exact bytes; no script grants them. | release record has no automatic approval path |

## 5. Feature catalog

**Priority.** *MUST*: a release of the product is not possible without it — W1 or
W2 cannot run end to end on a new project, or a release could look finished while
its bytes are wrong. *NICE*: saves human time or widens scope; a person can do it
by hand without risking the release's honesty.

**Status** (as of 2026-11-03, from the code and the docs, not from memory):
**Done**: works and is verified by KiCad or a browser test. **NV**: works, but the
tool itself reports `not_verified`. **Partial**: works in a stated narrow scope.
**Missing**: not built here. Where sibling work exists that could be ported, the
Port column says how much: *many* (>10 working scripts), *some* (3–10), *few*,
or *rejected* (the approach was tried and given up, with the reason in the
catalog).

### 5.1 Intake and conversion

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| IN-1 | intake a KiCad project read-only, keep the original immutable, and record a hash per file | MUST | Done (`review playground`, `exchange scan/capture`) | — |
| IN-2 | convert a Fusion archive to a KiCad project and prove every sheet's netlist against the source | MUST | Done (`convert`) | some |
| IN-3 | map the Fusion layer stack to KiCad by stable layer ID, keeping display names | MUST | Partial | few; the analysis-format normalisation was *rejected* — it loses native data |
| IN-4 | check after import for the known losses: unmapped layers, dropped plated slots, mangled references, rules reset to defaults | MUST | Partial | some |
| IN-5 | remap references after re-annotation by package, value and ordered pad-net roles | MUST | Missing | some |
| IN-6 | audit and repair schematic ↔ board hierarchical identity | MUST | Audit Done; repair NV | — |
| IN-7 | derive a data-only playground, optionally with copper stripped, for routing trials | NICE | Done | — |
| IN-8 | read EAGLE board/schematic directly | NICE | Partial (via vendored driver) | — |

### 5.2 Schematic

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| SC-1 | resolve spec parts to stock library symbols and footprints, reporting every rejected candidate, never guessing between ties | MUST | Done (`resolve`) | — |
| SC-2 | synthesise a one-sheet schematic that KiCad's netlister and ERC accept | NICE | Done (acceptance slice) | — |
| SC-3 | synthesise multi-sheet hierarchy for >100 nets | NICE | Missing | — |
| SC-4 | check the schematic electrical grid, power-symbol labels and title blocks | MUST | Missing | some |
| SC-5 | apply ERC intent (no-connects, flags) only from a reviewed, hash-bound source — never infer it from a failing ERC | MUST | Missing | few |
| SC-6 | flag auto-generated net names as findings | NICE | Missing | few |

### 5.3 Components, BOM and sourcing

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| CO-1 | hold a component contract per reference: circuit limits (voltage, power vs. ambient, tolerance, effective capacitance at bias) kept separate from part ratings, plus exact manufacturer part identity | MUST | Missing | some |
| CO-2 | reconcile BOM ↔ schematic ↔ board ↔ order plan by reference, including DNP and bare-board features, as multisets | MUST | Partial (PnP rows = placed refs in the gate) | some |
| CO-3 | consolidate parts only where identities are truly interchangeable; never silently substitute | MUST | Missing | some |
| CO-4 | map BOM lines to a supplier catalogue with stock evidence, recording the check date | NICE | Missing | some |
| CO-5 | produce cost, shopping and quotation workbooks that preserve user-edited sheets | NICE | Partial (`procurement/`, draft only) | some |

### 5.4 Placement

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| PL-1 | keep decoupling and support parts local to the pins they serve, under a declared package policy | MUST | Missing | some |
| PL-2 | place repeated circuits by matching roles, not references, and pair the placement with a scoped routing trial | NICE | Missing (doctrine exists) | few |
| PL-3 | move a functional cell — part, its support parts, its vias and fanout copper — as one unit | NICE | Missing | few |
| PL-4 | report crowding and body/land clearance as advisory findings | MUST | Missing | few |
| PL-5 | search placement with a constraint solver | NICE | Missing | few |
| PL-6 | place footprints for synthesised boards beyond one row | NICE | Missing | — |

### 5.5 Routing and repair

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| RO-1 | run an external autorouter under a gate that accepts a pass only if KiCad DRC and connectivity both improve and no terminal group is split | MUST | Done (`autoroute`, two-layer) | — |
| RO-2 | close the last open links with KiCad's own push-and-shove router | MUST | Done, WSL-only (`pns-links`) | — |
| RO-3 | run on Windows without WSL, or state the WSL requirement as a checked precondition | MUST | Partial | — |
| RO-4 | shorten detours and remove redundant loops, measured before and after | MUST | Done (`pns-shorten`, `remove-loops`) | few |
| RO-5 | diagnose a caged or stranded terminal: name the copper that encloses it and whether moving it opens a corridor | MUST | Missing | many |
| RO-6 | plan escape for BGA / fine-pitch packages (slot assignment, via-in-pad policy) and verify every ball's escape is retained across returns | Retention MUST; planning NICE | Missing (doctrine exists) | many |
| RO-7 | do bounded routing and repair (W3) on 4- and 6-layer boards; autonomous complete routing at that scale is v2.0 | MUST (bounded) | Missing beyond two layers | some |
| RO-8 | record and replay a routing patch as a hash-bound delta | NICE | Missing | few |
| RO-9 | report route quality (length, bends, vias, detours, combs, loose ends) as an acceptance criterion separate from DRC, with board-specific budgets | MUST | Partial (`verify/route_quality.py`) | some |
| RO-10 | integrate route-quality acceptance into the routing campaign automatically, never adopting a shortened candidate without refill and retention checks | MUST | Missing | some |
| RO-11 | KiCad's native path optimiser as a candidate generator (merge segments, keep topology; never longer) | NICE | Missing here; qualified on six controls in a sibling | few |
| RO-12 | shove-aware drag of tracks and vias, and multi-track drag, under movable-net and lock limits | NICE | Missing; two upstream drag regressions recorded | few |
| RO-13 | track/via cleanup that rejects lost branches or anchors | NICE | Partial (`remove-loops`) | few |
| RO-14 | teardrops on configured connection types, followed by refill and checks | NICE | Missing | — |
| — | *Rejected:* cut-and-reconnect of enclosing wires, rolled back per net — reverted. Walkaround-only routing produces comb detours. A finite search failure does not prove a net unroutable. | | | |

### 5.6 Pours, planes and return paths

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| PO-1 | refill with KiCad after every copper change, and refuse a stale fill as evidence | MUST | Done (gate clause, two-truths) | — |
| PO-2 | stitch stranded pour islands with contact vias | MUST | Done (`stitch-islands`) | many |
| PO-3 | reserve ground return paths before routing signals | NICE | Missing | some |
| PO-4 | generate supply plane regions and multi-via roots | NICE | Missing | some |
| PO-5 | display saved fills only, never synthesise one | MUST | Done (review) | — |

### 5.7 Verification

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| VE-1 | compare netlists as multisets of terminals (the oracle) | MUST | Done | — |
| VE-2 | run ERC and DRC as hash-bound KiCad verdicts; a violation exit is never a pass | MUST | Done | — |
| VE-3 | detect lost terminal relationships even when the open count improves | MUST | Done | — |
| VE-4 | audit pad anchors and loose track ends (copper overlap instead of exact termination) | MUST | Partial | some |
| VE-5 | check what DRC does not: same-net via/SMD spacing, pad-centre termination, body interference | MUST | Partial | some |
| VE-6 | read back per-via mask state | NICE | Missing | few |
| VE-7 | keep a registry of failure modes, each with a runnable detector | MUST | Done (34 entries) | — |

### 5.8 Signal integrity and physics

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| SI-1 | report differential-pair length, skew and reference-plane coverage (USB, Ethernet, encoder pairs) as findings | NICE | Missing | many |
| SI-2 | estimate impedance from a declared stackup, labelled as an estimate until a fabricator confirms it | MUST (as `not_verified` clause) | NV clause exists | — |
| SI-3 | estimate ampacity and thermal rise per net from declared currents | MUST (as `not_verified` clause) | NV clause exists | — |
| SI-4 | tune length or meander only against an explicit target | NICE | Missing | — |

### 5.9 Assembly

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| AS-1 | derive orientation marks (index dot, cathode bar, `+`) from the actual symbol-to-pad mapping; a missing or clipped mark blocks release | MUST | Missing | some |
| AS-2 | check three non-collinear fiducials per assembled face, with a negative-control test for the detector | MUST | Missing | few |
| AS-3 | check mounting holes: real non-plated hole, all-layer copper/via keepout | MUST | Missing | few |
| AS-4 | check silkscreen collisions and text legibility | NICE | Missing | few |
| AS-5 | make print artwork operator-clean: remove routine name/value text on every print layer and in footprint caches, keep operator labels, pinouts, orientation marks, logo and identity mark; silkscreen survives import and library updates | MUST | Missing | some |

### 5.10 3D and mechanical

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| ME-1 | export an assembled STEP and read it back independently | MUST | Done within stated limits (`step`) | — |
| ME-2 | inventory model assignment per footprint; missing or rotated models are findings | MUST | Partial | some |
| ME-3 | derive fab-layer body outlines from STEP models | NICE | Done, plan-only unless `--apply` | — |
| ME-4 | qualify a model against the exact ordered part's manufacturer drawing (dimensions, terminals, pin 1/polarity, seating plane) before synchronising it; neither CAD side wins by default; presence is not qualification | MUST as a gate input (may stay `not_verified` with a waiver) | Missing | few |
| ME-5 | check enclosure / mechanical fit | NICE (stays `not_verified`) | Missing | — |

### 5.11 Fabrication outputs and gate

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| FA-1 | export Gerber, drill (PTH/NPTH), position, IPC-D-356, STEP from one saved version, each hashed | MUST | Done (`gate fab`) | — |
| FA-2 | gate fabrication-readiness with named clauses, waivers human-only, rule-set diff against the previous run | MUST | Done | — |
| FA-3 | emit supplier-format BOM and CPL with the supplier's exact columns | MUST | Partial (`procurement/`) | some |
| FA-4 | stamp the identity mark and decode it from the actual Gerber as viewed from its side, on every build | MUST | Missing | few |
| FA-7 | reconcile the actual exported set (copper, mask, paste, legend, profile, drills, slots, plating, BOM, placement incl. THT) against CAD by reference, side, quantity and footprint | MUST | Partial | some |
| FA-8 | export a schematic PDF from the same saved version | MUST | Missing | few |
| FA-5 | export ODB++ / IPC-2581 | NICE | Missing (KiCad supports it) | — |
| FA-6 | panelise | NICE (out of scope for v1) | Missing | — |

### 5.12 Release, identity and quotation

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| RE-1 | allocate one revision identity that drives every filename, label and mark | MUST | Missing | some |
| RE-2 | build a release as an immutable prepared version plus a separate current pointer; every correction is a new revision | MUST | Missing (doctrine exists) | some |
| RE-3 | track the seven release gates G0–G6, with the reopen rules (a part change reopens G1–G5, a copper change G2–G5) | MUST | Missing (doctrine exists) | some |
| RE-4 | ship a portable KiCad project archive, schematic PDF and notes, and prove the archive opens | MUST | Missing | some |
| RE-5 | keep quotation-ready and approved-to-build as distinct states; approval is a user act on exact bytes | MUST | Partial (procurement drafts only) | — |
| RE-6 | bind a firmware image to a release without claiming qualification | NICE | Missing | few |

### 5.13 Fusion round trip and the common source

| ID | The product shall… | Prio | Status | Port |
|---|---|---|---|---|
| RT-1 | read saved KiCad edits back as an immutable, loss-aware intake | MUST | Done (`exchange capture`) | — |
| RT-2 | maintain one revisioned common source; prepare, compare before apply, publish atomically | MUST | Partial — real producer recipe missing, synthetic validators only | some |
| RT-3 | write a Fusion archive back, replacing only the design documents, and prove it by a fresh forward import (tracks, vias incl. tenting, full pad multiset) | MUST — one common source is a confirmed owner requirement | Partial — `roundtrip/routing_bundle.py` forward-checked; native Fusion acceptance not verified | some |
| RT-4 | hand a routing-only bundle to Fusion | NICE | Done for its narrow scope | — |
| RT-5 | fully native two-way Fusion editing with automatic three-way rebase | NICE | Missing | — |
| RT-6 | map the verified edit classes automatically: placement and compatible rotation, straight/arc tracks, through vias with verified padstacks, symmetric tenting, value changes into both schematic and board, same-component unit links | MUST | Partial | many |
| RT-7 | treat everything else (new/deleted parts, net rewiring or renaming, schematic wiring, library or model edits, pours, outline, rules) as an explicit reconciliation item that blocks the transaction — never publish a supported subset | MUST | Partial (`exchange prepare` blocks) | some |
| RT-8 | extend the automatic mappings to the reconciliation classes above, one class at a time, each with rejection tests | NICE | Missing | some |
| RT-9 | compensate a uniform board translation as a frame change and still compare every object, so a real edit cannot hide inside a board move | MUST | Missing | few |
| RT-10 | record a conflict when the native source advanced since the workspace was made; never force an old board over a new one | MUST | Partial | some |
| RT-11 | preserve the designer's KiCad DRC exclusions and their comments across regeneration; lost records fail the export; exclusions never become approvals | MUST | Missing | few |
| RT-12 | verify that update-PCB-from-schematic (F8) followed by save is stable: no update actions, byte-identical board | MUST | Partial (`review/f8_project.py`, multi-unit refused) | some |
| RT-13 | keep native mechanical caches and mark them *sync required* rather than claiming them rebuilt | MUST | Missing | few |
| RT-14 | number snapshots (Snn) separately from releases (Rnnn); a coordinate-only or non-physical return keeps the physical snapshot and creates a new projection only | MUST | Missing | some |

### 5.14 Review page

The reference review is a behavioural contract (`AGENTS.md`). Each panel below is
MUST unless marked; a control counts only when its backend, data and test exist.

| ID | Panel / capability | Prio | Status |
|---|---|---|---|
| RV-1 | Hash-bound review: build, verify, serve on loopback; refuses bytes that moved | MUST | Done |
| RV-2 | Global: 2D / 3D / native view switch, theme, sticky native-project button, section navigation | MUST | Done |
| RV-3 | 2D board: top/bottom, zoom, fit, minimap, X-ray, layer and pour search/filter/style/opacity, multi-select, copy hover details | MUST | Done (per browser audit) |
| RV-4 | 3D: layer and component lists, X-ray, model rotation with pivot/scope, apply & save, reset, reload, export adjustments | MUST | Done |
| RV-5 | Findings sidebar: search, filters (category/side/state/owner), zoom to finding, copy, assign to AI / me, ignore with message, restore, AI instructions, task-queue download | MUST | Done |
| RV-6 | Findings generators beyond today's set (silkscreen, crowding, orientation, implicit junctions, missed pads, …) | MUST for the ones backed by MUST checks above, NICE otherwise | Partial |
| RV-7 | Component review: filters, decision groups, same task actions as findings | MUST | Done |
| RV-8 | Native panel: workspace selector, open project, read saved changes | MUST | Done |
| RV-9 | Native panel: prepare and validate, apply to common source | MUST | Missing (visibly disabled, depends on RT-2) |
| RV-10 | Release checklist: reviewer, notes, protocol download, server persistence with conflict merge, activity history | MUST | Done |
| RV-11 | Publication receipts with before-state and a preservation proof (owners, ignore messages, AI instructions, checklist, model rotations); a mismatch aborts publication; a changed finding reopens with its old message | MUST | Partial (successor transfer exists; receipts and proof missing) |
| RV-12 | Work outcomes and per-finding time reports | NICE | Done |
| RV-13 | Downloads: full set — the reference page offered 50, ours offers 11 (missing: schematic PDF, workbooks, sourcing/orientation/consolidation queues, test plan, drawings, 3D proof, pose exporter) | MUST for the release package (RE-4, FA-*), NICE for the rest | Partial |
| RV-14 | Persistent background workers that resume after restart | NICE | Missing (threads; interruption reported, not resumed) |
| RV-15 | Reliable serve/refresh: no duplicate server starts, readiness check that cannot fail after a successful publish, an open tab survives a server update | MUST | Partial (known sibling defect) |
| RV-16 | Browser-triggered agent jobs with isolated outputs, progress, time limit and validation before the pointer advances | NICE | Missing |

### 5.15 Operations and agent support

| ID | The product shall… | Prio | Status |
|---|---|---|---|
| OP-1 | own its toolchain: fetch and verify external binaries by URL and sha256 | MUST | Done (`toolchain`) |
| OP-2 | audit external projects as data-only and archive retired scripts hash-checked | MUST | Done (`project_data`) |
| OP-3 | carry board-independent doctrine in `skills/`, enforced generic | MUST | Done |
| OP-4 | emit engineering telemetry (spans, measurements) to the event log | NICE | Done |
| OP-5 | expose every capability as a `kfr` subcommand with the exit-code contract (today `procurement/`, `project_data` and the common-source workflow are `python -m` only) | MUST | Partial |
| OP-6 | index tools by docstring with inferred status | NICE | Done (`tools/inventory.py`) |

## 6. Definition of done — version 1.0

Version 1.0 is reached when, run entirely from this checkout against external
projects that hold data only:

1. **W1 on a new design.** On a design the product has not seen — any size, up
   to six layers with a ball-grid part — at least three consecutive snapshot
   cycles (a Fusion return, a KiCad save, an agent repair) publish with zero
   lost designer edits, zero lost reviewer decisions and zero lost DRC
   exclusions, each proved by the preservation checks rather than asserted.
2. **W3.** Agent repairs are accepted only through the candidate gate (refill,
   DRC against a same-tool baseline, terminal-group retention, route quality),
   and every rejected candidate is kept with its reason.
3. **W4.** One design reaches a quotation-ready release package through G0–G5
   with every MUST feature in §5 Done or `not_verified` with its reason, and G3
   recorded by the owner, not the agent.
4. **W2.** The review offers every MUST panel of §5.14 with a passing browser
   test, and the parity ledger (§8) has no MUST row open.
5. The default and corpus suites pass; `test_no_literals` and
   `test_doctrine_generic` pass.

**Version 2.0:** autonomous routing to completion at scale (RO-6, RO-7 without
the designer), spec-to-board beyond the slice (W5), fully native two-way Fusion
editing with automatic rebase (RT-5).

## 7. Out of scope

- A second DRC engine; KiCad's DRC is the authority.
- Claiming DRC-clean means fabrication-ready.
- Panelisation, thermal simulation, assembly DFM as verified clauses — they stay
  `not_verified` with a waiver path.
- Ordering, or any automatic approval.
- Taking over the shared desktop mouse and keyboard.
- A fixed work-time budget imposed by default.

## 8. Gaps in this specification

- **There is no review parity ledger.** `AGENTS.md` requires one; only prose in
  `plan.md` and an uncommitted runtime JSON exist. §5.14 is a first cut of it and
  should move into a ledger file with one row per control and its test.
- **Open owner decisions** (asked 2026-11-03, answers to be recorded here):
  version-1.0 centre (snapshot loop vs. autonomous routing); whether commercial
  outputs (W6) belong in the generic product; whether v1.0 ends at
  quotation-ready (G5) or includes order and qualification records (G6);
  whether requiring WSL for KiCad's own router is acceptable (RO-3).
- Sibling capabilities marked *many* or *some* are candidates to port, not
  commitments; each port needs a provenance row and tests.

### Sources

This draft was built from: this repository's code, `README.md`, `plan.md`,
`exchange.md`, `common-source-workflow.md`, `data-only-projects.md` and
`checks/registry.yaml`; the generated sibling tool inventories under `build/`;
and the hardware siblings' work lists, release-preparation guide, saved-KiCad
readback guide, native-routing roadmap, routing lessons and review-parity audit
as of 2026-11-03. Sibling material is evidence for what the product must do,
not a source of runtime code.

## Change log

| Date | Change | Accepted by |
|---|---|---|
| 2026-11-03 | First draft from the repository's code and docs and the sibling feature inventories | *pending owner* |
| 2026-11-03 | Re-centred on the snapshot cycle after reading the siblings' latest work; added RT-6…14, RO-10…14, AS-5, FA-7/8, RV-15/16; v1.0 redefined | *pending owner* |
