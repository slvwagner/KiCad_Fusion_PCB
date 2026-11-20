# KiCad_Fusion_routing — agent-driven schematic & PCB generation

## Context

The goal is a system where an agent starts from a **spec** and produces **correct,
fabrication-ready** schematics and PCB layouts, with KiCad itself doing the judging.

Two facts shape the design.

1. **The authoritative format matters.** When the netlist of record is a second, lossy
   format and KiCad is only a headless checker, "verified" describes the file that got
   checked rather than the one that ships. Here KiCad is the working format *and* the
   verdict, so whatever writes an artifact is what later judges it.
2. **The hard half is netlist → schematic.** A schematic *renderer* (re-present an
   existing sheet) and a wire *router* are the tractable halves. Resolving symbols from
   a part number, placing them, and quantizing pins onto the connection grid is the part
   with no off-the-shelf answer, and it is the core of the work.

### Decisions locked (user)

| Decision | Choice |
|---|---|
| Target CAD | Both directions, but **KiCad-native first**; Fusion round-trip sequenced after |
| Input | **Spec / netlist** → synthesized schematic (not conversion of an existing design) |
| Done means | **Fabrication-ready** — gate must verify: exports+DRC, stackup, ampacity, impedance |
| Part libraries | **KiCad stock global libraries** (223 symbol libs, 155 footprint libs installed) |

### Where the code came from

Parts of this engine were extracted from an earlier checkout rather than written here.
Which files, at which commit, with which hashes, and what was deliberately left behind,
is recorded in [`vendor/PROVENANCE.md`](../vendor/PROVENANCE.md) — that is the
provenance record, and the one place that names its source. The rule that follows from
it is in [`AGENTS.md`](../AGENTS.md): a provenance row is part of a change that adopts
predecessor code, not a follow-up to it.

## Architecture

Library + CLI, deliberately. Hundreds of standalone scripts with module-level constants
cannot be imported, composed or tested, and that shape is what this one replaces.

```
src/kicad_fusion/
  ir/       sexpr.py (real parser) · spec.py · fusion.py · eagle_compat.py · kicad.py
  libs/     symbol_index.py · footprint_index.py · resolve.py     ← NEW, highest risk
  synth/    partition.py · design.py · place.py · quantize.py · connect.py · wire.py
  emit/     kicad_sch.py · kicad_pcb.py · legacy_sch.py           ← NEW inverse
  verify/   parity.py · drc.py · erc.py · geometry.py · regressions.py
  fab/      export.py · stackup.py · derate.py · gate.py          ← NEW
  roundtrip/  snapshot.py · cli.py
vendor/     frozen predecessor code + PROVENANCE.md (source commit + sha256 per file)
skills/     kicad-pcb/ (ported) · kicad-design/ (new)
checks/     registry.yaml  ← machine-readable failure modes
boards/     specs (tracked) · generated output (gitignored)
tests/      unittest, no KiCad by default; KiCad-dependent tests opt in via env
```

**Boundary rule:** only `emit/legacy_sch.py` reaches `vendor/`; it is the sanctioned
adapter for `kfr convert`. No other module in `src/` imports from it, and
`tests/test_doctrine_generic.py` enforces that.

**Pin one KiCad version: 10.0.6.** Mixing two engine versions on the same artifacts,
with no record of which produced a result, is a latent correctness hazard. Record the
version in every
manifest. (Verified: KiCad 10 `.kicad_sym` is `(version 20251024)` vs 9's `20241209`,
so the symbol-library grammars genuinely differ. But every `.kicad_sch` — including
the 19 shipped inside KiCad 10's own `template/` tree — still declares
`(version 20250114)`, byte-identical across both installs. The sheet grammar did not
move between 9 and 10, which is what makes emitting it safe.)

**Exit codes:** `0` pass · `5` findings present (not a crash) · `6` a clause is
`not_verified` and unwaived · `2` tooling failure. 5 and 6 must never collapse to 0.

**No literals in `src/`** — no paths, dimensions, net names, or hashes. Enforced by a test.

## Phases

**Phase 0 — Skeleton + oracle.** Package layout, CLI shell, `vendor/` + provenance,
`ir/sexpr.py` + corpus conformance test against all 223 global libs, `verify/parity.py`
extracted, hash-binding/snapshot utilities, no-literals test.
→ *Deliverable: the oracle works on the existing real KiCad project, zero synth code.*

**Phase 1 — Board import, EAGLE→KiCad, on real data.** `build_native_drc_copy` ideas
against the real 5.7 MB board, KiCad 10 pinned, hash-bound `pcb drc`.
→ *Exercises read/emit/verify spine with least new logic.*

**Phase 2 — Emit + oracle, direction B, schematic.** EAGLE `.sch` → KiCad sheets with
`parity()` as acceptance on the old 34-sheet schematic. Proves the sheet grammar on a
large real input.

**Phase 3 — THE VERTICAL SLICE (keystone).** `libs/` resolver + `synth/` for the
two-layer, one-sheet, ≤10-component case + `boards/blink.yaml`.
→ *Smallest end-to-end path: spec → schematic → KiCad-verified netlist → board → clean
DRC. Everything before is infrastructure; everything after is scale.*

**Phase 4 — Fab gate.** `fab/export.py` + `gate.py` + `stackup.py`, manifest, clauses,
waiver mechanism. Run on `blink`.

**Phase 5 — Round-trip, content-verified.** R1 KiCad board → EAGLE (real files, not
fixtures); R2 the new KiCad→EAGLE schematic inverse. Contract is **electrical-content
equality**, not file equality.

Implemented mechanisms: saved-project semantic readback, immutable intakes,
bounded native candidate replay and forward-copper comparison. The source layer
map and via constraints are explicit inputs; unknown edits block the entire
transaction. Candidate preparation stays exit 6, with native DRC, editor update,
Fusion/cloud acceptance and manufacturing qualification unverified. This is not
completion of the universal round-trip phase. Full path auditing/repair and
independent assembled STEP readback are reusable alongside it. See
[exchange usage and limits](exchange.md).

**Phase 6 — Scale.** Multi-sheet hierarchy, plane pours, >100 nets, BGA escape, CP-SAT
placement, 4/6-layer stackups.

**Phase 7 — Fab qualification.** Ampacity, impedance, thermal into named clauses.

**Phase 8 — Release review (ported mechanism).** `review/` package: a hash-bound
review *delivery* plus *preparation* built from a project-owned source contract,
a combined review page (gates, checks, findings, hash-checked downloads), a
loopback server with the revision-bound task queue, and successor publication
that carries reviewer choices. Gates and check values are policy data from the
project's `review-policy.json`; the mechanism is ported from the predecessor
repository's review tooling (see `vendor/PROVENANCE.md`). The fab gate remains
the definition of done: a preparation review never issues a release.
→ provenance: predecessor

**Phase 8b — Findings display (ported mechanism).** The combined page gains the
interactive board+findings view: `review/boarddata.py` produces the page's
geometry blob from the bound `.kicad_pcb` (board-origin mm, true rotated-pad
corners, the exact distance substrate shared with `autoroute/maze.py`), and the
page template hosts the ported display assets (board viewer, findings listbox
with select/zoom overlays, number badges and leader lines, layer/pour display
controls). Findings `bounds` are authored in board coordinates and normalized in
`prepare.py`; findings without pre-rendered overlay geometry render as
location markers, never as fabricated measurements; findings without a single
face (multi-layer opens) badge on both faces and label "Both faces".
The page also embeds engine-rendered 3D views as a `views3d` evidence input
(`pcb render` bytes are not deterministic, so the generator hash-pins them
like findings; the preparation re-checks every byte it links). Component 3D
bodies appear only where bound footprints carry models. The same evidence
input may carry a `model` entry: the engine's GLB export, hash-pinned like
the renders and shown in an interactive viewer (vendored three.js r147 UMD,
pinned in `assets/viewer3d/SOURCES.json`) beside the static renders. Model
scope is board body, components, mask, silk and pads: the writer emits one
node per copper polygon, so a full-copper export measured 91–152 MB and is
unusable in a browser; copper is covered by the 2D board view and renders.
Findings *generators* (net
names, routing detours, connection contacts) are the next phase; they become
policy-declared `generate_findings` roles once ported.
→ provenance: predecessor

## The killer gap: spec → schematic

> **Built, 2026-10-11.** `kfr synth sch boards/blink.yaml` runs the whole path and
> exits 0: KiCad loads the sheet, its netlister returns exactly the terminals the
> spec names, ERC reports zero violations, and regeneration is byte-identical.
> Two things below changed on the evidence — see `docs/findings.md` for each.
> **(a)** `synth/wire.py` was ported after all, and is the primary path: every net is
> routed, and a net that will not route falls back to a labelled stub per pin, so a
> routing bug produces an ugly sheet rather than a disconnected one. **(b)** the
> hidden-`power_in` instruction below is aimed at a hazard the pinned libraries do not
> contain (0 of 150,324 `power_in` pins are hidden), but the opposite problem is live:
> an undriven `power_in` pin passes netlist parity and fails ERC, so a supply net with
> no `power_out` gets a `PWR_FLAG`.

> **Scaled, 2026-10-12.** The same path runs on a large multi-unit part — every ball
> brought out to its own land on a ring around the part — with KiCad's netlister
> agreeing on every terminal. Three lessons came out of it, all written up in
> `docs/findings.md` under "Bringing every ball out to a ring of lands": a ring land's
> rotation is the opposite of the obvious one (point its lead *back* at the part, or its
> own body walls off its connection point, which reads exactly like congestion);
> `merge_units` must take the `hide` flag off the pins it draws, because a hidden pin is
> one KiCad connects by name rather than by the wire; and nets group by **pin name**, not
> by ball, because many balls are one node. ERC is deliberately left unclean where a
> part's library mis-types its supply pins — re-typing the part to clear that would be
> editing the thing under test.

**Resolver** (`libs/symbol_index.py`): index 223 global `.kicad_sym` + project libs;
parse with `ir/sexpr.py`; **chase `extends` chains** — verified 170 of 223 libraries
use them, and a resolver that ignores `extends` reports *zero pins* for three-quarters
of the library set. Also handle 48 libs with `alternate` pin names, multi-unit parts
(quad op-amps), non-numeric pins (`EP`, `SHIELD`), and hidden `power_in` pins (which
silently merge nets — **do not emit them**; only explicit power symbols create supplies).
And keep **every body style** of a unit, not one per unit index: 1,444 symbols have a
unit drawn in more than one style, and keeping one silently costs 1,035 of 23,892
symbols their pins.

Resolution precedence: explicit `symbol:` lib_id → `mpn:` via a project `mpn-map.yaml`
→ `hint:` search that **reports all candidates and picks none if >1 match**. Never guess.
Footprint resolution asserts symbol pin numbers ⊆ footprint pad numbers.

**Placement** (`synth/place.py`): deterministic shelf/skyline packer at 1.27 mm pitch,
with `near:` hints satisfied by construction. Invariant: **placement never affects
correctness** — netlist parity is placement-independent, so bad placement yields an
ugly sheet, not a wrong one.

**Quantize**: snap *pin landings*, not symbol origins; report unresolvable pins rather
than silently shifting them.

**Wire**: reuse the extracted A* router (turn cost 2, foreign-net crossing 12, junction
splitting). Then mandatorily run the oracle: `kicad-cli sch export netlist` multiset
== spec. This is KiCad's own netlister agreeing with the spec — genuinely independent,
not our code agreeing with our code.

*As built:* `synth/wire.py` is that router, ported with four departures recorded in
`vendor/PROVENANCE.md`. `synth/connect.py` runs it per net and falls back to a labelled
stub for any net it refuses, so the oracle has to agree either way.

## Fabrication gate

`kfr gate fab` → `fabrication_manifest.json`. **Hard clauses** (all must pass):
netlist parity · ERC clean · DRC clean (`violations == 0`, `unconnected_items == 0`) ·
fresh fills · export set complete + sha256'd · closed outline · drill table classified
PTH/NPTH · PnP rows == placed refs · the designer's fab-notes.md travels with the set · geometry audits recorded
with checked-item counts · the board carries the thickness the spec states (a spec that
states none is `not_verified`, and no waiver moves a hard clause). **`not_verified` clauses** (each needs an explicit human
waiver or `fabrication_ready` stays `false`): impedance, ampacity, thermal, assembly DFM,
mechanical fit.

Free via `kicad-cli pcb export` (verified subcommands): `gerbers`, `drill`, `pos`,
`step`, `ipcd356`, `odb`, `ipc2581`, `gencad`, `stats`. This is orchestration, not
research. Impedance/ampacity/stackup need real new work and land as labelled estimates.

**Doctrine clause, enforced mechanically:** no clause may be satisfied by editing a
rule, clearance, or hole size. The gate diffs `.kicad_dru` and netclass settings against
the previous run; an unexplained relaxation that changes a DRC outcome is a `fail`.
Prose does not enforce — this does.

## Verification

Port the five durable properties: hash-binding (re-verify hashes before *and* after a
check) · partition-superset comparison (a lost connection is a regression **even when
open count improves**) · exit-code 0/5 discipline · atomic snapshots with a `current.json`
pointer · two test tiers (default suite needs no KiCad; integration opt-in via env var).

Add: the **oracle test** (assert against `kicad-cli`, never our own IR) · **grammar
corpus conformance** · **negative load tests** (emit the constructs that kill a whole
sheet load — `(fill none)`, `(pin bidi …)`, `:` in a symbol name — and assert KiCad
*rejects* them, so the guards are proven to have teeth) · no-literals test · determinism
test (same spec+seed ⇒ byte-identical output).

**First acceptance test — `boards/blink.yaml`** (J1, U1 LM7805, C1 100 n `near: U1`,
C2 10 µ, R1 470 Ω, D1 LED; 6 nets, one sheet, two layers):
1. `kfr resolve` resolves every part with no hand-supplied lib_id
2. `kfr synth sch` emits sheets KiCad *loads*
3. `kicad-cli sch export netlist` multiset == spec (0 missing, 0 extra)
4. `sch erc --exit-code-violations` exits 0
5. `kfr route` → `pcb drc` 0 violations, 0 unconnected
6. `kfr roundtrip --to eagle` and back reproduces content() exactly
7. `kfr gate fab` → F-clauses pass, F9* `not_verified` with named reasons,
   `fabrication_ready: false`; granting waivers flips it `true`

## Agent-facing design

**Skills explain, the registry enforces.** `skills/kicad-pcb/` is the board doctrine —
ported from the predecessor and pruned of product specifics, with `vendor/PROVENANCE.md`
recording each file's source and hash; `skills/kicad-design/` and `skills/bga-fanout/`
are written here for this pipeline. Encode
every named failure mode in `checks/registry.yaml` with a **runnable detector** — an
entry with no detector is a bug, it belongs in prose. Integrate via: exit codes and the
gate (primary), a `PostToolUse` hook on `*.kicad_sch|*.kicad_pcb|*.kicad_sym|*.kicad_dru`
running fast structural checks at edit time, a one-page root `AGENTS.md` that *points*
rather than contains, and the resolution report + evidence manifest as the
anti-plausibility device.

**Stated rule:** the agent may not satisfy a clause by editing the clause, the rule set,
the spec's waivers, or the registry. Waivers require `authorized_by` + date and are
human-only.

## Top risks

1. **Symbol resolver** across 223 third-party libraries with `extends`/`alternate`/
   multi-unit/hidden pins — where the schedule will go. Mitigated by the oracle + a
   resolution report that names every rejected candidate.
2. **Synthesized-sheet grammar** — the old emitter was validated on one project's
   output; a synthesizer emits a wider surface.
3. **A* router at scale** — built for hand-grouped readable sheets; 300-net behaviour
   unknown.
4. **Round-trip content preservation** — expect ref renames and mirror-ordering issues;
   content equality will find them, which is the point.
5. **"Correct but unusable"** — placement and partitioning decide whether an engineer
   accepts the sheet. Deliberately outside the correctness path.

## Explicitly descoped / labelled

- **Fusion-native `.f3z` bridge** — implemented, still unqualified. `kfr fusion-pack`
  rewrites an archive in place, replacing only the schematic and board documents and
  copying every other member byte-for-byte; `emit/native_layers.py` restores the native
  extended-layer form — renumbered copper plus the `<layers>`, `<designrules>` and
  stackup lifted from a native reference — because the analysis form is the trap: it
  imports with copper layers missing rather than failing. The container half has now
  been run on a real archive (one member replaced, five preserved); the remap is
  fixture-tested against a synthetic stack. **No Fusion round trip has been run**, so it
  exits 6 and must not be described as working.
- **Panelization, thermal analysis, assembly DFM** — no verification signal available
  here; `not_verified` clauses only.
- **No second DRC engine** — KiCad's DRC is the authority; Shapely is only for the
  checks DRC does not perform (same-net via/SMD physical spacing, pad *centre*
  termination vs edge-touch, body interference).
- **No claim that DRC-clean implies fabrication-ready** — the gate forbids it structurally.

## Keeping it generic

Nothing here names a board, a product or another checkout. `src/` is held to that by
`tests/test_no_literals.py`, and the doctrine — the skills, the findings, this file —
by `tests/test_doctrine_generic.py`. Both exist because the rule has to fail a build,
not merely be written down.

The one exception is `vendor/`: a frozen, hash-bound provenance vault whose whole
purpose is to record where its code came from. See [`AGENTS.md`](../AGENTS.md).


### Shared component review consolidation (2026-11-03)

The richer component review is now the single maintained surface: keyboard
selection/actions, grouped circuit details, editable AI instructions and Ignore
messages, scoped focus, and persistent tasks. The duplicate release-checklist
implementation has been removed. Undeclared electrical/model specifications
remain unverified. Source provenance is recorded in `vendor/PROVENANCE.md`.
Browser action coverage: `node tests/browser/test_component_actions.mjs <isolated-review-url>`
(the fixture must contain an untouched component; touched task state is restored).

### Shared work outcomes

An optional `page.work_update_role` selects a declared, hash-bound input with
source/board/schematic identity, recorded outcomes, remaining work and next
actions. It renders a dedicated work-outcomes panel and optional component
decision groups using the same component focus event. Gate evidence remains
intact; work completion never means manufacturing approval. Frozen fixed-budget
reports are refused; the shared finding-work ledger retains its own policy.

### Complete review fixtures

`python -m kicad_fusion.review.fixture config.json --build` stages a new review
from a source contract, including hash-bound nested GLB/family/package assets.
Configuration supplies source_root, target_root, review_id and optional
extra_inputs/extra_downloads. Task state and generated pages are not copied.
The template presents design packages, 3D models, original inputs and evidence
in separate full-width download sections. Test the complete experience with
`node tests/browser/test_complete_review.mjs <isolated-served-url>`: real meshes,
2D/3D switching and actual ZIP/STEP/GLB/F3Z browser downloads are required.
Set `KFR_KICAD_ROOT` on the server for the native project launch control.

### Sticky review actions

Downloads targets the actual `#downloads` section. The one existing package-bound
KiCad button stays in the native panel, with a sticky header shortcut forwarding
to its guarded handler.
The complete browser check now clicks navigation, checks heading visibility and
intercepts the launch POST to verify its archive hash without opening a desktop
window. Native package/extraction/launch behavior remains covered by injected
launcher tests. All sticky navigation anchors must resolve.

### Reference review parity audit

The view switch includes 2D, 3D and native-project modes when a verified package
is bound. Mode selection is separate from native launch. The reusable read-only
audit script is `tests/browser/audit_review_features.mjs <active-url> <output.json>`.
It records controls, downloads and resolved page identity; inactive links fail.
Workspace/readback and checklist/activity synchronization have now been merged.
Remaining reference gaps include qualified prepare/apply, publication receipts,
and complete report producer integration. Do not equate matching visible buttons with behavioral
parity. Native apply requires backend identity/proof/backup contracts first.

### Reference launch control and durable communication

The native project launch control stays inside the KiCad panel; a header
shortcut forwards to that same action. Both controls are covered by an exact
package-hash browser check with desktop launch intercepted. The checklist
and reviewer notes now synchronize to the explicit SQLite task store with
optimistic revisions, disjoint-edit merging and visible conflict resolution.
Activity includes task decisions, checklist edits, native launch attempts and
new model adjustments. Existing history is never synthesized. The current
activity endpoint returns the latest 200 events and total count. Publication
watermark/receipt integration remains separate work.

Run `node tests/browser/test_checklist_sync.mjs <isolated-url>` for reload,
merge, conflict and history coverage; test values are restored.

Per-finding frozen work measurements are restored in optional work outcomes. `finding_work.limit_seconds` is explicit configurable report data; no one-hour execution policy is imposed. Invalid/unclosed reports are refused.

### Explicit saved-file readback

The reference workspace selector, Read saved changes, progress/results and intake
downloads now use the shared loss-aware roundtrip capture. Captures are immutable,
rechecked on download, and survive service restart. No desktop save is forced.
A worker thread keeps requests responsive; an interrupted worker is reported as
unavailable, never complete, and its captured files remain on disk. Current-package
workspaces are supported; older ones remain visible but need their bound review.

Prepare and validate / Apply to common source remain visibly disabled with an
explanation. A generic qualified source adapter has not yet been merged. An original
Fusion input predating native repairs is not a matching common source. Keep this
required workflow open; never enable it merely because the UI controls exist.

Verification: 989 unit tests (73 environment-dependent skips), three focused
saved-file intake tests, and actual browser scan + all three intake downloads.
`test_complete_review.mjs URL --readback` requires an isolated extracted workspace;
it creates retained intake artifacts and must not be run against a user's workspace.

### Generalized common-source transactions

See [common-source workflow](common-source-workflow.md) for implemented two-way intake, scripted preparation, atomic publication and review-service integration. The native artifact recipe, remaining projection mappings and detached persistent workers are still required; synthetic validator tests do not qualify those stages.

## Phase 9 — The product ledger and one review subpage per gate (planned, 2026-11-03)

**Goal.** Put the [product specification](product-spec.md) into the review page,
organised by release gate, so that a reviewer sees on one page what each gate
requires, what this snapshot's evidence says about it, and what the toolchain
cannot check yet. Proposed by the owner; not started.

**Constraints that shape it.**

- *Reference review preservation* (`AGENTS.md`): no existing control moves or
  disappears. Board, 3D, native-project, component, findings, checklist and
  download panels stay where they are; gate subpages are added beside them.
- The page stays one self-contained file that opens from `file://`, with the
  download guard inlined. Subpages are fragment routes (`#gate/G2`), not
  separate HTML files.
- Nothing is computed in the browser (`page.py` doctrine): every status a
  subpage shows comes from a bound input of the preparation.
- The ledger describes **what this checkout can do**, not the board. It is bound
  into the preparation by sha256 like any other input, so a review always says
  which ledger it was judged against.

**Step 1 — the ledger, data only, no UI change.**
Move the §5 feature catalog of `product-spec.md` into one machine-readable file
(proposed: YAML, inside the package so an installed `kfr` carries it). One row
per feature: `id`, `area`, `gate` (G0–G6, or `platform` for operations and
invariants), `statement`, `priority` (MUST / NICE / DECIDE) plus an optional
note, `status` (done / not_verified / partial / missing) plus an optional note,
`evidence` (the command, module or test that proves the status), and `port`
(how much sibling work backs it). Commercial rows (§5.3a) map to G1 where they
are sourcing evidence (CM-2, CM-4, CM-12) and to G5 where they are package
content (workbooks, supplier BOM/CPL). A loader validates it: unique ids, known
gates, enumerated priorities and statuses, and an `evidence` entry for every
row marked done. The §5 tables in `product-spec.md` are then **rendered from the
ledger**, with a `--check` mode (exit 5 when stale), the same pattern as
`tools/inventory.py`. This also becomes the review-parity ledger `AGENTS.md`
requires: the §5.14 review-page rows each name the browser test that covers
them.
*Done when:* the ledger loads, the rendered tables match the committed spec,
and the default suite has a test for both.
*Built 2026-11-04, as JSON rather than YAML* (no YAML parser is a dependency of
`src/`): `src/kicad_fusion/product_ledger.json` (132 features, 35 done, 8 gate
groups), `src/kicad_fusion/ledger.py`, `tests/test_ledger.py`. Priorities are
MUST / NICE only — the owner settled the open ones. A done row's `evidence` is a
list of repository paths that must exist. Not yet done: per-row browser-test
names for the §5.14 review rows (the parity-ledger half).

**Step 2 — map policy gates to ledger gates.**
Gate ids come from each project's `review-policy.json`. Before building any UI,
check which ids the existing policies and fixtures use. If they are not the
canonical G0–G6 of `skills/hardware-release`, the policy gets an explicit
optional mapping. A ledger gate that matches no policy gate is shown as
*unmapped*, never dropped.

**Step 3 — bind the ledger into the preparation.**
`prepare.py` records the ledger's sha256 and copies the rows each gate needs
into the preparation data. A feature the gate needs but the toolchain does not
implement becomes a visible row `not_verified — not built (<id>)` in that gate,
which keeps the gate open. It is never omitted and never counted as a pass.
This changes what a gate reports, so it needs its own rejection tests: a
missing MUST must not let a gate show as passed.

**Step 4 — the gate subpages.**
Each existing gate card and pill (`preparation_renderer.js`) links to its
subpage, and the navigation bar gets a Gates entry. A subpage has three parts:

1. this snapshot's checks for the gate, with status, finding and evidence hash
   (data that exists today);
2. the ledger features for the gate, MUST and NICE, each with its status;
3. shortcuts into the existing panels with the gate's filter applied, for
   example G1 → component review, G2 → findings, G4/G5 → downloads. These link
   to the panels; they do not copy them.

*Done when:* a browser test opens every subpage from both the card and the
pill, checks the three parts against the preparation data, follows each
shortcut, and `tests/browser/audit_review_features.mjs` shows that no existing
control was lost.

**Scripts to change, in build order.** Each step lands with its tests; old
preparations stay immutable and are not rebuilt in place.

| Step | File | Change |
|---|---|---|
| 1 | new ledger data file + `kicad_fusion/ledger.py` | load, validate, render the spec's §5 tables, `--check` (exit 5 when stale) |
| 1 | `docs/product-spec.md` | §5 tables between render markers, generated from the ledger |
| 2 | `review/build.py` `load_policy` | accept an optional per-gate `ledger_gate` (today a gate may carry only `id` and `title`); reject unknown ledger gates |
| 2 | `review/playground.py` `_policy` | its gates are `R0` *Source and identity* and `R1` *Routing state*; map them to G0 and G2 explicitly, without renaming the checks |
| 3 | `review/prepare.py` `build_preparation` / `run_checks` | record the ledger sha256 as a context input; add a `not_verified — not built (<id>)` row for every MUST feature of a gate the toolchain lacks; the gate's status counts those rows |
| 3 | `review/build.py` verify path (`kfr review verify`) | re-check the ledger hash like every other bound input |
| 4 | `review/page.py` `preparation_data` / `payload` | carry the per-gate ledger rows into the page data; no new computation in the browser |
| 4 | `assets/preparation_renderer.js` | fragment routes `#gate/<id>`; subpage = checks + ledger rows + shortcuts; the existing cards and pills link to it |
| 4 | `assets/review_header.js`, `release_review.html`, `release_section.css` | a Gates entry in the sticky navigation, the subpage container and its styles |
| 4 | `tests/browser/test_gate_pages.mjs` (new) | open every subpage from card, pill and navigation; check the three parts against the preparation data; follow each shortcut |
| 4 | `tests/browser/audit_review_features.mjs` | run before and after on the same fixture; the after inventory must contain every control of the before inventory |
| 5 | review roots in use (playgrounds, fixtures) | republish through the existing commands (`kfr review refresh`, `playground.promote`); the new preparation is a successor and carries reviewer decisions forward |

`review/server.py` and `review/fixture.py` need no change: the page stays one
file, and the ledger is package data rather than a staged project input.
Commercial workbooks appear on the G5 subpage as downloads once their
producers exist (spec §5.3a); until then they are `not built` rows there.

**Status, 2026-11-18.** Steps 1-4 are built; step 5 waits. Step 2 was finished on
2026-11-18: the playground policy maps `R0 → G0, R1 → G2`.

**Status, 2026-11-04.** Steps 1, 3 and 4 are built; step 2 is half done; step 5 waits.

- *Step 2:* no `build.py` change was needed — `page` is a free-form policy
  block, so the mapping is `page.ledger` (`true` when the policy's gate ids are
  G0–G6, or `{"gates": {"R0": "G0", ...}}`). Not yet done: the playground
  policy in `review/playground.py` opting in with `R0 → G0, R1 → G2`. That file
  carries another session's uncommitted edits, so it is left alone until those
  land.
- *Step 3:* `prepare.ledger_view`, opt-in, so a policy that does not ask is
  unchanged. Each unbuilt MUST becomes a `not_verified` row with the id
  `ledger:<id>` and the source `product_ledger`. The ledger is copied into the
  preparation as `product-ledger.json` and is hash-bound by its manifest.
  Tests: `tests/test_review_ledger_gates.py`.
- *Step 4:* in `preparation_renderer.js`, cards and pills open `#gate/<id>`,
  the navigation has a Gates entry, and unmapped ledger gates get their own
  card and `#gate/unmapped` view. `page.py` was not touched: the gate rows ride
  on `workflow.gates`, and the unmapped list on the embedded `D`. Browser test:
  `tests/browser/test_gate_pages.mjs` via
  `tests/test_review_gate_pages_browser.py` (opt-in, passes).
- *Found on the way:* on a review without a `.kicad_pcb` board, `resizers.js`
  threw on the board viewer's `$` helper and took the whole release renderer
  down with it, so no gate cards and no checklist. Fixed; the delta is recorded
  in `vendor/PROVENANCE.md`. Two older browser checks in
  `tests/test_review_browser.py` still fail independently. One counts `.gate`
  elements, a class no current asset renders, so its harness is stale. The
  other, the viewer boot, throws page exceptions that also occur with this
  phase's changes reverted.
- *Step 5:* the live playground's next republish picks up the new assets
  automatically. It opts into the ledger once step 2's policy change lands.

**Open before step 3.** The owner has not yet ruled on the four questions in
`product-spec.md` §8: the centre of version 1.0, commercial outputs, where the
release workflow ends, and WSL. Steps 1–2 do not depend on them; the MUST/NICE
column shown in step 4 does.
