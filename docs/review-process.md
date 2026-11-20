# Review process

**Status: draft for the owner's decision.** Every MUST below is a proposal until the owner accepts it (section 10). Repository snapshot: 2026-11-20. File references are repo-relative, without line numbers, because the tree is being edited. `tests/test_doctrine_generic.py` scans `docs/`, so this file must keep naming no board, product, person, other checkout or absolute path.

Three things are called "spec" here. This document never uses the bare word.

| Name | What it is | Where |
|---|---|---|
| **Tool specification** | What the kfr tool must do | `docs/product-spec.md` |
| **Synthesis spec** | Parts-and-nets YAML a board is generated from; input role `spec` | `boards/*.yaml`, `src/kicad_fusion/ir/spec.py` |
| **Project specification** | What one hardware project must achieve; the requirement baseline; input role `specification` | New, section 4 |

Terms used as rules:

| Term | Meaning here |
|---|---|
| Verification | The design or the board meets the written requirement |
| Validation | The written requirements, and later the built board, are what the owner actually needs |
| Baseline | A specification revision the owner accepted, identified by its sha256 |
| Finding | A recorded non-conformance or gap that cites its basis. Without a basis it is a **recommendation** |
| Waiver | Owner accepts an *unverified estimate* row (the fab gate's existing meaning, kept) |
| Accepted deviation | Owner accepts one located non-conformance. Proposed, see D12. The row stays `fail` |
| Deferral | Owner moves the work on a row to a named later stage. It changes no verdict |
| Lien | An open item carried past a stage decision, with lead and due stage |

## 1. Purpose and the process in one paragraph

This document pins down the complete review process for a hardware project, from the first written requirement to the measured board.

The owner writes or approves a **project specification**. It is hashed and given a revision. Every later review names that hash beside the CAD hashes. Each stage judges the design twice: against the project specification (does it do what it must?) and against generic rules and doctrine (ERC, DRC, datasheets, fabricator capability). Each requirement gets a verdict per verification entry: `pass`, `fail`, `not_verified` or `waived`. Agents prepare, check and report. The owner alone approves requirements, waives, defers and releases. A review is complete when nothing is silently uncovered. Complete does not mean passed.

## 2. The principle

**The project specification is the baseline every review judges against.**

- A finding cites what it violates: a requirement ID, a named rule (with rule-set hash), a datasheet or vendor guideline, or a stated stage objective. Detectors fill this in themselves (rule name and hash). The requirement reference comes from the matrix binding and is not typed by hand.
- A clean tool run is not conformance. ERC, DRC and gate clauses check consistency and manufacturability, not function.
- **A missing requirement is an open item, never an assumption.** When a check needs a value nobody has stated (a current, an impedance target, an ambient temperature, an envelope), the row is `not_verified` and a standing `requirement_gap` finding exists. The agent fills in no default.
- An agent may propose a value. It has origin `proposed-by-agent`, status `proposed`, and counts as `not_verified` until the owner approves it. The number of open questions is not capped.
- "Not applicable" is the owner's ruling, with reason, `authorized_by` and date. An agent never writes it.
- The repository's non-negotiables apply unchanged: exit codes `0/5/6/2`; no rule relaxed to pass; no clause satisfied by editing the clause; `not_verified` stays `not_verified`; every claim bound to the sha256 of its inputs.
- Until adoption step 6 there is no command and no exit code for the specification. Hand-made records state verdict counts and are labelled "manual, not tool-verified".

Why this is first: on the predecessor's boards the review started at "source and identity", ran through dozens of snapshots and issued no release. Use case and acceptance criteria were formally open the whole time. In one published state most findings were set to Ignore with free-text reasons, because no written criterion said which ones mattered. This is an observed correlation, not a proven cause.

## 3. Roles

"Owner" includes the human Reviewer of the tool specification's roles table, unless another person is named. This table adds one act to that table: writing or approving the project specification.

| Act | Owner (human) | Authoring agent | Reviewing agent | Fabricator / assembler |
|---|---|---|---|---|
| State or approve a requirement; rule "not applicable" | **Only the owner** | Drafts as `proposed` | Flags defects in it | No |
| Baseline or change the project specification | **Only the owner** | Drafts the change record | No | No |
| Produce design data | May | Yes | **Never for the stage it reviews** | No |
| Run checks, bind evidence, raise findings | May | Yes | Yes | No |
| Set `pass` on a tool check | The tool does, with evidence | — | — | — |
| Set `pass` on a review item | **Named human, with date and hashes** | No | No: records "no finding raised" (D13) | No |
| Confirm a fix against the new bytes | May | No | Yes | No |
| Reject a reviewer-raised finding as a non-issue | Yes | No | Proposes, with rationale | No |
| Waive, defer, accept a deviation | **Only the owner** (reason, `authorized_by`, date) | No | No | No |
| Confirm stackup, impedance, capability | No | No | No | **Yes; until then the value is an estimate** |
| Raise a query or capability objection | — | Records it as a finding, message hash-bound | — | Yes |
| Stage decision; release; order | **Only the owner** | No | Recommends | No |

- **Which agent am I?** The task assigns the role. The stage record names `author_session` and `reviewer_session`. Default: a session that changed any design or specification byte for stage X may not write the review record for X or confirm a fix for X.
- **Independence.** A design-control regulation (used as a model) and the space review standard both ask for a reviewer without direct responsibility. Regulator guidance accepts a fresh perspective where full independence is impossible. A separate agent session is cheap here, so the stricter form is proposed (D11). When the owner authored a stage, the reviewing agent's report is the independent view.
- **Transcription.** An agent may write down an owner decision only with the owner's verbatim words, their date and `transcribed_by: agent` (D9).
- The inherited doctrine names an "Engineer" distinct from agent and user. Only agents and the owner exist. Technical dispositions are prepared by the reviewing agent and decided by the owner (D14).
- Defect counts are never used to judge an author, human or agent. It suppresses reporting.

## 4. The project specification

### 4.1 What it is

- It states needs and constraints, not the solution. A fixed design choice ("use part X") is allowed only as `kind: constraint` with a rationale.
- It is the single reference for acceptance of the design and of the built board.
- It is owner-approved, under revision control and hash-bound.
- It is not a chat request, a README paragraph, a status log, or a constant inside a component record or tool code.

### 4.2 Where it lives in a data-only project

External projects hold data only (`docs/data-only-projects.md`). These files are data. Not verified here: that the project-data audit accepts them.

| Item | Proposed location | Written by |
|---|---|---|
| The baselined specification | `<project>/spec/project-spec.yaml` | Changes only by an owner act (4.6) |
| Acceptance record | `spec/baselines/r<n>.yaml`: revision, `spec_sha256`, `authorized_by`, date, `current_stage`, `profile`, owner-sheet path and sha256 | `authorized_by` typed or dictated by the owner for that sha256 |
| Agent proposals | `spec/drafts/` (4.7) | Agents |
| Rulings | `spec/rulings.yaml`: waivers, accepted deviations, deferrals. Each has row ID, reason, `authorized_by`, date | Owner; agent transcribes |
| Referenced originals | `spec/refs/`: interface documents, drawings, fabricator capability sheet, each listed with sha256 | Owner |
| Change records | `spec/changes/r<n>.yaml` | Agent drafts, owner signs |
| Review records | `spec/review/`: review-item registry, allocation table, coverage matrix, stage records, bring-up sheet, measurements | Agents and tools (D10) |

- The file is not called `waivers.yaml`. The fab gate loads a file of that name beside the synthesis spec and refuses any entry outside N1–N5 with exit `2` (D24).
- **Binding to the review.** The source loader accepts a role `specification: {path, sha256}` today. The publisher writes `review-source.json` itself from a fixed role list and overwrites it on every publication, so a hand-added role does not survive. Until adoption step 7 the baseline record and each stage record name the specification sha256, and the review fingerprint does **not** include it.
- Root-level files in trial projects were found stale. The specification is referenced from the current-review pointer and the source file it names, once step 7 exists.
- Validation code lives in this repository under `src/`. No script is placed in the project.

### 4.3 Sections

Every section exists in the file. Its state is `filled`, `open` or `not_applicable`. The template sets every untouched section to `open` with one TBD row, lead owner. Only the owner rules `not_applicable`, with a one-line reason. One baseline signature covers all rulings in that revision. Sections marked * must be ruled in the first sitting; the rest may stay open.

No authoritative PCB-level template was found. The list is assembled from what checklists, design standards and the predecessor's findings consume. It is an owner decision (D3).

| # | Section | What belongs there |
|---|---|---|
| 1* | Purpose, scope, context, heritage | What the board is for; the system around it; non-goals; the design it derives from and its known problems (delta form allowed) |
| 2 | Functions and operating modes | Each function as a block; modes and states; counts and groups |
| 3* | External interfaces | Connector, pin, signal, level, direction, mating part, as a machine-readable table that can be diffed against the netlist |
| 4* | Power | Input range and source limits; rails with tolerance; per-rail load; total budget; sequencing; startup |
| 5 | Electrical performance | Data rates, accuracy, noise, bandwidth, timing budgets |
| 6 | Protection, fault and default states | Behaviour at reset, on miswiring, on overload; what must hold without firmware |
| 7 | Isolation, grounding, working voltages | Voltage per net group; isolation boundaries; creepage and clearance targets |
| 8 | Currents and thermal | Maximum continuous current and allowed temperature rise per interface or rail; dissipation limits |
| 9 | Signal integrity classes | Controlled-impedance nets and targets, pairs, length or skew limits |
| 10* | Mechanical | Outline, mounting holes with head and keep-out sizes, height limits, connector positions, enclosure reference |
| 11 | Environment | Temperature, humidity, altitude, vibration, coating |
| 12 | Regulatory and claims not made | EMC, safety, substance rules; the explicit list of claims this project does **not** make |
| 13* | Manufacturing | Performance class, acceptance standard if any, fabricator and capability profile, layer count and roles, stackup, thickness, finish, assembly process, land-pattern density |
| 14 | Component policy | Preferred packages, forbidden substitutions, second-source rule, derating policy |
| 15 | Reliability and consequences of failure | Service life, duty; what happens if the board fails; what must fail safe |
| 16 | Test and bring-up | Test access; programming and debug access; expected values at first power-up |
| 17 | Firmware / software contract | Pin map, default states and timing the software relies on |
| 18 | Identity and labelling | Revision marking, silkscreen purpose rules |
| 19 | Route-quality budgets | Detour and via budgets for this board, or the ruling "tool default accepted" |
| 20 | Variants | Population variants and what differs |
| 21 | Project constraints and deliverables | Cost target, quantity, schedule, deliverables. Rows are `kind: constraint`, method `R`, judged at RS2b and RS8 |
| 22* | Acceptance criteria | Table "check → required evidence". For powered work, an ordered ladder that stops at the first discrepancy |
| 23 | Assumptions and open items | Every TBD and TBR in one table (4.5) |
| 24 | References | Each with revision or access date, and sha256 where a file exists |

A specification without sections 1 and 3 fails RS0 outright. Even the smallest projects surveyed write those two down.

### 4.4 The shape of one requirement

| Field | Content |
|---|---|
| `id` | Project-scoped, stable, never reused (`REQ-PWR-001`) |
| `kind` | `requirement` / `design_target` / `constraint`: what sort of statement it is |
| `statement` | One sentence, one obligation. MUST rows say "shall"; NICE rows say "should". EARS patterns recommended (ubiquitous, while, when, where, if-then) |
| `value` | One layout: `min`, `max`, `nominal`, `tolerance`, `unit` |
| `conditions` | Mode, ambient, load under which the value applies |
| `rationale` | Why it exists |
| `source` | `origin` (`stated-by-owner` / `derived` / `recovered-from-design` / `proposed-by-agent`), who, date, reference ID |
| `parents` | Requirement IDs it derives from. Per-component limits cite a parent |
| `priority` | `MUST` / `NICE`. NICE never blocks a stage |
| `verification` | A list. Each entry has `method`, `stage`, `bound`, `criterion` (what result counts as pass) |
| `status` | `proposed` / `approved` / `tbd` / `tbr` / `superseded` / `rejected`: the owner's ruling |
| `open` | For `tbd`/`tbr`: closing condition, lead, due stage; for `tbr` also the estimate and its outside source |
| `allocated_to` | Design elements. Filled at RS1, outside the fingerprint |

**Methods** (D5):

| Code | Method | Closes |
|---|---|---|
| `R` | Review of design: CAD and documents, by a tool check or a person | Before fabrication |
| `A` | Analysis: calculation or estimate | Before fabrication |
| `I` | Inspection of the built board | RS9 only |
| `D` | Demonstration on the built board | RS9 only |
| `T` | Test on the built board | RS9 only |

**Binding kinds** (`bound`), exactly one per entry:

| Kind | Who sets the verdict |
|---|---|
| `check: <clause or detector ID>` | The tool. The ID must exist in `checks/registry.yaml` or the gate's clause list |
| `review_item: <RI-id>` | A person. The registry `spec/review/review-items.yaml` holds question, what to open, evidence required (located note, screenshot hash, measurement), who may answer, and stage |
| `not_verified: <reason>` | Nobody. An honest statement that no check exists |

Rules:

- Only `approved` requirements can produce `pass`. `proposed`, `tbd` and `tbr` rows report `not_verified`.
- `kind`, `origin` and `status` are independent. Transitions: `proposed → approved / tbd / tbr / rejected` by the owner through a baseline; `approved → superseded` through a change record. "Assumption" means any row that is not `approved`.
- A verification entry with no `bound` is a finding ("uncovered requirement"). A name with no detector is an assertion.
- A review item with no recorded answer on the current hashes is `not_verified`. An answer without its evidence is not an answer. Until step 9b every review-item binding is answered by hand in the stage record.
- The binding itself is reviewed at RS0. A bound check that does not exercise the requirement is false coverage.
- A MUST requirement closed by `R` or `A` only carries a one-line residual-risk note, shown to the owner at RS8.
- Banned in statements: "robust", "adequate", "sufficient", "where possible", "etc.", "and/or", "minimise" without a number.
- Requirements name interfaces and functions, not design elements. A net class is assigned by the party being checked.
- Circuit requirement, selected-part rating and measured qualification are three separate records.

### 4.5 TBD and TBR

- **TBD**: the value is unknown and no number is written. **TBR**: an estimate is given and confidence is low.
- An agent may write a TBR estimate only with a cited source that is neither the design nor its own judgement (datasheet, drawing, owner quote). Otherwise the row is TBD. An agent-written TBR is `proposed` until the owner accepts it as TBR.
- Each carries lead, closing condition and due stage. All are listed at the top of every stage record.
- A check computed on a TBR value reports `not_verified` and labels the number "computed on estimate REQ-x". Design work may continue. That is recorded risk, not approval.
- An item still open at its due stage blocks that stage's "go" until the owner closes it or re-dates it with a reason.

### 4.6 Baseline and change

| Step | Rule |
|---|---|
| Baseline | The owner accepts revision `n` by its sha256 in `spec/baselines/r<n>.yaml`. The specification file does not contain its own acceptance |
| Requirement fingerprint | sha256 over every field that decides the verdict: id, statement, value, conditions, priority, parents, verification entries (method, stage, bound, criterion). Each matrix row stores the fingerprint it was judged against |
| Change record | The agent drafts it from the revision diff: IDs touched, old and new text, fingerprints that moved, rows and gates re-opened (7.4), effect on boards already built. The owner supplies reason and signature |
| Diff | Each revision is diffed against the previous one, as the fab gate diffs the rule set. A relaxed value shows as a relaxed value. Section rulings and `rulings.yaml` are diffed too |
| Never | A requirement, tolerance, method, binding, priority or status changed by any agent. Agents draft; the owner applies |
| Conversation | A decision made in conversation is written into a change record, with date and decider, **before** it is applied to CAD |

### 4.7 Deriving a specification for an existing design

Most projects here start from an existing design. The procedure:

1. **As-built observations.** The authoring agent writes `spec/drafts/as-built-r<n>.yaml`: observation, value, source report and sha256. Sources are existing outputs only: the DRC and ERC reports in the current preparation, the rule-profile check, the netlist export. Anything else is written "not extracted". Nothing is read by eye and called evidence. A new extractor is code in `src/`. These are facts about the design, not requirements.
2. **Collect intent** from where it lives (agent rule files, decision ledgers, status logs, change plans, fab notes, reviewer notes), recording the source of each item.
3. **Draft.** The agent writes `spec/drafts/project-spec-r<n>-draft.yaml`. Every row is `proposed`. Sections with no recoverable intent stay `open` with a TBD row. Nothing is invented.
4. **Lint by hand.** A reviewing session checks the draft against RS0's list and writes `spec/drafts/lint-r<n>.md`.
5. **Owner sheet.** The agent writes `spec/drafts/owner-pass-r<n>.md`, one table. Columns: ID, statement, value, where it came from, as-built evidence, decision (confirm / correct to ___ / reject / TBD / not applicable), owner's source or reason. Rows for the * sections and for the design's current stage come first. One sitting is capped (D7); the rest stay `proposed`. The decision column is never pre-filled.
6. **Owner marks the sheet.** The agent transcribes the marks and records `transcribed_from: {path, sha256}` per row. It writes no decision the sheet does not contain.
7. **Owner accepts the resulting file by its sha256** in the baseline record. This is the only act that makes rows `approved`.

The guard against circularity: a requirement recovered from the design and verified against the same design proves nothing. For `recovered-from-design` rows a bare "confirm" yields `kind: design_target`. The row becomes a `requirement` only when the owner's "source or reason" column says why this number: fabricator sheet, enclosure, load, datasheet.

### 4.8 Worked example (generic)

```yaml
schema_version: 1
kind: project_specification
project: example-io-board
revision: 2                      # acceptance is in spec/baselines/r2.yaml
references:
  - {id: REF-SUP, path: refs/supply.pdf, sha256: "<hash>", revision: "C"}
  - {id: REF-ENC, path: refs/enclosure.step, sha256: "<hash>", revision: "3"}
sections:                        # one entry per section of 4.3; default state is open
  - {n: 3, name: external_interfaces, state: filled}
  - {n: 9, name: signal_integrity, state: not_applicable,
     ruling: {reason: "No interface above 1 Mbit/s.", authorized_by: "<owner>", date: "2026-11-18"}}
  - {n: 11, name: environment, state: open, open_items: [REQ-ENV-005]}
interfaces:
  - id: IF-OUT
    connector: J2
    pins: [{pin: 1, signal: OUT1, direction: out, level: "24 V"},
           {pin: 2, signal: OUT2, direction: out, level: "24 V"}]
requirements:
  - id: REQ-IF-001
    kind: requirement
    statement: "The board shall present the signals of table IF-OUT on connector J2 pin for pin."
    rationale: "The mating harness is fixed."
    source: {origin: stated-by-owner, by: "<owner>", date: "2026-11-18"}
    priority: MUST
    verification:
      - {method: R, stage: RS3, bound: {review_item: RI-IF-001-a}, criterion: "netlist pin-to-net equals IF-OUT"}
    status: approved

  - id: REQ-PWR-001
    kind: requirement
    statement: "While the supply voltage at the input connector is between 20.4 V and 28.8 V, the board shall meet all requirements of sections 4 and 5."
    value: {min: 20.4, max: 28.8, nominal: 24, unit: V}
    rationale: "Machine supply; range per the supply's datasheet."
    source: {origin: stated-by-owner, by: "<owner>", date: "2026-11-18", ref: REF-SUP}
    priority: MUST
    verification:
      - {method: R, stage: RS2b, bound: {review_item: RI-PWR-001-a}, criterion: "every input-rail part limit cites this row and covers 28.8 V"}
      - {method: T, stage: RS9, bound: {review_item: RI-PWR-001-t}, criterion: "acceptance ladder passes at 20.4 V and 28.8 V"}
    status: approved

  - id: REQ-CUR-002
    kind: requirement
    statement: "Each output of table IF-OUT shall carry at least 2.0 A continuous."
    value: {min: 2.0, unit: A}
    conditions: {load: "all outputs at once", ambient: REQ-ENV-005, conductor_rise_max_K: 20}
    rationale: "Worst-case load per output plus margin."
    source: {origin: stated-by-owner, by: "<owner>", date: "2026-11-18"}
    priority: MUST
    verification:
      - {method: A, stage: RS6, bound: {not_verified: "N2_ampacity has no detector and reads no declared current (gap 11)"}}
      - {method: T, stage: RS9, bound: {review_item: RI-CUR-002-t}, criterion: "rise at 2.0 A on all outputs is at most 20 K"}
    status: approved

  - id: REQ-MEC-003
    kind: requirement
    statement: "No component body, pad or courtyard on the top or bottom side shall lie within a circle of 5.0 mm diameter concentric with each mounting hole."
    value: {min: 5.0, unit: mm}
    rationale: "Screw head diameter, not drill diameter."
    source: {origin: stated-by-owner, by: "<owner>", date: "2026-11-18", ref: REF-ENC}
    priority: MUST
    verification:
      - {method: R, stage: RS4, bound: {review_item: RI-MEC-003-a}, criterion: "no object inside any circle; located note per hole"}
    status: approved

  - id: REQ-ENV-005
    kind: requirement
    statement: "While the ambient temperature is within the stated range, the board shall meet all requirements of sections 4 and 5."
    rationale: "Needed for derating at RS2b and for REQ-CUR-002."
    source: {origin: proposed-by-agent, date: "2026-11-19"}
    priority: MUST
    verification:
      - {method: R, stage: RS2b, bound: {not_verified: "value not stated"}}
      - {method: T, stage: RS9, bound: {not_verified: "value not stated"}}
    status: tbd                  # no number: the agent has no outside source for one
    open: {closes_when: "owner states the installation ambient range", lead: owner, due_stage: RS2b}
```

Reading it:

- `REQ-CUR-002` reports `not_verified` today. After adoption step 10 it can become `fail`. It becomes `pass` only once the fabricator has confirmed copper weight.
- The section 9 ruling is recorded now. It reaches the fab gate's N1 clause only after step 10, and then as `waived`, never `pass`.
- `REQ-ENV-005` is a gap and is shown as one. Every row that depends on it is `not_verified`.
- A component limit is a separate row with `origin: derived` and `parents: [REQ-PWR-001]`.

## 5. The review stages

Stage IDs use the prefix `RS`. Plain `R0` already means two other things here: "rule set not relaxed" in the fab gate and "Source and identity" in the playground policy (D2).

- **Kept:** gates G0–G6 with their evidence lists and reopen matrix; the failure-mode registry (clauses F0–F9 and `R0_rule_set`); the gate's estimate clauses N1–N5 and their waiver file; the findings queue with owners, Ignore and successor transfer; the six-step checklist; the product ledger; the review page; immutable preparations plus one mutable pointer; data-only projects. G1 open still blocks G3 and G4.
- **Added:** RS0 and RS1 ahead of G0; the `specification` input role; review items; the coverage matrix; a `requirement` field on findings; a `requirement_gap` finding kind; reopen rows for specification changes.
- **Changed (each needs its own owner decision):** generated review items appear as a second checklist list beside the six fixed steps (D18); tool-capability rows are shown apart from board-requirement rows (D17); an Ignore message picks a requirement ID or "no requirement covers this" from a list, per batch.

### 5.0 Joining with an existing design

1. Retroactive RS0 (4.7) is the only mandatory first step.
2. The owner declares the design's stage in the baseline record (`current_stage: RS5`).
3. Each earlier stage gets one catch-up record marked `not_held`. Its rows are judged in one catch-up pass by a reviewing session against the current bytes. They do not block.
4. Design work on the current stage continues while RS0 is drafted. This is recorded as risk (D8).
5. A stage decision is per specification revision and per stage. It is not per snapshot or preparation.

### 5.1 Stage table (in execution order)

| Stage | Name | Judged against the project specification | Judged against generic rules / doctrine | Gate | State today |
|---|---|---|---|---|---|
| RS0 | Specification review | The specification itself: complete, verifiable, consistent, bindings honest | Requirement-quality lint | none; precedes G0 | missing |
| RS1 | Architecture and intent | Every function and interface allocated to a block; power tree vs budget; nets needing constraints named | Block-level practice | none | missing |
| RS2a | Key parts | Parts that fix the architecture, against sections 4–8, 14, 21 | Datasheets, vendor design checklists, errata collected | G1 (start) | queue only |
| RS3 | Schematic | Functions present; pin table vs netlist; rails, sequencing, protection, default states, test access | ERC with no exclusions or severity changes; source parity; symbol pins vs datasheet | G2 (schematic checks) | checks built; process provisional |
| RS2b | Component contract | Each per-reference limit cites a parent requirement; ambient and maximum voltage come from sections 8 and 11; cost and second source | Ratings, derating, exact part identity | G1 | contract missing |
| RS4 | Placement | Outline, mounting keep-outs (head size), height, connector positions, isolation zones | Courtyards, body clearance, orientation marks, fiducials, decoupling locality | G2 | partly built |
| RS5 | Routing and layout | Layer roles, width per current, route-quality budgets (section 19) | Fresh DRC with refill and parity; rule profile; route-quality filter | G2 | DRC built; budgets are tool defaults |
| RS6 | Verification and physics | Ampacity, impedance, thermal, mechanical fit against stated values | Estimate clauses N1–N5; the owner's final review in the editor | G2, G3 | N clauses fixed `not_verified` |
| RS7 | Fabrication and assembly outputs | Fab notes equal section 13; BOM and placement match the variant | Clauses F0–F9, `R0_rule_set`; export consistency | G4 | built for synthesised boards only |
| RS8 | Release | Release criterion (below) | Package completeness, identity, test plan | G5, G6 (order) | doctrine only |
| RS9 | Post-fab feedback | Measured values vs acceptance criteria; owner's validation | Bring-up procedure; acceptance standard if section 13 names one | G6 (qualification) | doctrine only |

G0's hash binding is re-checked at every stage entry, with the specification as one more input. G0's other evidence (intake receipt, one revision identity) is unchanged and still missing as mechanism.

### 5.2 Common to every stage

- **Who acts:** the authoring agent prepares the inputs. A different session reviews. The owner decides.
- **Entry:** inputs hash-bound; open TBD/TBR listed. Work may start while an earlier stage is open. Results are then provisional and the decision cannot be "go". If entry fails, the record says one of: redefine the review, corrective action, postpone.
- **Decision:** go (with the listed liens) or hold (with a one-line condition), by the owner. A "go" never rewrites an exit code.
- **Scope:** the record states what was covered. The rest is `not_verified`.
- **Merging** stages is allowed and recorded. A merge never removes a gate's evidence list. **Skipping** a stage means its rows stay `not_verified`.
- **Small-board profile** (D20), recorded once as `profile: small` in the baseline record: A = RS0+RS1; B = RS2a+RS3+RS2b; C = RS4–RS8, ending in the release record; D = RS9.

**Stage record** — `spec/review/<stage>-r<spec rev>-<board sha12>.yaml`, one per stage decision:

| Field | Content |
|---|---|
| Identity | Stage, date, specification revision and sha256, board and schematic sha256, rule-set hash, tool and checklist-definition versions |
| People | `author_session`, `reviewer_session`, named human for signed items |
| Scope | What was covered; open TBD/TBR |
| Results | Matrix snapshot for this stage; findings with dispositions; counts per verdict. Hand-made records say "manual, not tool-verified" |
| Decision | go / hold, `authorized_by`, date; liens with item, lead, due stage |

Other records, all under `spec/review/`: `review-items.yaml`, `allocation.yaml`, `coverage-matrix.yaml`, `bring-up-r<n>.yaml`, `measurements/`.

### RS0 — Specification review
- **Entry / inputs:** a draft exists; referenced originals; previous revision if any.
- **Automated today:** none. A reviewing session lints by hand until step 6: schema, unique IDs, value with tolerance where quantitative, rationale, source, verification entries with bindings that resolve, banned words, every section in a state, diff against the previous revision.
- **Human (owner):** is this what I need (validation)? Are the open items acceptable to start with? Marks the owner sheet.
- **Exit:** the owner accepts the revision by sha256.
- **Record:** baseline record, lint report, open-items table.

### RS1 — Architecture and intent
- **Entry / inputs:** RS0 go; block diagram, power tree and interface list as data. For an existing design these are as-built observations and the allocation is marked `recovered`.
- **Automated today:** none.
- **Human (owner):** confirms the section 3 pin table, the power budget and the net-to-interface mapping.
- **Exit:** no MUST requirement unallocated, or it is listed as a finding. Reverse check (6.4) done.
- **Record:** `allocation.yaml` (requirement → design element), written by the authoring agent and checked by the reviewing agent.

### RS2a — Key parts
- **Entry / inputs:** RS1 go; candidate parts; datasheets, vendor checklists and errata with hashes.
- **Automated today:** none.
- **Human (owner):** rules on single-source parts and substitutions.
- **Exit:** each architecture-fixing part has evidence against its parent requirements, or is listed.
- **Record:** selection review record (start of G1 evidence).

### RS3 — Schematic
- **Entry / inputs:** RS2a go; schematic hash; ERC report; netlist.
- **Automated today:** the schematic review command: every sheet exported, ERC without exclusions, source terminal parity.
- **Human:** reads every sheet; writes located notes; dispositions each ERC finding; answers the pin-table review item.
- **Exit:** no open major finding. The schematic is signed off as the basis for layout. A pin swap during layout re-opens this stage.
- **Record:** stage record bound to specification and schematic hashes.

### RS2b — Component contract
- **Entry / inputs:** RS3 go; populated references; component contract.
- **Automated today:** none (the review page shows a queue with empty limits).
- **Human:** answers the limit review items; the owner rules on exceptions.
- **Exit:** every populated reference has limits with a parent, evidence and no open issue, or is listed.
- **Record:** component contract and selection review record (G1).

### RS4 — Placement
- **Entry / inputs:** RS3 and RS2b go; board hash; mechanical references.
- **Automated today:** courtyard and clearance rows inside DRC. No keep-out check against head size exists.
- **Human:** fit against the enclosure; access for cables and tools. Doctrine: pair the placement with a scoped routing trial, because component fit alone does not establish routing.
- **Exit:** every mechanical row is `pass`, `fail` or `not_verified`.
- **Record:** stage record.

### RS5 — Routing and layout
- **Entry / inputs:** RS4 go; layer roles and rule profile stated in section 13; board hash; rule-set hash; rule-profile record.
- **Automated today:** fresh DRC with zones refilled and schematic parity; the route-quality filter. The rule-profile check exists but no review reads it. The 1.5× / 2 mm detour heuristic is a filter, not a requirement, unless section 19 adopts it.
- **Human:** findings triage on the review page.
- **Exit:** no unconnected item; every DRC finding fixed or carrying a disposition note; every tool exclusion and severity change matches a rulings entry. The engine caps DRC lists, so a count is a lower bound.
- **Record:** stage record; the hashed DRC report.

### RS6 — Verification and physics
- **Entry / inputs:** RS5 go; stackup record; fabricator confirmation if any.
- **Automated today:** none that can pass. N1–N5 are fixed `not_verified`. The estimators feed no clause.
- **Human (owner):** the final review in the editor (G3): open the exact pair, refill, run ERC and DRC, inspect. Recorded with name, date and hashes.
- **Exit:** each N clause is `fail`, `waived` by the owner, or `not_verified`. It is `pass` only with a fabricator-confirmation record (6.3).
- **Record:** stage record; G3 protocol record.

### RS7 — Fabrication and assembly outputs
- **Entry / inputs:** RS6 go; G3 recorded; released board and schematic hashes; export set.
- **Automated today:** the fab gate, for boards built from a synthesis spec only. `F9_fabnotes` checks byte identity, not content. `F10_geometry` cannot fail.
- **Human:** visual check of the final files; fab notes against section 13.
- **Exit:** outputs regenerated from the released bytes after refill and fresh DRC; drill and copper exported together; the gate's exit code reported as it is.
- **Record:** fabrication manifest; stage record.

### RS8 — Release
- **Entry / inputs:** RS7 go; coverage matrix; bring-up sheet generated from sections 16 and 22 (expected / measured / verdict).
- **Automated today:** none.
- **Human (owner):** approves the release, and separately the order. Reads the residual-risk notes. Approval never follows changed bytes.
- **Exit — release criterion:** the review is complete (6.3). No major finding is open without an accepted deviation. Every MUST entry with method `R` or `A` is `pass` or `waived`. Every `I`/`D`/`T` entry is listed as a lien with its RS9 review item. The bring-up sheet is hash-bound.
- **Record:** release record: identity, hashes, matrix snapshot, liens.

### RS9 — Post-fab feedback
- **Entry / inputs:** received boards identified against the release record (revision marking, layer count, finish, variant); bring-up sheet approved by the owner; pre-power checks recorded.
- **Automated today:** none.
- **Human (owner):** validation in the intended installation. Anything the board should do that no requirement states is a `requirement_gap` and a proposed specification change, not a board finding.
- **Exit:** every `I`/`D`/`T` entry is `pass`, `fail` or `not_verified`. Owner decision: accept, new revision, or change record. A failed criterion never means a relaxed criterion.
- **Record:** measurement file with sha256, build identity, instruments used.

## 6. Traceability

### 6.1 The chain

```
requirement ──► design element ──► check or review item ──► evidence ──► verdict (+ owner mark)
REQ-MEC-003     mounting holes     RI-MEC-003-a              located notes   pass / fail /
                (allocation.yaml)  (method R, RS4)           + sha256s       not_verified / waived
```

Every link is recorded. A break anywhere is reported as a break.

### 6.2 The coverage matrix

`spec/review/coverage-matrix.yaml` has one row per (requirement, verification entry). It is the project-level instance of the release doctrine's evidence ledger. It reuses the product ledger's id / gate / statement / priority / evidence fields and its per-gate rendering. Its verdicts use the fab gate's words, not the ledger's build statuses.

| Column | Content |
|---|---|
| Requirement ID, fingerprint, priority | From the specification |
| Method, stage, gate | From the verification entry |
| Design element | From the allocation. Empty after RS1 is a finding (unallocated requirement) |
| Bound check or review item | Clause, detector or `RI-` ID |
| Evidence | Report path and sha256, plus the input hashes it was made about |
| Verdict | `pass` / `fail` / `not_verified` / `waived` |
| Owner mark | none / `accepted_deviation` / `deferred` to a stage, with the rulings entry |
| Residual-risk note | For MUST rows closed by `R` or `A` only |

Trust a row only if its fingerprint and input hashes match the current bytes. Compare hashes, never timestamps. Counting covered rows is not evidence; read the bindings.

### 6.3 Verdicts, exit code, and "review complete"

| Verdict | Meaning | Set by | Exit |
|---|---|---|---|
| `pass` | The bound check ran on the current bytes and passed, or a named human signed the review item | Tool, or human with evidence | `0` |
| `fail` | A non-conformance: an open finding | Tool, reviewing agent or human | `5` |
| `not_verified` | Not checked, check missing, input missing, or the requirement is not `approved` | Tool or reviewer | `6` |
| `waived` | A `not_verified` **estimate** row accepted by the owner | Owner | `0` |

- **Exit code of a stage:** `5` if any in-scope row is `fail`; otherwise `6` if any is `not_verified`; otherwise `0`. This is the fab gate's order. `2` is for tooling failure only: unreadable specification, a declared hash that moved, a missing tool.
- **In scope:** entries whose stage is the current one or earlier. Later entries, including all `I`/`D`/`T` entries before RS9, are listed as "out of scope for this stage" with their count. They need no per-row owner act (D15).
- **Owner marks never change a verdict or an exit code.** A deferred `fail` still exits `5`. A deferred `not_verified` still exits `6`. An accepted deviation stays `fail` (D12). The marks only decide whether the owner may say "go with liens".
- **Waivable** rows are those bound to an estimate clause, as in the fab gate today. A row that is `not_verified` because a check did not run, an input is missing, or the requirement is not approved is not waivable. It closes by running the check or by an owner-approved requirement.
- **Estimates:** an analysis on an unconfirmed stackup, copper weight or thermal environment can produce `fail`. It never produces `pass`. It stays `not_verified`, with the estimate recorded, until a fabricator-confirmation record with sha256 is an input, or the owner waives it.
- A section ruled `not_applicable` creates no rows. Where an estimate clause is concerned, the gate reports it `waived`.

**Review complete** is a separate yes/no, decidable from files. All of these must hold:

1. The stage record's specification sha256 equals the baseline record's. After step 7, the `specification` role says the same.
2. The matrix has exactly one row per verification entry in that specification, and each stored fingerprint equals the recomputed one.
3. No requirement has status `proposed`: the owner has ruled on every candidate.
4. Every `bound` resolves: to an existing clause or detector ID, to a review item with a record (session, evidence, input hashes), or to an explicit `not_verified` reason.
5. Every section has a state. Every `not_applicable` has a ruling.
6. Every row's evidence hashes equal the current input hashes.
7. Every `waived`, deferred or accepted-deviation row points at a rulings entry with reason, `authorized_by` and date.

Complete does not mean passed: a complete review can exit `5` or `6`. Incomplete is reported as `6` at best, never `0`.

### 6.4 Reverse check

At RS1, RS3 and RS5 the reviewing agent lists what no requirement or named rule source accounts for: connectors, sheets or blocks, net classes, rule-set values, tool exclusions. Each becomes a `requirement_gap` or a recommendation to remove. This makes inherited rule values and unrequired functions visible.

## 7. Findings

### 7.1 Classification

| Kind | Severity | Definition | Blocks the stage |
|---|---|---|---|
| Non-conformance | Major | Violates a MUST requirement or a mandatory rule (ERC/DRC error, fabricator capability, datasheet absolute maximum) | Yes |
| Non-conformance | Minor | Violates a NICE requirement, a guideline or a doctrine preference; function and manufacturability unaffected | No |
| Non-conformance | Clerical | Labels, text, records | No |
| `requirement_gap` | — | A check needed a value the specification does not state, or a design element has no requirement behind it | Its row is `not_verified` |
| Recommendation | — | Cites no requirement, rule or stage objective | No; not a finding |

The severity scheme is adapted by analogy from software-inspection and space-review sources.

A finding records: ID, stage, design and specification hashes, location, basis, `requirement` (the ID, where one applies), description, evidence, kind, severity, originator, recommended resolution. `stable_key` is requirement ID plus design element (`REQ-CUR-002/net:<name>`). The transfer keys a finding on kind and `stable_key`, so the requirement ID alone would collide.

### 7.2 Disposition

| Disposition | Who | Applies to | Effect on verdict and exit code |
|---|---|---|---|
| Fix | Authoring agent or owner | Any `fail` | None until new bytes are checked |
| Reject as non-issue | Owner; reviewing agent proposes | **Reviewer-raised findings only** | The finding is closed with its rationale |
| Waive | Owner | `not_verified` estimate rows | `waived`, `0` |
| Accept deviation (D12) | Owner; names the bytes it covers | One located `fail` | None: stays `fail`, `5` |
| Defer | Owner; target stage, reason | `fail` or `not_verified` | None |

- A finding raised by a detector or gate clause cannot be rejected. It stays in the report and in the exit code until the bytes change. The owner can record a disposition note beside it, nothing more.
- A real non-conformance is fixed in the design, or the owner changes the requirement through a change record.
- **Ignore** on the review page stays list triage. It is not an exclusion, a waiver or a disposition.
- Every tool exclusion and every rule-severity change MUST match an accepted-deviation entry. An exclusion with an empty comment is an undocumented one.

### 7.3 Closure evidence

- A fix closes when the reviewer (not the author) confirms it on the new hash, or the detector no longer raises it on the new bytes. If the report for that finding type sits at its cap, absence proves nothing and the row stays open.
- Non-trivial rework is re-reviewed.
- A stage is not "go" while a major finding is open without an owner mark and a lien.

### 7.4 Re-open rules

The existing matrix is kept. Rows marked *proposed* are added. When a gate re-opens, previous decisions and reports are preserved. Every CAD correction needs the next revision and a fresh human review.

| Change | Re-opens |
|---|---|
| Requirement fingerprint changed (*proposed*) | Its matrix rows, its children, and every gate those rows are judged at. Sign-offs keyed on the old specification hash are void |
| Requirement added (*proposed*) | New rows start `not_verified`; RS1 allocation re-opens |
| Requirement removed or superseded (*proposed*) | Design elements traced only to it are listed as orphans (6.4) |
| `rulings.yaml` or a section ruling changed (*proposed*) | The rows it touches; the diff is shown to the owner |
| Part, package or population choice | G1–G5 (existing) |
| Copper, placement or library | G2–G5 (existing) |
| New production bytes | G4–G5 (existing) |
| Supplier substitution | The checks it touches (existing) |
| Rule set or rule profile changed (*proposed*) | All DRC-based rows. A relaxation is an `R0_rule_set` finding (exit `5`) on the run where it appears and is not waivable. A profile change is a human act recorded by the rule-profile tool and is judged against the capability stated in section 13 |
| Tool, detector or checklist definition changed (*proposed*) | Rows whose evidence that tool produced are re-run; old evidence is not reused |

After a full review has set a baseline for a stage, later CAD changes are reviewed as a delta bound to (old hash, new hash). A new specification revision requires a full pass over the affected rows.

## 8. Gap analysis

"Missing" means no place exists. "Ignored" means a place exists and nothing consumes it. The last column names the adoption step that closes the row.

| # | Need | Today | Kind | File or mechanism | Step |
|---|---|---|---|---|---|
| 1 | A requirement stage before identity | The first gate is "Source and identity" in every vocabulary | Missing | `skills/hardware-release/references/release-gates.md`; `review/playground.py` | 3 |
| 2 | Project specification as artifact | No such concept in docs, skills or code; none in sampled trial projects (filename search) | Missing | — | 2–3 |
| 3 | Specification as mandatory, hash-bound input | Only `board` and `schematic` are required roles | Missing | `review/build.py` | 7 |
| 4 | A data-side place to declare it | `review-source.json` and the policy are tool-written and overwritten on each publication; `missing_inputs` is hard-coded empty | Missing | `review/playground.py` | 7 |
| 5 | Enforce required inputs | Policy field `required_inputs` is accepted and used nowhere | Ignored | `review/build.py` | 7 |
| 6 | Evidence bound to the specification hash | `evidence_binding` is closed to two hashes by set equality; the checklist key likewise | Missing | `review/build.py`, `review/checklist.py` | 7 |
| 7 | Board requirements per gate | Gate pages show the **tool's** unbuilt features: 35 of the 37 to 39 checks in sampled reviews | Ignored | `review/prepare.py`, `product_ledger.json` | 8 |
| 8 | Absent requirement reported | `requirement_gap` was seen only in older external trial data, never in this repository | Missing | finding kinds in `review/` | 8 |
| 9 | Structured open items | `missing_inputs` is free text and affects no gate | Ignored | `review/prepare.py`, `review/page.py` | 8 |
| 10 | Per-project review items | Six steps are a code constant naming a supplier and one product's items; never completed in any database read | Ignored | `review/assets/preparation_renderer.js`, `review/checklist.py` | 9b |
| 11 | Impedance, currents, thermal inputs | N1–N3 are constants; no registry entry, no detector, no input; estimators imported only by tests | Missing | `fab/gate.py`, `fab/derate.py`, `fab/stackup.py`, `checks/registry.yaml` | 10 |
| 12 | Mechanical envelope and keep-outs | N5 is constant; "the specified hole clearance" has no home; one recorded keep-out failure | Missing | `fab/gate.py`, `skills/review-artifact-verification/SKILL.md` | not planned |
| 13 | Rule set justified by capability | The first run records whatever rules exist as the baseline | Missing | `fab/gate.py` (`R0_rule_set`) | 10 (partly) |
| 14 | Rule-profile record in the review | The record exists; no review or gate check reads it | Ignored | `rules.py`, `rule_profiles.json` | 10 |
| 15 | Fab notes compared with the design | Byte identity only; the repository's own example states values the generated board does not use | Ignored | `fab/gate.py` (`F9_fabnotes`), `synth/board.py` | 10 |
| 16 | Route-quality budgets per board | Tool defaults; the tool specification asks for board-specific budgets | Missing | `verify/route_quality.py`, `docs/product-spec.md` | not planned (D21) |
| 17 | Requirements captured during a change | A revision recipe holds a connector contract and open requirements; no later stage reads them | Ignored | `review/schematic_revision.py`, `docs/schematic-revisions.md` | not planned |
| 18 | Project requirements out of tool code | One project's open items are string literals added to every published revision | Ignored | `review/schematic_revision.py` | 8 |
| 19 | Component limits with a parent | Queue rows carry empty limits; component contract missing | Missing | `review/page.py` | not planned |
| 20 | A disposition between Ignore and waiver | Only active / ignored; waivers cover N1–N5 only | Missing | `review/tasks.py`, `fab/gate.py` | 9a, 11 |
| 21 | Human decisions in the evidence chain | Ignore reasons, instructions and checklist answers live in an unhashed local database | Missing | `review/tasks.py` | 11 |
| 22 | Fab gate on imported boards | The gate builds its own board; mode `fresh_gate` is used by no shipped policy | Ignored | `fab/gate.py`, `review/checks.py` | not planned (D22) |
| 23 | Tooling failure kept apart | `fresh_gate` maps every gate exit other than `0` and `6` to "failed", so `2` collapses into `5` | Defect | `review/checks.py` | 10 |
| 24 | A clause that can fail | `F10_geometry` is set to pass unconditionally | Defect | `fab/gate.py` | D25 |
| 25 | Stages G3–G6 as mechanism | Doctrine only | Missing | `skills/hardware-release/` | 12 (RS9 only) |
| 26 | One gate and status vocabulary | Three gate vocabularies, a colliding `R0`, four status sets | Conflict | `fab/gate.py`, `review/playground.py`, `review/prepare.py`, `review/state.py` | D2, D23 |
| 27 | One definition of done | Three different statements | Conflict | `fab/gate.py`, `docs/plan.md`, `docs/product-spec.md` | D22 |
| 28 | Role that writes the specification | The roles table has no such act | Missing | `docs/product-spec.md` | 1 |

## 9. Adoption plan

| Step | What | Doc or code | What it proves |
|---|---|---|---|
| 1 | Owner rules on D1–D11 only | Doc | Enough is decided to start |
| 2 | Specification template: the 4.3 sections and 4.4 fields as a commented YAML skeleton, every section `open` | Data | A person can fill the format in one sitting |
| 3 | **Retroactive RS0 on one real project** (4.7), by hand, with a separate session for the lint. The baseline record carries the sha256 | Data only, in `spec/` | Whether the section list fits; how many rows end `approved` vs TBD; the cost in owner time |
| 4 | Coverage matrix by hand for that project's current stage; one stage record | Data | Which existing checks really exercise a requirement; how many rows are `not_verified` for lack of a value |
| 5 | Owner reviews steps 3–4 and rules on D12–D26. **Stop here before any code** | Doc | The process is corrected by evidence, not by this draft |
| 6 | Schema, lint, fingerprint and matrix command | Code in `src/` | RS0 is repeatable; exit codes apply |
| 7 | (a) Publisher carries the `specification` role from project data; `required_inputs` enforced. (b) Schema version 2 of source and checklist with an optional specification hash; old records stay readable and are shown as "not bound to a specification". (c) Migration; old checklist answers are kept in history, not carried | Code | A changed specification voids old evidence, like a changed board |
| 8 | Requirement rows on gate pages, apart from tool-capability rows; a `requirement_gap` finding kind; project literals removed from tool code | Code | The reviewer sees what the board must do |
| 9 | (a) `requirement` field on findings; Ignore pick-list. (b) Generated review items as a second checklist list, with a parity-ledger entry | Code | Dispositions cite a basis; sign-off is per project |
| 10 | Fix the `fresh_gate` exit mapping; stated values into N1/N2; rulings reach the gate; rule-profile check in the review; fab notes vs section 13 | Code | Estimate clauses can `fail`. They `pass` only with fabricator confirmation; otherwise they stay `not_verified` |
| 11 | Specification rows in the reopen matrix; change-record format; reviewer decisions exported into a hash-referenced record | Doctrine + code | Requirement changes and human decisions are in the evidence chain |
| 12 | Bring-up sheet from the specification; RS9 return path | Code + data | The loop closes on measured hardware |

Steps 1–5 need no code. Doctrine changes under `skills/` are a separate, owner-authorised act; this document does not make them.

## 10. Decisions for the owner

**Needed before step 3**

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | Name and path | "Project specification", `spec/project-spec.yaml` | "Requirements baseline". Avoid "spec" and "ground truth"; both are taken |
| D2 | Stage IDs | `RS0`–`RS9`, mapped onto G0–G6 | Renumber the gates. Cleaner, but touches ported doctrine, ledger and tests |
| D3 | Section list | Use the 24 sections for the pilot; six must be ruled in the first sitting; revisit after step 5 | Only the six core sections. Faster; blank topics go unnoticed again |
| D4 | Format | Plain YAML in this repository's own schema | An external requirements tool. Fingerprints for free; a second status model and a dependency |
| D5 | Methods | `R/A/I/D/T`: review of design kept apart from inspection of the built board | `I/A/D/T` with "I" covering both. Fewer codes; hides what can close before fabrication |
| D6 | Review without a baseline | Allowed; every requirement-traced row is `not_verified` | Refused with exit `2`. Blocks every existing project on day one |
| D7 | First project and sitting size | The project now in routing; 60 minutes and 30 sheet rows per sitting | Another project, or no cap |
| D8 | Design work during retroactive RS0 | Continues, recorded as risk | Freeze until the baseline exists |
| D9 | Who writes `authorized_by` | Agent transcribes with verbatim quote and date; the baseline line is typed or dictated by the owner for that sha256; one signature covers all rulings in the revision | Owner types every entry. Stricter; slower |
| D10 | Where review records live | `spec/review/`, written by agents and tools; the rest of `spec/` changes only by owner act | A separate directory beside `spec/` |
| D11 | Independence | A session that changed bytes for a stage does not write that stage's review record; both session IDs recorded | Same session allowed and recorded as "not independent" |

**Decide after step 5, with its evidence**

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D12 | Accepted deviation | Exists; the row stays `fail`, exit `5`; needed so tool exclusions have a legal record | Does not exist: fix or change the requirement. Then every existing exclusion is a finding |
| D13 | `pass` on a review item | Only a named human; an agent's clean result is "no finding raised" and stays `not_verified` | Reviewing agent may set `pass` on `R` items. Faster; an agent then approves conformance |
| D14 | Technical dispositions | Reviewing agent proposes, owner decides | Reviewing agent rejects minor reviewer-raised findings alone; owner sees the list |
| D15 | Hardware-only rows before RS9 | Out of stage scope, counted, listed as liens at RS8 | In scope: every stage exits `6` until the board is measured |
| D16 | Retroactive specifications | Required for every project that continues | Only new projects; existing ones report every row `not_verified`. A blanket waiver is not offered: it would launder `not_verified` |
| D17 | Tool-capability rows on gate pages | Separate section, not counted in the board's gate status | Keep mixed |
| D18 | Checklist | Additive: six fixed steps stay; generated review items are a second list | Replace the fixed steps. A reference-review feature change; needs its own discussion |
| D19 | Reviewer decisions | Exported into a hash-referenced record at each publication | Stay in the local database only |
| D20 | Small boards | Profile of four merged stages (5.2); every gate's evidence kept | Always all eleven |
| D21 | Route-quality budgets | Section 19 states a budget or the ruling "tool default accepted" | The tool default is the budget silently |
| D22 | Definition of done | The RS8 release record with a complete matrix; the fab gate is one check inside RS7 | The fab gate stays "the definition of done"; it then must run on imported boards |
| D23 | Status vocabulary | Fab-gate words for verdicts; one mapping table for page, ledger and doctrine statuses | Leave four sets |
| D24 | Rulings vs the gate's waiver file | Separate files until step 10; rename role `spec` to `synthesis_spec` | One shared file; the gate must then accept requirement IDs |
| D25 | `F10_geometry` | Fix now: report `not_verified` until it can fail | Fix after step 5 |
| D26 | Project literals in tool code | Removed at step 8; they become that project's open items | Remove now |

## 11. Sources

### Web — read at the source

Criteria wording is paraphrased unless quoted. Several pages were read through a summarising fetch tool.

- NASA NPR 7123.1D, Appendix G and Chapter 5 — https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7123_001D_&page_name=AppendixG
- NASA SE Handbook — life cycle: https://www.nasa.gov/reference/3-0-nasa-program-project-life-cycle/ ; tailoring: https://www.nasa.gov/seh/3-11_tailoring_and_customization ; verification: https://www.nasa.gov/reference/5-3-product-verification/ ; requirements management: https://www.nasa.gov/reference/6-2-requirements-management/ ; Appendix C: https://www.nasa.gov/reference/appendix-c-how-to-write-a-good-requirement/ ; Appendix D purpose text only (its column table is an image).
- NASA/JPL ASIC Guide, section 1.5 — https://parts.jpl.nasa.gov/asic/Sect.1.5.html
- NASA Office of Logic Design, design review note — https://klabs.org/DEI/References/design_guidelines/nasa_guidelines/review/review.htm
- NASA SWEHB 7.10, peer reviews (software-oriented) — https://swehb.nasa.gov/display/SWEHBVD/7.10+-+Peer+Review+and+Inspections+Including+Checklists
- SEBoK, System Requirements Definition (TBD and TBR) — https://sebokwiki.org/wiki/System_Requirements_Definition
- ECSS-M-ST-10C, ECSS-E-ST-10C, ECSS-E-ST-10-06C (2008–2009 editions; later revisions not read) — https://ecss.nl/
- ECSS-M-ST-10-01C, conduct of reviews: read in full by one researcher; a second could not extract the text. Re-check clause numbers before quoting.
- ECSS-E-ST-10-02C, verification (methods, risk note for analysis-only closure): third-party rendering of the superseded 2009 edition.
- IEC 61160:2005: public preview only (introduction, clauses 1–3).
- 21 CFR 820.30 from a legal mirror; restructured by a rule effective 2026-02-02 and current text not confirmed. Used as a model, not as law. FDA Design Control Guidance (1997) via a third-party mirror, partial read.
- IPC-2221B, IPC-2221C, IPC-2152, IPC-7351B: table of contents and scope page only — https://www.electronics.org/TOC/IPC-2221B.pdf
- ISO/IEC/IEEE 29148:2018: table of contents only.
- EARS — https://alistairmavin.com/ears/
- Doorstop item and validation reference — https://doorstop.readthedocs.io/en/latest/reference/item.html ; OpenFastTrace — https://openfasttrace.itsallcode.org/
- Published schematic and layout checklists — https://github.com/azonenberg/pcb-checklist ; a chip vendor's schematic checklist (read; cited generically).
- Design review model and checklist template — https://learn.allspice.io/docs/design-reviews ; https://allspice.io/post/design-review-checklist-template
- Early design reviews and bring-up checklists — https://applied-ee.github.io/ee-notebook/
- KiCad 9.0 CLI — https://docs.kicad.org/9.0/en/cli/cli.html ; PCB editor, DRC exclusions and severities — https://docs.kicad.org/9.0/en/pcbnew/pcbnew.html
- KiBot preflights and diff output — https://kibot.readthedocs.io/
- Fabricator input-data requirements; Gerber format — https://www.eurocircuits.com/input-data-requirements ; https://www.ucamco.com/en/gerber
- Stage-gate overview — https://www.stage-gate.com/blog/the-stage-gate-model-an-overview/ ; build-stage pages (industry practice, no standards body).
- Spec-driven AI templates, read for the clarification marker and for the "informed guess" default this process inverts — https://github.com/github/spec-kit
- Fagan inspection, via an encyclopedia summary — https://en.wikipedia.org/wiki/Fagan_inspection

### Web — snippet, secondary or recall only (not used as established)

- ISO 9001:2015 clause 8.3 and ISO 13485:2016 clause 7.3: consultancy summaries and snippets.
- ISO 29148 clause 5.2.5/5.2.6 wording and the INCOSE writing guide: secondary summary and recall.
- IPC-6012 and IPC-A-600 class definitions; IPC-7351 density levels; IPC-A-610 and J-STD-001 roles. The "acceptance standard" and "land-pattern density" fields in section 13 rest on these.
- NASA verification-matrix column list; AS9102 first-article forms.
- Inspection effectiveness percentages: software data, partly vendor-sourced. No PCB-specific dataset was found.
- MIL-STD-961 section structure: recall only; not relied on.
- A difference between "waiver" and "deviation": not defined in any source read. The two terms in this document are this document's own.
- Retroactive specification: no hardware standard found. Section 4.7 is synthesis from adjacent sources.

### Internal

- `AGENTS.md` — exit codes, non-negotiables, data-only projects, reference-review feature preservation.
- `docs/product-spec.md`, `docs/data-only-projects.md`, `docs/plan.md`, `docs/board-review.md`, `docs/schematic-review.md`, `docs/schematic-revisions.md`, `docs/schematic-pcb-review-findings.md`, `docs/common-source-workflow.md`.
- `skills/hardware-release/` (`SKILL.md`, `references/release-gates.md`, `release-artifacts.md`, `release-traps.md`) — G0–G6, evidence ledger, reopen matrix.
- `skills/kicad-pcb/` (`SKILL.md`, `references/verification-evidence-discipline.md`, `route-quality-review.md`, `constrained-routing-checkpoints.md`, `repeated-circuit-placement.md`); `skills/review-artifact-verification/SKILL.md`.
- `checks/registry.yaml` — failure-mode registry (F0–F9, `R0_rule_set`; no N clause).
- `src/kicad_fusion/fab/gate.py`, `fab/derate.py`, `fab/stackup.py` — clauses, waivers, exit-code order, estimators.
- `src/kicad_fusion/review/` — `build.py`, `prepare.py`, `checks.py`, `page.py`, `playground.py`, `tasks.py`, `transfer.py`, `checklist.py`, `state.py`, `schematic_revision.py`, `assets/preparation_renderer.js`.
- `src/kicad_fusion/ir/spec.py`, `rules.py`, `rule_profiles.json`, `ledger.py`, `product_ledger.json`, `evidence.py`, `verify/route_quality.py`, `synth/board.py`; `tests/test_doctrine_generic.py`.
- `vendor/PROVENANCE.md` — what was ported from the predecessor repository.
- Evidence from the predecessor's boards and from external data-only trial projects is cited generically. Not verified there: the reviewers' databases of live projects, most dated work folders, and the full text of every file.
