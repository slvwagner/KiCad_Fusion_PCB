# Product development process

**Status: draft for the owner's decision.** Every MUST below is a proposal until the owner accepts it (section 13). Written 2026-11-20. The process is standards-first: it describes what a product follows, not what the current repository does. Repository specifics are in Appendix A only. It names no board, product, person, other checkout or absolute path.

**Source labels.** `[P]` = the official text or the publisher's own page was fetched and read. `[P2]` = read, but on a mirror or a secondary page. `[S]` = search snippet, table of contents or secondary summary only. `[R]` = recall, not checked. Every read went through a summarising fetch tool, so wording is paraphrase. Only `[P]` is treated as established. No paid standard was read in full text. This document is not legal advice.

## 0. Overview

### 0.1 Terms

| Term | Meaning here |
|---|---|
| Product | What is sold: a finished product or a module for integration |
| Owner | The one human who decides. Also the legal manufacturer under EU law when the product carries the owner's name `[P]` |
| Specification | A written, owner-approved, hashed requirement set. Never a chat message or a README |
| Baseline | A specification, interface definition, plan, profile or design revision the owner accepted, identified by sha256 |
| Verification / validation | The design or built unit meets the written requirement / the requirements and the built unit are what the owner needs |
| Gate | A milestone with an owner decision: go, go with liens, or hold |
| Profile | An owner-accepted data file that adds requirements, tasks, deliverables and checks to the fixed core |
| Finding | A recorded non-conformance or gap that cites its basis. Without a basis it is a recommendation |
| Lien | An open item carried past a gate, with lead and due gate |
| Verdict | `pass`, `fail`, `not_verified` or `waived`. Nothing else |
| Deviation | Owner permission, **before build**, to depart from a requirement on named bytes (ISO 9000 "deviation permit" `[R]`) |
| Concession | Owner acceptance of a **built** unit that does not conform (ISO 9000 "concession" `[R]`) |
| Waiver | This document's own term: owner acceptance that a row stays unverified. Not the ISO 9000 meaning |
| ICD | Interface control document: a baselined interface definition owned by neither side |
| Session | One agent conversation with its own context. Its ID is the one the agent tool reports |
| Bench-tested | The end point of this process (7.4). Not "CE compliant", not "production ready". Units may not be sold on this declaration alone |

### 0.2 The lifecycle as a V

One name per gate, used everywhere:

| ID | Name | ID | Name |
|---|---|---|---|
| PG0 | Concept and profile selection | PG4 | Build received and test readiness |
| PG1 | Product specification baseline | PG5 | Verification complete |
| PG2 | Architecture and interfaces | PG6 | Validation and close |
| PG3 | Design review and release to build | ORDER / XL | Owner's order (human act) / external lab (outside) |

```
 SPECIFY (left leg)                                        PROVE (right leg)

 PG0 Concept and profile selection
   PG1 Product specification  <------ validation on the bench ------>  PG6 Validation and close
     PG2 Architecture, ICDs   <------ system and interface tests --->  PG5 Verification complete
       PG3 Design review      <------ first article, bring-up ------>  PG4 Build received, test readiness
                    \                                                /
                     +----- ORDER (human act) --> manufacturer -----+

 Runs through every phase:  requirements and change control | cost workbook | plan (Gantt) | findings | owner queue
 Marked external step:      XL external lab / notified body (outside the process; status always stated)
 Not in this process:       series production, field feedback
```

Rule: each right-leg test plan is written when its left-leg partner is baselined, not after the design exists `[R, common V-model practice]`.

### 0.3 Fixed core plus profiles

| Layer | Content | Selectable? |
|---|---|---|
| **Fixed core** | Gates PG0–PG6 and ORDER; specification tree; requirement shape; verdicts; traceability; findings; change control; cost record control; plan; owner queue; roles | No |
| Market / compliance | **CE** (first), UKCA, FCC | Yes; none is a recorded omission |
| Discipline | **Electronics**, firmware, mechanics | Yes, at least one |
| Product type | **Finished product**, **module for integration** | Exactly one per sold item |
| Manufacturer | **JLCPCB** (first, boards), others, part manufacturers | One per ordered item; selected at PG0 or added by PG2 at the latest |
| Build stage | **Prototype** (the only one in scope) | Yes |

- A project switches on one, several or all profiles at PG0. The core contains no discipline, directive or manufacturer content: every gate takes its discipline and compliance deliverables from the selected profiles.
- Leaving a profile out is a recorded owner decision with a reason. It is never a silent gap.
- Adding a profile later is a change record that lists what it re-opens.
- Profiles are data (6.1).

## 1. Principles

1. **The specification is the baseline.** Every review judges against an owner-approved, hashed specification. A clean tool run is not conformance.
2. **Verification and validation are different questions.** "Built right" is answered against requirements. "Right thing built" is answered by the owner, on the bench.
3. **Evidence is bound to bytes.** Every claim names the sha256 of its inputs. Compare hashes, never timestamps. A web page is evidence only as a saved snapshot with a hash.
4. **`not_verified` stays `not_verified`.** It is never counted as a pass.
5. **The agent proposes, the owner decides.** Agents never invent, approve or edit a requirement, never waive, and never relax a rule to make a check pass. That includes rules held in a profile.
6. **The author is not the reviewer.** A session that produced a stage's data does not write that stage's review record.
7. **Tailoring is recorded.** Omitting a profile, a section, a stage or a test is an owner decision with reason and date.
8. **Ordering and release are human acts.** An agent prepares the order package; the owner places the order and signs the bench-tested declaration.
9. **A missing requirement is an open item, not an assumption.** The agent fills in no default.

No published source states "agent proposes, human approves" for engineering work. Principle 5 is the owner's rule, supported by analogy (section 2, last rows).

## 2. Standards basis

| Source | What is taken | Deliberately left out | Verification |
|---|---|---|---|
| ISO 9001 clause 8.3 | The loop: planning, inputs, controls (review, verification, validation as three acts), outputs, changes | Certification; the rest of the quality system | `[S]` sub-clause titles of the 2015 edition. A 2026 edition is reported published 2026-09 `[S]`; clause numbering in it not checked |
| ISO 9000 (vocabulary) | Deviation permit and concession as two different acts | — | `[R]` |
| ISO/IEC/IEEE 15288:2023 | Technical process names as the phase skeleton | Operation, maintenance, disposal (recorded tailoring) | `[S]` process list |
| ISO/IEC/IEEE 29148:2018 | Stakeholder level above system level; well-formed requirement | Document templates | `[S]` table of contents |
| EARS | Sentence patterns for requirement statements | — | `[P]` author's page |
| VDI/VDE 2206:2021 | V-model with three parallel disciplines; continuous requirements engineering; checkpoints as orientation for gates | Modelling strand; guiding-question text | `[S]`. Checkpoint names come from a third-party summary; the guideline does not define them as approval gates |
| NASA NPR 7123.1, SE Handbook | Requirements review before design review; entry and success criteria; TBD vs TBR; test readiness; verification matrix | Review boards, most named reviews | `[P]` in the first research round (record in the internal first-round research). Appendix G criteria tables not readable in the second round |
| ECSS-M-ST-10C, -10-01C, E-ST-10-06C | Review procedure; finding with a cited basis; requirement quality rules | Multi-week review cycles | `[P]` first round, 2008–2009 editions |
| ECSS-E-ST-10-02C | Verification methods: test, analysis, review of design, inspection | — | `[R]` |
| IEC 61160:2005 | A design review verifies against design input and cannot replace a specification | Clauses 4–6 | `[P]` public preview only, first round |
| IPC-2221, -2152, IPC-7352 (successor to -7351B `[S]`) | Design rules depend on facts the specification must state (class, voltage, current, density) | Rule values | `[S]` |
| IPC-6012, IPC-A-600, IPC-A-610 | One performance class named once; acceptance at first article | Class definitions | `[S]`/`[R]`; A-610 reported at revision J |
| IEC 62304 clause 5 | Firmware phase names | Any compliance claim (medical-device standard) | `[S]` |
| ISO/IEC/IEEE 12207 | Software process names aligned with 15288 | — | `[S]`; a 2026 edition is reported to replace :2017 |
| ISO 21502:2020, ISO 21511:2018, PMBOK Guide | Work breakdown, four link types with lag, milestones, baseline, variance, critical path | Earned value, governance | `[S]` secondary; PMBOK edition not confirmed |
| Critical chain | The owner as the constrained resource | Buffer sizing | `[P2]` encyclopedia |
| AS9102 | First-article record: part, product, characteristic accountability | Forms | `[S]` |
| ISO/IEC 17025 | What "accredited" means for a test lab | — | `[R]` |
| DoD manufacturing readiness levels | End point is about level 4–5 (this document's mapping); the cost thread | Levels 6–10 | `[P2]` encyclopedia |
| Build phases (proto, EVT, DVT, PVT) | Vocabulary only | Mass-production criteria. No standards body defines these | `[S]` vendor guides |
| NIST AI RMF (GOVERN 3.2, MAP 3.5, MEASURE 1.3, MANAGE 2.4) | Defined human-AI roles; documented oversight; assessors who were not the developers; authority to stop | — | `[P]` |
| EU AI Act Art. 14 | Analogy only: effective oversight, automation bias, authority to override | Any claim of legal applicability | `[P2]` mirror |
| ISO/IEC 42001:2023 | Nothing cited | Control numbers: secondary sources contradict each other | Could not confirm |

## 3. Roles and authority

"External" = board or part manufacturer, test lab, notified body. A lab issues a test report. A notified body issues an EU-type examination certificate. They are not the same thing.

| Act | Owner (human) | Authoring agent | Reviewing agent | External |
|---|---|---|---|---|
| State or approve a requirement; rule "not applicable" | **Only the owner** | Drafts as `proposed` | Flags defects | No |
| Select, omit or add a profile; accept a profile revision by sha256 | **Only the owner** | Proposes with consequences; drafts the revision with sources | Checks sources, lists relaxations | No |
| Baseline or change a specification, ICD or plan | **Only the owner** | Drafts the change record | No | No |
| Choose planned dates; set scope of a gate | **Only the owner** | Proposes dates and durations in `proposed_*` fields; transcribes; reports actuals | No | Gives lead times and slots |
| Produce design data, firmware, drawings | May | Yes | **Never for the stage it reviews** | No |
| Run checks, bind evidence, raise findings | May | Yes | Yes | Raises queries |
| Verdict on a tool check | — | — | — | The tool sets it, with evidence |
| `pass` on a review item | **Named human, date, hashes** | No | Records "no finding raised" with an evidence table | No |
| Verdict on a test case | Measures, fills the result sheet | Runs automated tests; transcribes the sheet | Checks transcription against the sheet hash | — |
| | The verdict is the tool's comparison of measured against expected. Nobody types it | | | |
| Verdict from an external report | **Only the owner**, citing report hash and page | Extracts and proposes | Checks the binding | Issues the report or certificate |
| Confirm a fix on the new bytes | May | No | Yes | No |
| Waive, defer, accept a deviation or concession | **Only the owner** (reason, `authorized_by`, date) | No | No | No |
| Confirm capability, stackup, price, lead time | No | No | No | **Yes**; until then `published` or `unconfirmed` (6.1) |
| Approve the cost record at a gate | **Only the owner** | Binds, marks stale, prepares inputs (8.1) | Checks binding and sources | Quotes |
| Send a question to, or answer a query from, a manufacturer or lab | **Only the owner** | Drafts; never sends | No | Answers |
| Place an order; select options; confirm parts; pay | **Only the owner**, also where an ordering interface exists | Prepares the package | No | Executes |
| Flash shared hardware | Permits per task | Builds; flashes only with permission | No | No |
| Gate decision; bench-tested declaration; later the declaration of conformity | **Only the owner** | No | Recommends | No |

- **Which agent am I?** The task assigns the role. Each gate record names `author_session` and `reviewer_session`.
- **Reviewer session.** The owner or an orchestrating script starts it with the gate's input hashes and this document. It receives no author conversation. Independence is a recorded claim, not a tool verdict; the record states what the reviewer was given.
- **When the owner authored a stage** (for example ran the tests), the reviewing agent's report is the independent view.
- **Transcription.** An agent may write down an owner decision with the owner's verbatim words, their date, `transcribed_by` and the sha256 of the source text or sheet. The record is `pending`. It takes effect only when the owner confirms it by its sha256 in an act of the owner's own. Waivers, deviations, concessions, review-item `pass`, gate decisions and baselines are never created by transcription alone. Dates are the one exception: a transcribed date is effective at once and listed for the owner at the next gate.
- **Owner queue.** One file collects every pending owner act (5.3). An agent that needs the owner writes a queue item and continues only with work the item does not block, marked provisional.
- **One author per file.** A session claims a file in the task record before writing it.
- Defect counts are never used to judge an author. It suppresses reporting.

## 4. The specification tree

### 4.1 Structure

```
product specification (PS)            what the product must do; who it is for; markets; cost and date constraints
 ├─ electronics specification (ES)    what the board(s) must do
 ├─ firmware specification (FS)       what the software on the product must do
 ├─ mechanics specification (MS)      what the enclosure and mounting must do
 └─ interface definitions (ICD)       ICD-EF electronics–firmware | ICD-EM electronics–mechanics |
                                      ICD-FH firmware–host/user  | ICD-EX product–outside world
```

| Rule | Content |
|---|---|
| Flow-down | Every discipline requirement has a parent in the PS or an ICD, or is `origin: derived` with a rationale. A `recovered-from-design` row may have no parent while it is a `design_target`; it needs one before it becomes a `requirement` |
| Interfaces | An ICD is baselined, versioned and hashed. Neither discipline owns it. Both bind to its hash. Only the ICDs between selected disciplines exist; ICD-EX always exists |
| Firmware–mechanics | No own ICD. Buttons and indicators are covered by ICD-EM (position) plus ICD-EF (signal); thermal limits by ICD-EM plus FS |
| Profiles | A selected profile adds rows with `source: profile:<id>`. The owner approves them like any other row |
| One file per node | Git-tracked YAML. Acceptance and profile selection are in separate records, never inside the file they accept |
| Missing discipline | A product without firmware or without an enclosure records the omitted discipline profile at PG0 |

### 4.2 Sections

Every section exists. Its state is `filled`, `open` or `not_applicable` (owner ruling with reason). Sections marked * are ruled before PG1.

| Node | Sections |
|---|---|
| **PS** | 1* purpose, users, intended use, non-goals · 2* product type and markets · 3* functions and operating modes · 4* external interfaces (ICD-EX) · 5 performance · 6 environment · 7 safety, fault and default states · 8 regulatory claims made and not made · 9 reliability and consequence of failure · 10 identity, labelling, documentation, languages · 11* constraints: target cost (or "none"), quantity, dates · 12* acceptance criteria and validation scenarios · 13 open items · 14 references with sha256 |
| **ES** | Power (input range, rails, budget, sequencing) · electrical performance · protection and default states · isolation, working voltages, creepage targets · currents and thermal · signal-integrity classes · manufacturing (class, layer count and roles, stackup, finish, assembly process, design margins over manufacturer minima) · component policy · test and debug access · variants |
| **FS** | Functions per mode · timing budgets · start-up, safe state, fault handling · update and rollback · configuration and calibration data · security · diagnostics and reported identity · versioning rule |
| **MS** | Envelope and mass · mounting · ingress and impact rating claimed · thermal path · materials and finish · user-facing elements · assembly and service access · process and tolerances |
| **ICD-EF** | Pin map (pin, net, direction, function, level, reset state, pull) · peripheral allocation · clock tree · power sequencing and reset timing · boot straps · programming and debug access · memory map · hardware revision identification · timing budgets · safe state on fault |
| **ICD-EM** | Outline and thickness · mounting holes (position, diameter, keep-out by head size, earthing) · connector positions and mating direction · height keep-outs for the top and bottom side · thermal interface · light pipes and buttons · label area · datum scheme · tolerances · exchange files |
| **ICD-FH** | Physical layer and framing · message catalogue · field types and byte order · timing and timeouts · error handling · versioning rule · authentication · state machine |
| **ICD-EX** | Connectors and pinout · electrical levels and limits · supply · protection · protocol (reference to ICD-FH) · mounting and cabling assumptions · environmental limits · version rule |

ICD content lists are engineering convention `[R]`; no single standard prescribes them.

### 4.3 The shape of one requirement

| Field | Content |
|---|---|
| `id` | Stable, never reused. Prefix names the node (`PS-`, `ES-`, `FS-`, `MS-`, `IF-`) or the profile (`CE-`, `FP-`, `MOD-`) |
| `kind` | `requirement` / `design_target` / `constraint` |
| `statement` | One sentence, one obligation, "shall". EARS patterns recommended |
| `value`, `conditions` | `min`, `max`, `nominal`, `tolerance`, `unit`; the mode, ambient and load under which the value applies |
| `rationale` | Why it exists |
| `source` | `origin` (`stated-by-owner` / `derived` / `recovered-from-design` / `proposed-by-agent` / `profile:<id>`), who, date, reference |
| `parents` | Requirement IDs it derives from |
| `priority` | `MUST` / `NICE`. NICE never blocks a gate |
| `verification` | A list. Each entry: `method`, `gate`, `bound`, `criterion` |
| `status` | `proposed` / `approved` / `tbd` / `tbr` / `superseded` / `rejected` |
| `open` | For `tbd`/`tbr`: closing condition, lead, due gate; for `tbr` also the estimate and its outside source |
| `allocated_to` | Design elements, filled at PG2 |

| Code | Method (after ECSS-E-ST-10-02C `[R]`, plus demonstration) | Earliest gate |
|---|---|---|
| `R` | Review of design data or documents (CAD, code, drawings, records), by a tool or a person | Any |
| `A` | Analysis: calculation, simulation, estimate | Any |
| `I` | Inspection of the built unit | PG4 |
| `D` | Demonstration on the built unit | PG4 |
| `T` | Test on the built unit, with a measured value | PG4 (bring-up tests) or PG5 |

| `bound` (exactly one per entry) | Who sets the verdict |
|---|---|
| `check: <id>` | A tool. The ID must exist in the check registry |
| `review_item: <id>` | A named human, with evidence (located note, measurement, screenshot hash) |
| `test_case: <id>` | The tool's comparison in a test record (7.2) |
| `external: <id>` | The owner, from a manufacturer or lab report bound by sha256 |
| `not_verified: <reason>` | Nobody. An honest statement that no check exists |

Rules:

- Only `approved` requirements can produce `pass`. `proposed`, `tbd` and `tbr` rows report `not_verified`.
- A verification entry with no `bound` is a finding. The binding itself is reviewed: a bound check that does not exercise the requirement is false coverage.
- **Review-item granularity.** One review item per section the owner will actually look at, not one per pin or reference. Per-pin and per-reference checks are tool checks or a reviewing agent's evidence table attached to the item. The owner's signature covers the table by its sha256 and states what was sampled. Unsigned items stay `not_verified`.
- A MUST requirement closed by `R` or `A` only carries a one-line residual-risk note, shown to the owner at PG3.
- Banned in statements: "robust", "adequate", "sufficient", "where possible", "etc.", "and/or", "minimise" without a number.
- Requirements name functions and interfaces, not design elements.
- Circuit requirement, selected-part rating and measured result are three separate records. On earlier projects a rating copied from a different part option survived into the design and was wrong by more than a factor of two.

### 4.4 TBD and TBR

- **TBD**: the value is unknown; no number is written. **TBR**: an estimate is given and confidence is low.
- An agent may write a TBR estimate only with a cited source that is neither the design nor its own judgement. Otherwise the row is TBD.
- Each carries lead, closing condition and due gate. All are listed at the top of every gate record.
- A check computed on a TBR value reports `not_verified`, labelled "computed on estimate".
- An item still open at its due gate blocks "go" until the owner closes it or re-dates it with a reason.

### 4.5 Baseline and change

| Step | Rule |
|---|---|
| Baseline | The owner accepts a revision by its sha256 in a baseline record (revision, sha256, `authorized_by`, date) |
| Fingerprint | sha256 over every field that decides the verdict: id, statement, value, conditions, priority, parents, verification entries. Each matrix row stores the fingerprint it was judged against |
| Change record | The agent drafts it from the revision diff (skeleton in 5.3). The owner supplies reason and confirmation |
| ICD change | The change record lists every consumer bound to the old hash; the tool marks them stale; the owner approves. Where the other side is a human or an external party, that side records accept or reject first. Pattern: baseline / proposal / response of the IDX exchange standard `[S]` |
| Diff | Each revision is diffed against the previous one. A relaxed value shows as a relaxed value |
| Never | A requirement, tolerance, method, binding, priority or status changed by an agent |
| Conversation | A decision made in conversation is written into a change record, with date and decider, **before** it is applied to the design |

On earlier projects a feature decision was reversed within two days in conversation and left stale cost labels behind. The change record exists to prevent that.

### 4.6 Deriving a specification for an existing design

Applies to each node separately (PS, then ES and the ICDs). The lifecycle entry path is in 5.4.

1. **As-built observations.** The agent records facts from existing tool outputs only (reports, netlist, build manifest), each with source and sha256. Anything else is "not extracted". These are facts, not requirements.
2. **Collect intent** from where it lives (notes, ledgers, change plans), recording the source of each item.
3. **Draft.** Every row is `proposed`. Sections with no recoverable intent stay `open` with a TBD row. Nothing is invented.
4. **Lint** by a reviewing session against the PG1 checks.
5. **Owner sheet.** A CSV or spreadsheet with: ID, statement, value, where it came from, as-built evidence, decision (fixed list: confirm / correct to ___ / reject / TBD / not applicable), owner's source or reason. The decision column is never pre-filled. Issued in batches of at most 20 rows: PS sections marked * first, then MUST candidates, then the rest.
6. **Owner marks a batch.** The agent transcribes, recording `transcribed_from: {path, sha256}`. Unmarked rows stay `proposed`.
7. **Owner accepts the resulting file by sha256.** Each marked batch is its own revision. Only this makes rows `approved`.

Guard against circularity: a requirement recovered from the design and verified against the same design proves nothing. A bare "confirm" on a `recovered-from-design` row yields `kind: design_target`. It becomes a `requirement` only when the owner states why this number.

No hardware standard for retroactive specification was found. This procedure is synthesis.

### 4.7 Worked example (generic)

Four files. Acceptance of each is in its baseline record.

```yaml
# selection/selection.yaml -- owner record, confirmed by sha256
selected: [market.ce, discipline.electronics, discipline.firmware, discipline.mechanics,
           product_type.finished_product, manufacturer.jlcpcb, build_stage.prototype]   # each with its profile sha256
omitted:
  - {id: market.fcc, reason: "No US sales planned.", authorized_by: "<owner>", date: "2026-11-20"}
```

```yaml
# spec/ps.yaml
schema_version: 1
node: PS
product: example-controller
revision: 2
requirements:
  - id: PS-FUN-001
    kind: requirement
    statement: "While powered, the product shall switch each of its four outputs within 10 ms of a valid command."
    value: {max: 10, unit: ms}
    rationale: "Machine cycle time."
    source: {origin: stated-by-owner, by: "<owner>", date: "2026-11-20"}
    priority: MUST
    verification:
      - {method: T, gate: PG5, bound: {test_case: TC-FUN-001}, criterion: "worst of 1000 switches <= 10 ms on all outputs"}
    status: approved
  - id: PS-CST-001
    kind: constraint
    statement: "The unit cost at 50 units shall not exceed the target."
    value: {max: null, unit: EUR}             # no number: the owner has not set one
    rationale: "Sales price and margin."
    source: {origin: stated-by-owner, by: "<owner>", date: "2026-11-20"}
    priority: MUST                            # MUST = a fail blocks ORDER; NICE = shown, not blocking
    verification:
      - {method: A, gate: PG3, bound: {not_verified: "target not stated"}, criterion: "unit cost at 50 <= target, from the approved cost record"}
    status: tbd
    open: {closes_when: "owner states a target or rules 'no target'", lead: owner, due_gate: PG1}
```

```yaml
# spec/es.yaml
node: ES
revision: 1
requirements:
  - id: ES-CUR-002
    kind: requirement
    statement: "Each output shall carry at least 2.0 A continuous with all outputs loaded."
    value: {min: 2.0, unit: A}
    conditions: {ambient: PS-ENV-001, conductor_rise_max_K: 20}
    rationale: "Largest load named in PS-PRF-002."
    parents: [PS-PRF-002]                     # the product-level load requirement (not shown)
    source: {origin: derived, by: "authoring agent", date: "2026-11-20"}
    priority: MUST
    verification:
      - {method: A, gate: PG3, bound: {check: ampacity_declared_current}, criterion: "width on the top and bottom layer covers 2.0 A at the confirmed copper weight"}
      - {method: T, gate: PG5, bound: {test_case: TC-CUR-002}, criterion: "rise at 2.0 A on all outputs <= 20 K"}
    status: approved
```

```yaml
# spec/icd-ef.yaml
node: ICD-EF
revision: 1
bound_by: [electronics, firmware]             # each records the ICD sha256 it was built against
pins:
  - {mcu_pin: 12, net: OUT1_EN, direction: out, function: gpio, level: "3.3 V", reset_state: high-z, pull: "external 10k down"}
requirements:
  - id: IF-EF-003
    kind: requirement
    statement: "While the controller is in reset, every output-enable net shall be low."
    rationale: "Outputs must be off without firmware."
    parents: [PS-SAF-001]
    source: {origin: derived, by: "authoring agent", date: "2026-11-20"}
    priority: MUST
    verification:
      - {method: R, gate: PG3, bound: {review_item: RI-EF-003}, criterion: "each enable net has a pull-down; evidence table per net"}
      - {method: T, gate: PG4, bound: {test_case: TC-EF-003}, criterion: "all enables < 0.4 V with reset held"}
    status: approved
```

Reading it: `PS-CST-001` is a gap and is shown as one. `ES-CUR-002` can `fail` at PG3 on an estimate, but passes only once the manufacturer has confirmed copper weight.

## 5. The lifecycle

### 5.1 Phases and gates

Gates are this document's construct. A bracketed name is the nearest VDI/VDE 2206 checkpoint as named in a third-party summary `[S]`.

| Phase → gate | Purpose | Leg | Main record |
|---|---|---|---|
| P0 → **PG0** [business model] | Decide to start; select profiles | — | Selection record; plan baseline 0; rough cost |
| P1 → **PG1** [specification] | Baseline the product specification | Left: product | PS baseline; validation plan; compliance plan |
| P2 → **PG2** [architecture] | Split into disciplines; freeze interfaces | Left: system | Discipline specifications; ICD baselines; system test plan; cost v1 |
| P3 → **PG3** [implementation] | Complete and review the design before money is spent | Left: design | Design review record; cost record bound to the design; order package |
| **ORDER** (O1–O3) | Owner places the order; repeats per ordered item | — | Order record |
| P4 → **PG4** (no checkpoint) | Units received, alive and testable | Right: unit | First-article and bring-up records; actual cost |
| P5 → **PG5** [integration] | Prove against the specification | Right: system | Test records; coverage matrix |
| P6 → **PG6** [transition] | Declare "bench-tested" or list the gaps | Right: product | Declaration; final cost; obligations register |
| **XL** | External steps of selected profiles (lab, notified body) | Outside | Reports bound to revisions |

### 5.2 Common to every gate

- **Who acts:** the authoring agent prepares. A different session reviews. The owner decides.
- **Entry:** inputs hash-bound; open TBD/TBR listed; plan and cost record not stale. Work may start while an earlier gate is open; results are then provisional. If entry fails, the record says: redefine the review, corrective action, or postpone.
- **Scope:** every verification entry whose `gate` is this gate or earlier. Only the owner narrows it, with reason and date. Rows outside a narrowed scope count as `not_verified` in the summary.
- **Permitted decisions.** The tool computes which are permitted; the owner chooses among them. A decision never changes a verdict.

| Decision | Permitted when |
|---|---|
| `go` | Review complete (10.3) = yes; no major finding open; no MUST entry in scope is `fail` or `not_verified`; cost and schedule checks clean |
| `go with liens` | Review complete = yes; every major `fail` and every MUST `not_verified` in scope carries an owner mark by row ID (deviation, concession, deferral with target gate, waiver, or bound to an external step); no core process finding open |
| `hold` | Anything else, with a one-line condition |

- **Core process findings** are major and cannot be waived or deferred: a missing, unbound or stale cost record (from PG2 on, and at ORDER); a stale plan; a task without owner dates; a profile hash the owner has not accepted. They close only by the corrected record.
- **Cost and schedule lines** are written by the tool from hashes: bound or stale and why; dates present, link violations. Owner approval of the cost record is required at PG2, ORDER step O2 and PG6. Elsewhere the line is informative unless stale.
- **Merging** gates is allowed and recorded; a merge removes no deliverable. **Skipping** means the rows stay `not_verified`.
- **Re-opened gate:** status `reopened(by: CR-n)`. The earlier decision is preserved. Downstream work continues as provisional. An order in flight is not cancelled by a re-open; the change record states the effect on units on order.

### 5.3 Record index

Paths are patterns inside the project's data. All records are YAML unless noted, written by the authoring agent and checked by the reviewing session unless noted. Section 13 D21 decides the layout.

| Record | Path pattern | Shape | Created |
|---|---|---|---|
| Selection record | `selection/selection.yaml` | 4.7 | PG0; owner confirms |
| Specification nodes, ICDs | `spec/<node>.yaml` | 4.3 | PG1, PG2 |
| Owner sheets | `spec/owner-sheets/<node>-b<n>.csv` | 4.6 | Owner marks |
| Baseline records | `baselines/<artefact>-r<n>.yaml` | 4.5 | Each acceptance; owner confirms |
| Decision records | `decisions/D-<n>.yaml` | question, options, ruling, date | Each owner ruling |
| Owner queue | `queue/owner-queue.yaml` | below | Always |
| Plan | `plan/tasks.csv`, `plan/baselines/B<n>.csv` | 9.2 | PG0 |
| Gate records | `gates/<gate>-<n>.yaml` | below | Each gate; owner confirms the decision |
| Change records | `changes/CR-<n>.yaml` | below | Any change |
| Findings | `findings/F-<n>.yaml` | 10.4 | Any time |
| Coverage matrix | `matrix/matrix.csv` | 10.2 | Tool, from PG1 |
| Cost record, drivers, workbook | `cost/<rev>.yaml`, `cost/drivers-<rev>.yaml`, `cost/<rev>.xlsx` | 8.2 | PG0 (rough) onward |
| Profile data, answers, snapshots | `profiles/<id>.yaml`, `profiles/answers/`, `profiles/snapshots/` | 6.1 | Owner accepts each hash |
| Design review record | `reviews/<discipline>-<candidate>.yaml` | 6.3 | PG3 |
| Release record, order package | `release/<id>.yaml`, `release/<id>/` | hashes of everything released | PG3 |
| Order record, quote capture | `orders/<id>.yaml`, `orders/<id>/` | ORDER table | O1–O3; owner |
| Unit register, issue list | `registers/units.yaml`, `registers/issues.yaml` | 6.5 | PG4 |
| First-article, bring-up | `test/fai-<unit>.yaml`, `test/bringup-<unit>.yaml` | 7.1 | PG4 |
| Test cases, result sheets | `test/TC-<id>.yaml`, `test/sheets/<date>.csv` | 7.2 | PG3 plan; PG4–PG5 results |
| Bench equipment inventory | `registers/equipment.yaml` | instrument, calibration | PG0; owner |
| Obligations register | `registers/obligations.yaml` | duty, holder, until | PG6 |
| Declaration or gap list | `gates/PG6-declaration.yaml` | 7.4 | PG6; owner |

```yaml
# gates/PG3-1.yaml
gate: PG3
date: ""
status: open | decided | reopened
inputs: [{artefact: "spec/ps.yaml", sha256: ""}]   # specs, ICDs, design data, firmware, drawings, profiles, plan, cost record
author_session: ""
reviewer_session: {id: "", given: ["input hashes", "this document"]}
scope: {default: true, narrowed_by: null}
open_items: []                                     # every TBD/TBR
verdicts: {pass: 0, fail: 0, not_verified: 0, waived: 0}
findings: []                                       # ids with dispositions
cost_check: {record_sha256: "", state: bound | stale, reason: ""}
schedule_check: {plan_sha256: "", undated: 0, link_violations: 0}
permitted: [hold]                                  # computed by the tool
decision: {value: null, authorized_by: "", date: "", liens: []}
```

```yaml
# changes/CR-7.yaml
id: CR-7
reason: ""                                         # owner's words
touched: [{id: "", old: "", new: "", fingerprint_moved: true, relaxed: false}]
reopens: {rows: [], gates: [], tasks: []}
effect: {cost: "", plan: "", units_built: "", units_on_order: ""}
proposed_dates: []                                 # shifted successors; the owner accepts, edits or rejects in one act
decision: {authorized_by: "", date: ""}
```

```yaml
# queue/owner-queue.yaml -- one item
- {id: Q-12, raised_by: "<session>", act: decide | sign | mark_sheet | send | pay | measure, question: "",
   options: [], recommendation: "", evidence: [{path: "", sha256: ""}], blocks: [], est_minutes: 0, state: open}
```

### 5.4 Entering with an existing design

A design that already exists sits in P3 with no PG0–PG2 records. The steps:

| # | Step | Actor | Output |
|---|---|---|---|
| 1 | Profile selection, as at PG0 | Owner, one sitting | Selection record |
| 2 | As-built observations for the selected disciplines and ICDs (4.6 step 1) | Agent | Observation records |
| 3 | PS, sections marked * first, through the owner sheet | Agent drafts; owner marks batches | PS revisions |
| 4 | Discipline specifications and ICDs as `proposed` rows from the observations | Agent | `spec/` files |
| 5 | The discipline's early reviews (for electronics E1–E4) run on the current bytes. Findings may re-open design already done | Reviewing session | Design review record |
| 6 | PG0–PG2 merged into one catch-up decision (a recorded merge) | Owner | One gate record |

Design work continues meanwhile as provisional. The first gate that can say "go" on the design is PG3.

### PG0 — Concept and profile selection

| Item | Content |
|---|---|
| Purpose | Decide whether to start, and with which profiles |
| Entry | The owner's idea in a few sentences |
| Deliverables | Selection record with every omission reasoned; product type; markets; rough cost range and quantity; bench equipment inventory; plan generated from core + profiles (9.1); owner decisions the profiles raise |
| Judged against | Nothing yet. Validation only: is this the product the owner wants to make? |
| Automated checks | Profile files load and their hashes are owner-accepted; generated tasks have no missing dependency |
| Human review | Owner reads the consequences per profile: tasks added, external steps, costs outside the bill of materials |
| Cost / schedule | Rough range recorded as an estimate (owner's figure or "none"). Owner dates the plan |
| Exit and record | Owner: go. Selection record; plan baseline 0 |

### PG1 — Product specification baseline

| Item | Content |
|---|---|
| Purpose | One approved statement of what the product must do |
| Entry | PG0 go; a PS draft |
| Deliverables | PS with every section in a state; validation plan (scenarios for PG6, written now); target cost or the ruling "no target"; per selected profile its PG1 deliverables (for a market profile: the compliance plan) |
| Judged against | The specification itself: complete, verifiable, consistent, bindings honest |
| Automated checks | Schema; unique IDs; value with unit; rationale and source present; every verification entry bound with a criterion; banned words; diff against the previous revision |
| Human review | Owner: is this what I need? Are the open items acceptable to start with? Are the profile-added rows right? |
| Cost / schedule | Target recorded or explicitly absent. Plan baseline 1 |
| Exit and record | Owner accepts the PS by sha256. Baseline record, lint report, open-items table |

### PG2 — Architecture and interfaces

| Item | Content |
|---|---|
| Purpose | Allocate every function to a discipline; freeze the interfaces before detailed design |
| Entry | PG1 go |
| Core deliverables | Allocation table; ICD-EX and the ICDs between selected disciplines, baselined; system test plan (written now, run at PG5); should-cost v1; manufacturer profile(s) selected and their `unconfirmed` lists read |
| Profile deliverables | Per selected profile, its PG2 list. Electronics: block diagram, power tree, key parts, ES. Firmware: architecture, toolchain, FS. Mechanics: concept layout, process choice, MS. Market: standards list, route, risk analysis v1 |
| Judged against the specification | Every PS function and interface allocated; budgets (power, timing, mass, cost) close |
| Judged against generic rules | Datasheet limits; manufacturer capability from the profile; standards chosen in the compliance plan |
| Automated checks | Allocation complete; every discipline row has a parent; ICD schema; ICD hashes recorded by both sides |
| Human review | Owner confirms the pin table, the power budget, the envelope, single-source parts. Reverse check (10.2) |
| Cost / schedule | **Cost approval 1.** v1: key parts priced, the rest a per-line allowance marked estimate. Long-lead parts and external slots entered as external tasks |
| Exit and record | Owner approves discipline specifications and ICDs by sha256. Allocation table, baselines, cost v1 |

Early purchase of long-lead parts before PG3 is an owner act with its own order record and a stated write-off risk.

### PG3 — Design review and release to build

| Item | Content |
|---|---|
| Purpose | Complete the design and review it before anything is ordered |
| Entry | PG2 go; each selected discipline's design review record exists for this release candidate |
| Core deliverables | Design verification test plan with numeric limits (7.2); bring-up procedure; cost record bound to the cost drivers (8.2); order package and draft option sheet per ordered item |
| Profile deliverables | Per selected profile, its PG3 list. Electronics: sections E1–E7, rule reports, bill of materials, fabrication and assembly data, board 3D model. Firmware: detailed design, host unit tests, build manifest, pin-map check. Mechanics: model, drawings, stack-up, process review, fit check, thermal estimate. Market: label design, lab test plan |
| Judged against the specification | Every `R` and `A` entry due at or before PG3 |
| Judged against generic rules | Rule checks with no exclusion or severity change that lacks an owner deviation; manufacturer profile limits; datasheets |
| Automated checks | All bound `check:` entries; interface binding (firmware pin map vs schematic nets vs ICD-EF; outline vs ICD-EM); identical reference sets across bill of materials, placement file and purchase list; rule set diffed against the previous run |
| Human review | Owner's own look at the final data in the design tool; residual-risk notes; every profile value below `confirmed` that the design relies on |
| Cost / schedule | Cost record not stale; every line quoted or marked estimate; delta to v1 explained; target check if a target exists |
| Exit and record | Owner releases the design "for order", by hashes. All `I`/`D`/`T` entries listed as liens. Release record |

### ORDER — a human act in three recorded steps, once per ordered item

| Step | Who | Content | Record |
|---|---|---|---|
| Entry | Tool | PG3 go; package hashes equal the release record; cost record not stale; quotes inside validity | — |
| **O1** Quote capture, no payment | Owner | Walks the manufacturer's order form with the released package. Saves every option page and the quote as files | `orders/<id>/`, hashed |
| | Agent | Builds the option sheet from the captured files: every option, its value, its source | Option sheet |
| **O2** Cost check | Agent, then owner | Quote vs cost record; option sheet vs the ES manufacturing section and profile rules. A difference above the owner's threshold re-opens the cost record. **Cost approval 2** | Cost record revision; approval |
| **O3** Place | Owner | Confirms each part match; reviews the placement preview; pre-orders parts; pays; shipping, customs declaration, VAT number. Answers queries (agent drafts, never sends) | Order record |

Order record: manufacturer, date, order ID, options as ordered, quote hash, package hash, substitutions, queries and answers. A manufacturer-proposed change, including rails, tooling holes or panel edits made on the manufacturer's side, is refused in the order remarks or becomes a change record before it is accepted. The quoted lead time goes into the plan with status `quote`.

Three states stay separate, as on earlier projects: quotation requested, prototype order approved, production qualified. The third is outside this process.

### PG4 — Build received and test readiness

| Item | Content |
|---|---|
| Purpose | Units exist, are identified, are alive, and the test setup is ready |
| Entry | Units received; bring-up procedure approved at PG3 |
| Core deliverables | Issue list; test setups; equipment list with calibration status; result sheets rendered per sitting; test cases cover every `I`/`D`/`T` entry |
| Profile deliverables | Electronics: first-article record against the order record, bring-up log. Firmware: programmed, reported identity equals the manifest, integration tests on target. Mechanics: part first-article, physical fit. Prototype: unit register. Manufacturer: first article against the `unconfirmed` list |
| Judged against the specification | `I` entries; `T` entries bound to bring-up |
| Judged against generic rules | Acceptance class named in the specification; the manufacturer's own inspection evidence |
| Automated checks | Coverage: every `I`/`D`/`T` entry has a test case with limits; no test case without a requirement |
| Human review | Owner performs or witnesses first power |
| Cost / schedule | Invoice vs cost record; difference explained |
| Exit and record | Test readiness: go. First-article record, bring-up log, readiness record |

### PG5 — Verification complete

| Item | Content |
|---|---|
| Purpose | Every requirement has a verdict from evidence |
| Entry | PG4 go |
| Core deliverables | Test records; interface tests against the baselined ICD hashes; coverage matrix |
| Profile deliverables | Electronics: design verification results. Firmware: hardware-in-the-loop and timing results, release candidate. Mechanics: thermal measurement, ingress and impact pre-check, assembly trial. Market: bench pre-compliance record (7.3), substance file |
| Judged against the specification | All remaining entries |
| Judged against generic rules | Test method standards named in the compliance plan, as far as the bench allows |
| Automated checks | Matrix complete (10.3); every result bound to design, firmware, procedure and raw-data hashes; no blank verdict |
| Human review | Owner dispositions every `fail` and reads every `not_verified` by name |
| Cost / schedule | Cost record re-bound if the drivers or the bill of materials changed since PG3 |
| Exit and record | All verdicts recorded and dispositioned. Test report set, matrix snapshot |

### PG6 — Validation and close

| Item | Content |
|---|---|
| Purpose | The owner declares the end state |
| Entry | PG5 go |
| Deliverables | Validation scenarios of PG1 run by the owner; final revision data per selected discipline; final cost record; obligations register; status of every external step; per selected profile its PG6 list |
| Judged against | Section 7.4, item by item |
| Human review | Owner: is this the product I wanted? Anything it should do that no requirement states is a `requirement_gap` and a proposed specification change |
| Cost / schedule | **Cost approval 3.** Final unit cost by quantity break; plan closed with actuals |
| Exit and record | Owner signs "bench-tested and ready" for the identified unit(s), or signs the list of gaps. Nothing follows in this process |

### XL — External steps (outside the process)

Not a gate. Each external step comes from a selected profile, has its own task, date and report. The report is bound to the sha256 of the tested hardware, firmware and enclosure revisions. Until a report exists, every requirement bound to it is `not_verified`. A lab report is not a notified-body certificate. Whether XL is mandatory per project is decision D2.

## 6. Profiles

### 6.1 Mechanism

A profile is a hashed data file. Selecting it merges its content into the project.

| A profile supplies | Effect |
|---|---|
| `requirements` | Rows added to the named node, `status: proposed`, `source: profile:<id>`, each with a `trigger`. The owner approves them or rules "not applicable" |
| `tasks` | Plan entries with predecessors, attached to phases (section 9) |
| `gate_deliverables` | Items added to a gate's deliverable list |
| `checks` | Check, review-item and test-case definitions bound to the profile's requirements |
| `external_steps` | Steps performed by a manufacturer, lab or notified body, with a lead-time value |
| `owner_decisions` | Questions the owner must answer before a named gate |
| `transitions` | Dated legal or commercial changes, each with a re-check date |
| `values` | Sourced facts (limits, fees, formats), each with a status and a source |
| `conflicts`, `unconfirmed` | Named disagreements and gaps. Never silently empty |

**One status vocabulary for every value:**

| Status | Meaning | May a gate rely on it? |
|---|---|---|
| `published` | Read on the source's own page; `read_on` and `snapshot_sha256` recorded | Per D10 |
| `quoted` | Stated in a quote bound by sha256 | Yes, inside the quote's validity |
| `confirmed` | Written answer from the manufacturer or authority, or a first-article measurement | Yes |
| `conflict` | The source's own pages disagree | Only with the stricter value, and the row stays `not_verified` |
| `unconfirmed` | Not found, or recall | No |

| Act | Rule |
|---|---|
| Selection, omission | Owner decision, recorded with the profile hash, or with reason and date. Omitted profiles stay visible permanently |
| Later addition | A change record: rows added, gates re-opened, cost and plan effect |
| Profile revision | A change record. A limit that became less strict, a removed requirement row or a removed `unconfirmed` entry is listed as a **relaxation** and needs the owner's reason and a source. A project uses only owner-accepted profile hashes |
| Staleness | A value older than its `max_value_age_days` drops to `unconfirmed`. A new profile hash makes every row and task sourced from it stale until re-checked |
| Ordering | Core rule, not overridable by profile data: submit, option selection, part confirmation, payment and query answers are `actor: human` |

```yaml
schema_version: 1
profile: {id: "<family>.<name>", family: market|discipline|product_type|manufacturer|build_stage, revision: ""}
max_value_age_days: {default: 90}             # per block overrides allowed
sources: {KEY: {source_url: "", read_on: "", snapshot_sha256: "", basis: published_page | quote | written_answer | measurement}}
requirements: [{id: "", node: PS|ES|FS|MS|ICD-.., statement: "", trigger: "", method: "", gate: "", evidence: ""}]
tasks: [{id: "", name: "", phase: "", predecessors: [{id: "", type: FS, lag: 0}], resource: owner|agent|external:<who>}]
gate_deliverables: [{gate: "", item: ""}]
checks: [{id: "", kind: check|review_item|test_case|external, verifies: []}]
external_steps: [{id: "", who: "", lead_time: {v: null, unit: days, status: unconfirmed, src: KEY}}]
owner_decisions: [{id: "", question: "", due_gate: ""}]
transitions: [{what: "", date: "", recheck_by: "", src: KEY}]
values: {}                                    # every leaf: {v, unit, status, src, note}
                                              # a range is {min, max}; a set is {one_of: []}; never a bare list for either
conflicts: []
unconfirmed: []
```

### 6.2 Market profile: CE (in full)

**Read this first.** This profile is research input. EU acts were read on a government copy of the EU text that may lack later amendments; the Cyber Resilience Act (CRA) on an unofficial mirror; the official EU law site returned no text. Standard numbers are `[R]` and were not checked against the Official Journal. Re-check before signing anything.

**How CE works**

| Fact | Consequence | Label |
|---|---|---|
| Whoever markets the product under its own name is the manufacturer, wherever it is built | The owner carries the obligations. The contract manufacturer is a supplier | `[P]` |
| The law sets essential requirements. A harmonised standard cited in the Official Journal gives presumption of conformity for what it covers, in the cited edition. Using it is voluntary; partial use must be stated with the alternative solution | Requirements below read "meets the essential requirements, shown through the selected standard" | `[P]` |
| CE marking goes only on products for which a CE-marking act provides it, and on no other product | A product under no such act carries no CE mark and has no declaration | `[P]` Regulation 765/2008 Art. 30(2), read in the review round |
| One declaration covers every applicable act that requires one. It is kept up to date and translated as the member state requires | CE-020 | `[P]` EMC Art. 15 |
| An EU-established operator must exist (Regulation 2019/1020 Art. 4; GPSR Art. 16) | CE-002. If the owner is EU-established, the owner is that operator `[R]` | `[P]` / `[P2]` |
| Module A: the manufacturer must keep manufactured units conforming to the technical documentation; the mark goes on each unit | A duty after this process (7.5, obligations register) | `[P]` EMC Annex II |
| Documentation and declaration are kept 10 years after placing on the market | Counted from the last unit of the model `[R, Blue Guide not read; confirm]` | `[P]` |

**Conformity route** (CE-004; owner decision CE-D4)

| Case | Route | Label |
|---|---|---|
| EMC, LVD, RoHS | Module A, self-declaration. The law names no lab. A lab is the practical way to defensible radiated measurements `[R]` | `[P]` |
| Radio, safety and EMC (RED Art. 3(1)) | Module A | `[P]` |
| Radio, spectrum and the Art. 3(3) requirements | Module A only if harmonised standards are applied in full; otherwise a notified body. The radio cybersecurity standards are reported cited with restrictions `[S]` | `[P]` |
| CRA | Module A for default products; important class I needs a third party where standards are missing or partly applied; class II always | `[P2]` |

**Applicable legislation** (each a recorded "applies / does not apply, because" at PG1). Candidate standards are a starting list for CE-003, all `[R]`.

| Act | Trigger | CE mark and declaration? | Candidate standards `[R]` | Label |
|---|---|---|---|---|
| EMC 2014/30/EU | Finished apparatus for an end user; not radio equipment | Yes | EN 55032/55035; EN IEC 61000-6-1 to -6-4; EN IEC 61326-1; EN 61000-3-2, -3-3 | `[P]` |
| LVD 2014/35/EU | Rated input or output 50–1000 V AC or 75–1500 V DC | Yes | EN IEC 62368-1; EN 61010-1; EN 60335-1 | `[P]`; limits `[R]` |
| RED 2014/53/EU | Any intentional radio, including an embedded certified module. Replaces EMC and LVD; safety has no voltage floor `[R]` | Yes | EN 300 328, EN 301 893, EN 300 220; EN 301 489 series; EN 62311/62479 | `[P]` |
| RED Delegated Reg. 2022/30 | Radio equipment under Art. 3(3)(d), (e), (f) placed 1 Aug 2025 to 10 Dec 2027 | Part of RED | EN 18031-1, -2, -3 | `[P]` Commission page; window `[S]` |
| RoHS 2011/65/EU | Any electrical or electronic equipment | Yes | EN IEC 63000 | `[P]` |
| CRA 2024/2847 | Product with digital elements and a data connection, including hardware or software components placed on the market separately | Yes, from 11 Dec 2027 `[R]` | In preparation | `[P2]`, dates `[P]` |
| Machinery 2006/42/EC, then Reg. 2023/1230 | Machinery, safety component, or partly completed machinery | Yes; partly completed: declaration of incorporation, no CE under that act | EN ISO 12100, EN ISO 13849-1, EN 60204-1 | `[S]` |
| Batteries Reg. 2023/1542 | Contains or ships with a battery | For the battery `[S]`; date not confirmed | EN 62133-2 | `[S]` |
| GPSR 2023/988 | Consumer products, placed from 13 Dec 2024. Art. 19: information duties for online offers `[S]` | **No** | — | `[P2]`; scope `[R]` |
| REACH 1907/2006 Art. 33 | Any article; 0.1 % w/w per component article `[R]`; database notification `[S]` | **No** | — | `[S]` |
| WEEE 2012/19/EU | Placed on a national market, business customers included; representative per member state for distance sales `[R]` | **No** (bin mark) | EN 50419 | `[R]` |
| Packaging Reg. 2025/40 | Packaged goods; applies from 12 Aug 2026; national registration | **No** | — | `[S]` |
| Ecodesign measures; RED common charger; Product Liability Directive 2024/2853; Data Act | Standby power or a shipped power supply; listed device categories; products placed from 9 Dec 2026; connected products | Not checked | — | `[R]` each; **could not confirm** |

**Legislation in transition** (profile `transitions`; re-check before PG1 and before PG6)

| Change | Date | Label |
|---|---|---|
| CRA reporting (Art. 14) applies, also to in-scope products placed before 11 Dec 2027 | since 11 Sep 2026 | `[P]` date; `[P2]` Art. 69 |
| Machinery Regulation 2023/1230 replaces Directive 2006/42/EC | 20 Jan 2027 | `[S]` |
| Batteries: removable by the end user | 18 Feb 2027 | `[S]` |
| RoHS exemption expiries (several lead entries) | from 30 Jun 2027; one entry reported as both 31 Dec 2026 and 31 Dec 2027 | `[S]`, **could not confirm** |
| RED 2022/30 repealed; CRA main obligations apply | 11 Dec 2027 | `[P]` Commission page, not the Official Journal text |
| Digital declaration of conformity (omnibus proposal) | in negotiation mid-2026; adoption not confirmed | `[S]` |

A product designed to RED 2022/30 alone and still sold after 11 Dec 2027 needs the CRA rows. The profile switches them on by trigger date.

**Requirements the profile adds.** Gate `XL` = closed only by an external report. Gate `POST` = an owner act after this process, held in the obligations register. "CE act applies" = at least one act with "Yes" above applies to the sold item.

| ID | Node | Statement (short) | Trigger | Method | Gate | Evidence |
|---|---|---|---|---|---|---|
| CE-001 | PS | Each applicable and each excluded act is recorded with a reason | always | A | PG1 | Applicability record |
| CE-002 | PS | The legal manufacturer and the EU responsible operator are named | always | R | PG1 | Economic-operator record |
| CE-003 | PS | Each standard is listed with edition, date, full or partial use, citation status | CE act applies | A | PG2 | Standards list |
| CE-004 | PS | The conformity route per act is stated and justified | CE act applies | A | PG2 | Route record |
| CE-005 | PS | A risk analysis covers safety and EMC phenomena | always | A | PG2, PG5 | Risk analysis |
| CE-006 | PS | Emissions meet the essential requirements, shown through the selected standard, in every representative configuration | EMC or RED | T | XL | Lab report; pre-compliance is indicative |
| CE-007 | PS | Immunity likewise, with performance criteria | EMC or RED | T | XL | Lab report |
| CE-008 | PS | Electrical safety meets the safety objectives | LVD range; any radio; or consumer product under GPSR (risk analysis, no CE under GPSR) | R, T | PG3, PG5 | Safety report; GPSR risk analysis |
| CE-009 | PS | Radio spectrum and RF exposure requirements are met | radio | T | XL | Radio report; module integration assessment |
| CE-010 | FS | Network, privacy and fraud protection requirements are met | Art. 3(3)(d)–(f) radio placed before 11 Dec 2027 | A, T | PG5 | Assessment record |
| CE-011 | ES, MS | Every bill-of-materials line, the bare board, its finish, the solder and the mechanical parts have RoHS evidence; each exemption has its expiry date | RoHS | A, R | PG5 | Material declarations |
| CE-012 | PS | Listed substances above 0.1 % per component article are identified and communicated | always | A | PG5 | Art. 33 statement |
| CE-013 | PS | WEEE and packaging registration and marking exist per country of sale | placed on a national market | R | POST | Registration record; artwork at PG6 |
| CE-014 | MS | The battery is compliant and user-removable, unless a listed exception applies `[R]` | battery; removability from 18 Feb 2027 | R, I | PG3, PG4 | Battery record |
| CE-015 | PS | Machinery classification is decided; incorporation documents exist | built into machines | A | PG1 | Classification record |
| CE-016 | FS | A cybersecurity risk assessment and product class exist | digital elements; mandatory from 11 Dec 2027 | A | PG3 | Risk assessment |
| CE-017 | FS | A machine-readable software bill of materials is bound to the firmware hash | as CE-016 | R | PG5 | Software bill of materials |
| CE-018a | PS | A reporting contact and procedure exist | digital elements, any placing date | R | PG6 | Procedure |
| CE-018b | FS | Vulnerability handling, update mechanism and support period are defined | placed from 11 Dec 2027, or substantially modified after it | R | PG6 | Procedure |
| CE-019 | PS | The technical documentation index is complete against the annexes | CE act applies | R | PG6 | Index with sha256 per item |
| CE-020 | PS | The draft declaration names every applicable act that requires one, with dated standards; for radio a full or simplified declaration accompanies each unit `[R]` | CE act applies | R | PG6 draft; signing POST | Draft declaration |
| CE-021 | MS | CE mark (only if a CE act applies), identification, name and postal address are on the product; electronic address when GPSR or CRA applies | always | R, I | PG3 artwork, PG6 on the unit | Label drawing; photo |
| CE-022 | PS | Instructions and safety information exist in each sales language; for radio, frequency band and maximum power `[R]` | always | R | PG6 | User documentation |
| CE-023 | PS | Every test report names the hardware, firmware and enclosure revision tested | always | R | PG5, XL | Report binding |
| CE-024 | PS | Any change after testing is assessed for re-test | change after CE-006..010 | A | each change | Change impact record |
| CE-025 | ICD-EX | Integration conditions and limits are handed to the integrator | module profile | R | PG6 | Integration manual |
| CE-026 | PS | Retention, production conformity and post-release duties are assigned to a named person | always | R | PG6 | Obligations register |
| CE-027 | ES | Board finish and assembly solder are lead-free; a leaded finish is a forbidden order option | RoHS | R | PG3, O2 | Option sheet check |

By construction `not_verified` at PG6 unless the external step or the later owner act is done: CE-006, CE-007, CE-009, CE-013, signing under CE-020. The declaration at PG6 shows them as such. Bench pre-compliance never sets them to `pass`.

**Tasks, external steps, owner decisions**

| Kind | ID | Content | Predecessors | Resource / due |
|---|---|---|---|---|
| Task | CE-T1 | Obtain the acts as files from the official site; agent records sha256 | PG0 | owner |
| Task | CE-T2 | Applicability and economic-operator records | CE-T1 | agent |
| Task | CE-T3 | Standards list; purchase of standards | CE-T2 | agent; owner buys |
| Task | CE-T4 | Conformity route; risk analysis v1 | CE-T3 | agent |
| Task | CE-T5 | Lab test plan: configurations, modes, performance criteria | PG2 | agent |
| Task | CE-T6 | Label, marking and manual drafts | PG2 | agent |
| Task | CE-T7 | Material-declaration collection | bill of materials released | agent |
| Task | CE-T8 | Bench pre-compliance, one task per activity the inventory supports | PG4 | owner |
| Task | CE-T9 | Documentation index, draft declaration, obligations register | PG5 | agent |
| External | CE-X1 | Lab booking and test; lead time `unconfirmed` | CE-T5, PG4 | external:lab |
| External | CE-X2 | Notified body, only where the route needs one | CE-T4 | external:notified body |
| Decision | CE-D1 | Is the external lab test mandatory for this project (D2)? | — | PG1 |
| Decision | CE-D2 | EU responsible operator; is the owner EU-established? | — | PG0 |
| Decision | CE-D3 | Member states and languages | — | PG1 |
| Decision | CE-D4 | Route for radio and for the CRA class | — | PG2 |
| Decision | CE-D5 | Declared support period; who handles vulnerability reports | — | PG1 |
| Decision | CE-D6 | Who holds the 10-year retention and the other post-process duties | — | PG6 |

**Technical documentation index** (items the index must point at) `[P]`: general description; design and manufacturing drawings and schemes; descriptions needed to understand them; standards applied in full or in part and the solutions adopted where not; design calculations and examinations; test reports; risk analysis. Radio adds photos, firmware versions affecting compliance, and user information `[P]`. The CRA adds the cybersecurity risk assessment, the software bill of materials and the vulnerability-handling process `[P2]`.

**Changes that re-open a test report** `[R]`: layout or stackup; clock or switching frequency or edge rate; power-supply topology or filter parts; firmware that changes clocking, I/O activity, radio parameters or tested modes; enclosure material, seams or apertures; connectors, cable type or length; antenna or radio module; substitute parts in the EMC or safety path, including manufacturer substitutions; a new edition of a cited standard.

**Mistakes this profile exists to prevent:** treating a manufacturer's or module's certificate as the product's conformity; a declaration that omits an act, lists an act that has no declaration, or cites standards without dates; testing one configuration and shipping another; assuming a product below 50 V has no safety obligation; calling a board a component while selling it openly; CE-marking a product no CE act covers; treating bench pre-compliance as a pass.

**Unconfirmed in this profile:** all standard numbers and editions; RoHS exemption dates; battery CE-marking date; machinery classification of a control board sold without a motor (**not found**); CRA reporting deadlines; the start of the 10-year retention; the last table row of acts; GPSR, REACH, WEEE and packaging primary texts.

### 6.3 Discipline profile: electronics (in full)

**Specification node:** ES plus its side of ICD-EF, ICD-EM and ICD-EX.

**One design review record per release candidate, with seven sections.** One reviewing session reviews the candidate. Each section has its own exit state. Only E2 has a separate early sign-off, because it is the basis for layout.

| Section | Judged against the specification | Judged against generic rules | Exit |
|---|---|---|---|
| E1 Key parts | Parts that fix the architecture, against power, performance, component policy, cost | Datasheets, vendor checklists, errata; exact orderable part number with suffix; stock and lifecycle as dated observations | Each key part has evidence against its parent requirements, or is listed |
| E2 Schematic | Functions present; pin table equals ICD-EF and ICD-EX; rails, sequencing, protection, default states, test access | Electrical rule check with no exclusion or severity change; symbol pins vs datasheet; supply voltage of every part vs its rail | Signed off as the basis for layout. A pin swap during layout re-opens E2 and ICD-EF |
| E3 Component contract | Each per-reference limit cites a parent requirement; ambient and maximum voltage come from the specification | Ratings, derating, exact identity | Every populated reference has limits, evidence and no open issue, or is listed |
| E4 Placement | Outline, mounting keep-outs by head size, height limits for the top and bottom side, connector positions (from ICD-EM), isolation zones | Courtyards, orientation marks, fiducials, decoupling locality; manufacturer assembly limits | Every mechanical row has a verdict. Fit alone does not show the board can be routed; a routing trial of the critical area is part of the evidence |
| E5 Layout | Layer roles, width per declared current, impedance targets, length limits | A fresh design rule check on the final bytes, including schematic-to-board consistency; rule set equals the manufacturer profile's recommended values, or the owner-set margin where only a minimum is published | No unconnected item; every finding fixed or dispositioned; every exclusion matches an owner deviation |
| E6 Physics | Ampacity, impedance, thermal against stated values | Estimates on the selected stackup | `fail` possible on an estimate; `pass` only on `confirmed` or `quoted` stackup values; otherwise `not_verified` |
| E7 Outputs | Fabrication notes equal the ES manufacturing section; bill of materials and placement match the variant | Files regenerated from the released bytes; drill and copper exported together; formats per the manufacturer profile | Package hash recorded for the order |

A report that may be truncated states whether it is complete. An incomplete report proves no absence.

| Kind | Content |
|---|---|
| Requirements | None of its own. It supplies the ES section list (4.2) and requires every ES section to be in a state |
| Checks | Electrical rule check; design rule check; pin table vs ICD-EF; outline and holes vs ICD-EM; supply voltage vs rail; reference-set equality across outputs; rule set vs manufacturer profile |
| Review items | One per section E1–E7, each with the reviewing agent's evidence table |
| Tasks | `EL-T1` block diagram, power tree, key parts → `EL-T2` schematic (FS) → `EL-T3` E2 sign-off (FS, reviewer then owner) → `EL-T4` placement and E4 (FS) → `EL-T5` layout and E5 (FS) → `EL-T6` E6 analyses (SS with EL-T5) → `EL-T7` outputs and E7 (FS) → `EL-T8` first article and bring-up (FS after build) → `EL-T9` design verification tests |
| Gate deliverables | PG2: block diagram, power tree, key parts, ES. PG3: review record E1–E7, hashes, rule reports, bill of materials, fabrication and assembly package, board 3D model. PG4: first-article record, bring-up log. PG5: results per test case. PG6: final revision data |
| Owner decisions | Acceptance class (D9); design margin over manufacturer minima; assembly process |

**Mistakes observed on earlier projects that these sections target:** a receiver part needing a higher supply than its rail provided, found only at bring-up (E2); two thirds of references without an exact orderable part at quotation time because sourcing started after layout (E1, E3); routing on a provisional stackup with no manufacturer chosen (E5, E6); a 3D model with the wrong contact count and a wrong model variant linked (E4, ICD-EM); a bill-of-materials export corrupted by separator characters inside attributes (E7).

### 6.4 Manufacturer profile: board manufacturer schema and the JLCPCB instance (in full)

**Family-specific `values` schema** (added to 6.1). Every leaf is `{v, unit, status, src, note}`; limits are labelled `absolute` or `recommended`.

```yaml
manufacturer: {id: "", name: "", region: ""}            # region drives the customs block
fabrication:
  capability_model: flat | classes | per_stackup        # how limits are expressed
  layers: {}; materials: {}; thickness: {}; copper_weights: {}
  trace_space: []            # rows keyed by copper weight and layer count; absolute and recommended
  drill: {}; annular_ring: {}; clearances: {}; solder_mask: {}; silkscreen: {}
  finishes: {}; via_options: {}; board_size: {}; panel: {}; outline_tolerance: {}
  impedance: {named_stackups: {}, dielectric: {}, tolerance: {}, report: {}}
assembly:
  services: {}               # tier limits: sides, layers, quantity, size, smallest package, pitch, inspection
  part_identity: catalogue_id | mpn
  part_classes: {}; sourcing: {}; through_hole: {}; rails_fiducials: {}
  rotation_convention: {}    # zero reference, sign, precedence on conflict
  fees: {}; foreign_boards_accepted: {}
files:
  fabrication: {accepted: {}, preferred: {}, drill: {}, archive: {}}
  bom: {formats: {}, columns: {}, rules: [], template_sha256: ""}
  placement: {formats: {}, columns: {}, units: {}, origin: {}, layer_values: {}, rotation: {}, template_sha256: ""}
evidence: {ipc_class: {}, electrical_test: {}, certificates: {}, declarations: {}, reports: {}, board_marking: {}}
commercial: {moq: {}, lead_times: {}, payment: {}, shipping: {}}
ordering: {steps: [], api: {}, manufacturer_revision_id: {}}   # step: name, actor: human|manufacturer|agent_prepares, blocking
supplier_acceptance_required: []   # design features that deviate from a recommendation
```

The schema allows what other manufacturers do differently: native design files as input, part identity by exact manufacturer part number, reports on request, a manufacturer-side revision per upload (`[P]`, one page each); capability as classes or per-stackup rule sets (`[S]`).

A **part manufacturer** (enclosure, machined or printed parts) uses the same frame with `fabrication` replaced by `process` (process, materials, minimum wall and feature, draft, tolerances, finishes) and `files` by model and drawing formats. To be written with the mechanics profile.

**JLCPCB instance.** Every value is one automated page read on 2026-11-20. No page snapshot was saved, so `snapshot_sha256` is empty and no value is above `published`. Compact notation: the block header gives `status` and `src` for every leaf in the block; a leaf overrides it. The data file expands this per leaf.

```yaml
manufacturer: {id: jlcpcb, name: JLCPCB, region: CN}
max_value_age_days: {default: 90, fees_usd: null, eu_import: null}     # the two short windows are owner numbers (D5, D17)
sources:        # all: read_on 2026-11-20, basis published_page, snapshot_sha256 "" (none saved); URLs in section 14
  [CAP, PCBA, PRICE, IMP, BOM, CPL, MARK, TIME, CERT, FAQ, FAQ2, EUFAQ, VAT, RAIL, PRE, LEAD, ORDER, GERB, IPCQ]
fabrication:                                   # block: status published, src CAP
  capability_model: flat
  layers: {min: 1, max: 32}
  thickness_mm: {one_of: [0.4, 0.6, 0.8, 1.0, 1.2, 1.6, 2.0], max: {status: conflict, v: "4.5 in the table, 3.2 in the FAQ"}}
  thickness_tolerance: "+/-10 % at >= 1.0 mm; +/-0.1 mm below"
  copper_oz: {outer_multilayer: {one_of: [1, 2]}, outer_2layer: {one_of: [1, 2, 2.5, 3.5, 4.5]}, inner: {one_of: [0.5, 1, 2]}}
  trace_space_mm:                              # absolute minima; no recommended value published
    - {copper_oz: 1, layers: "1-2", absolute: {track: 0.10, space: 0.10}}
    - {copper_oz: 1, layers: "4+",  absolute: {track: 0.09, space: 0.09}}
    - {copper_oz: 2, layers: "2",   absolute: {track: 0.16, space: 0.16}}
    - {copper_oz: 2, layers: "4+",  absolute: {track: 0.15, space: 0.15}}
  via_mm: {hole: {absolute: 0.15, recommended: 0.2}, pad: {absolute: 0.25}}
  pth_ring_mm: {two_layer_1oz: {recommended: 0.25, absolute: 0.18}, multilayer_1oz: {recommended: 0.20, absolute: 0.15}}
  npth_hole_mm: {absolute: 0.50}
  hole_tolerance_mm: {pth: "+0.13/-0.08", position: 0.075}
  clearance_mm: {via_to_track: {absolute: 0.2}, pth_to_track: {absolute: 0.28, recommended: 0.35}, npth_to_track: {absolute: 0.2},
                 copper_to_routed_edge: {absolute: 0.2}, copper_to_vcut: {absolute: 0.4}}
  mask_bridge_mm: {green_1oz: 0.10, black_white_1oz: 0.13, any_2oz: 0.20}
  silkscreen_mm: {line: 0.15, text_height: 1.0, pad_clearance: 0.15}
  finishes: {one_of: [HASL_leaded, HASL_lead_free, ENIG, OSP], note: "ENIG required for 0.2-0.25 mm BGA pads; HASL_leaded forbidden when CE-027 applies"}
  via_filled_capped_hole_mm: {min: 0.15, max: 0.55}
  board_size_max_2layer_mm: {status: conflict, v: "670 x 600 and 1020 x 600 on the same page"}
  outline_tolerance_mm: {routed: 0.2, routed_precision: 0.1, vcut: 0.4}
  impedance: {tolerance_pct: {status: conflict, v: "10; 5 on request per the page FAQ"}, stackup_families: {one_of: [JLC04161H, JLC06161H], src: IMP},
              report: {status: unconfirmed}}
assembly:                                      # block: status published, src PCBA
  part_identity: catalogue_id
  foreign_boards_accepted: {v: false, src: FAQ}
  services:
    economic: {sides: 1, layers: {one_of: [2, 4, 6]}, thickness_mm: {min: 0.8, max: 1.6}, qty: {min: 2, max: 50},
               min_passive: "0402", ic_pitch_mm: 0.4, bga_pitch_mm: 0.5, rails_fiducials_required: false}
    standard: {sides: 2, layers: {min: 1, max: 32}, qty: {min: 2, max: 80000}, board_min_mm: {x: 70, y: 70},
               min_passive: "01005", ic_pitch_mm: 0.35, bga_pitch_mm: 0.3, rails_fiducials_required: true}
  panel_max_mm: {x: 250, y: 250}
  rail_width_mm: {status: conflict, v: "3 (5 for assembly) on CAP; 5 on RAIL"}
  fiducial_edge_mm: {status: conflict, v: "3.35 on RAIL; 3.85 on CAP"}
  rotation_convention: {zero: "tape-and-reel orientation, not the CAD library's", on_conflict: "silkscreen wins over the placement file", src: FAQ2}
  unmatched_parts: {v: "not placed; no error raised", src: FAQ2}
  fees_usd: {status: conflict, src: PRICE, note: "FAQ shows older rounded figures; page warns of exchange drift",
             setup_economic: 8.18, setup_standard_single: 25.56, setup_standard_double: 51.12,
             feeder_extended_economic: 3.07, feeder_any_standard: 1.53, smt_joint: 0.0016, confirm_placement: 0.45}
files:                                         # block: status published
  fabrication: {preferred: "Gerber with Protel file extensions", drill: "Excellon, mm, decimal, absolute origin", archive: zip, src: GERB}
  bom: {formats: {one_of: [csv, xls, xlsx]}, columns: [Comment, Designator, Footprint], rules: ["designators are upper-cased: case must not distinguish parts"], src: BOM}
  placement: {formats: {one_of: [csv, xls, xlsx]}, columns: [Designator, Mid X, Mid Y, Layer, Rotation], units: mm,
              layer_values: {one_of: [Top, Bottom]}, rotation: "degrees, positive counter-clockwise", origin: {status: unconfirmed}, src: CPL}
evidence:                                      # block: status published, src CERT
  certificates: ["UL E479892", "ISO 9001:2015", "IATF 16949:2016", "ISO 13485:2016", "ISO 14001:2015"]   # scope per site not stated
  declarations: ["REACH SVHC statement (247 substances; the list is reported at 253 since Feb 2026 [S]: out of date)",
                 "RoHS certificate of conformity", "RoHS test report"]                                   # manufacturer-level, not product-level
  ipc_class: {status: unconfirmed, src: IPCQ}
  board_marking: {default: none, order_number_mark: "withdrawn 2026-05", src: MARK}
commercial:                                    # block: status published
  moq: {pcba: 2, src: PCBA}
  build_time: {two_layer_5pcs: "24 h", four_layer: "2-5 days", six_layer: "6-7 days", config: "<= 100 x 100 mm, 1.6 mm, HASL", src: TIME}
  payment: {parts_preorder: "prepaid; final price within 48 h; then a 1 h payment window", src: PRE}
  query_pause: {v: "an order with an open query stops until the customer answers", src: LEAD}
  eu_import: {b2b: "formal customs clearance at normal tariff; VAT number required", handling_fee_per_declaration_line_eur: 2, since: "2026-11-01",
              src: EUFAQ, note: "the manufacturer's summary of EU law; confirm with the customs authority or accountant"}
ordering:
  api: {v: null, status: unconfirmed}
  steps:                                       # src ORDER, FAQ2, PRE, LEAD, EUFAQ
    - {name: "upload fabrication files, choose options, read quote", actor: human, blocking: true}
    - {name: "upload BOM and placement file, confirm each part match", actor: human, blocking: true}
    - {name: "review placement preview", actor: human, blocking: true}
    - {name: "pre-order or consign missing parts", actor: human, blocking: true}
    - {name: "pay", actor: human, blocking: true}
    - {name: "engineering audit", actor: manufacturer, blocking: true}
    - {name: "answer engineering queries", actor: human, blocking: true}
    - {name: "shipping method, customs declaration, VAT number", actor: human, blocking: true}
conflicts: [max_thickness, max_2layer_size, impedance_tolerance, rail_width, fiducial_edge, fees_faq_vs_price_page]
unconfirmed: [ipc_class, electrical_test_terms, impedance_report_or_coupon, microsection_report, placement_origin, gerber_x2, odb_ipc2581,
              drill_pth_npth_split, reflow_profile, bare_pcb_moq, eu_carrier_times_and_prices, placement_confirmation_workflow,
              quote_form_options, ordering_api, lcsc_relationship, recommended_track_space, recommended_via_pad, recommended_clearances,
              manufacturer_side_rail_edits]
```

**Confirm before order.** For every row: the agent drafts the question; the owner sends it through the manufacturer's support channel, or reads the answer at O1; the answer is saved under `profiles/answers/` with its sha256; a design that relies on the item carries a `not_verified` row until then. A conflict uses the stricter value meanwhile.

| Item | Resolved by | Blocks, if the design relies on it |
|---|---|---|
| IPC performance class; per-order reports (microsection) | Written answer. May decide the manufacturer (D9) | PG3 |
| Impedance report or coupon; impedance tolerance (conflict) | Written answer | PG3; the impedance row stays `not_verified` after fabrication without it |
| Electrical-test terms | Written answer or O1 | ORDER |
| Recommended track, space, via pad and clearances | Written answer; until then the margin is an owner-set ES requirement | PG3 (E5) |
| Maximum thickness; maximum 2-layer size (conflicts) | Written answer | PG2 |
| Rail width; fiducial edge distance (conflicts); manufacturer-side rail edits | Written answer; first article | PG3 (E4) |
| Placement-file origin; placement confirmation workflow | O1 capture; the placement preview | O3 |
| Gerber X2; ODB++ / IPC-2581; drill split plated / non-plated | O1 capture; treat as not accepted meanwhile | PG3 (E7) |
| Quote-form options; bare-board minimum quantity; carrier times and prices; fees (conflict) | O1 capture | O2 |
| Reflow profile | Written answer | PG3 (E3, part ratings) |
| Ordering interface; relation to the parts distributor | Written answer; no effect on the human acts | — |
| EU import rules and fees | Customs authority or accountant (D17) | O2 |

**Requirements, checks, tasks and decisions the profile adds**

| Kind | Content |
|---|---|
| Requirements (ES) | `JLC-001` design rules use the recommended value where one is published; where only an absolute minimum is published, the margin above it is an owner-set ES value, and the check reports `not_verified` until it is set · `JLC-002` the stackup is a named stackup when impedance is required · `JLC-003` a polarity mark on silkscreen for every polarised part · `JLC-004` rails and fiducials per the chosen assembly tier · `JLC-005` no part distinguished by designator case · `JLC-006` the marking choice is stated as an order field |
| Checks | Rule set vs profile limits; bill of materials and placement columns vs the template; identical reference sets across bill of materials, placement file and purchase list, with not-fitted parts excluded and listed; every catalogue number traced to an explicit supplier field, never relabelled from another distributor's number; every assembled line matched; option sheet vs ES and CE-027 |
| Review item (human) | Placement preview: orientation of every polarised part, with a screenshot hash. No rotation offset is applied blindly |
| Tasks | `JLC-T1` questions sent (owner; from PG2) → `JLC-T2` O1 quote capture → `JLC-T3` part matching and pre-order → `JLC-T4` build, external, duration from the quote → `JLC-T5` shipping and customs, external → `JLC-T6` query answers (owner allowance, D11) |
| Gate deliverables | PG2: `unconfirmed` list read, questions drafted. PG3: order package, draft option sheet. ORDER: quote capture, order record. PG4: first article against the `unconfirmed` and `conflicts` lists |
| Owner decisions | Assembly tier; confirmation level (D10); import handling (D17) |

**Fiducials on the board: decided by the owner, 2026-11-21.** This paragraph is not a proposal. The owner stated it on 2026-11-21, and it sharpens `JLC-004`: a board is ready for production only when every side that carries surface-mounted parts to be placed has its fiducials on the board itself. The only alternative is a deviation the owner confirms: that the fiducials are provided on the production panel instead, recorded with its reason, the owner's name, the date and the sha256 of the board it applies to. A record without a name or a date, or one made for other board bytes, does not count; the agent never writes it. How many fiducials, their copper diameter, their mask opening and the copper-free distance around them are values of this profile, each with its source; a value that is not stated leaves the row `not_verified`, and under a confirmed deviation the row reads `waived`, with who confirmed it and when.

**Mistakes this profile exists to prevent:** designing to absolute minima; choosing a stackup that is not a named one and expecting impedance to hold; assuming design-tool rotation equals machine rotation; leaving a line unmatched and assuming it will be placed; choosing the economic tier for a board that needs two sides or fine pitch; using the withdrawn order-number placeholder; ordering a leaded finish for a product under RoHS; treating manufacturer-level substance certificates as product evidence; costing an EU order without duty and handling fees.

### 6.5 Build-stage profile: prototype (in full)

| Kind | Content |
|---|---|
| Purpose | A small number of units to prove the design on the bench |
| Requirements (PS) | `PR-001` the quantity has a stated reason (spares for destructive tests, lab sample, manufacturer minimum) · `PR-002` every report states n and that results show conformance of the tested unit(s) only · `PR-003` every unit is in the unit register with serial, revision, variant and rework history |
| Allowed | Hand rework, recorded per unit and reference; bodge wires, recorded with photo hash; debug firmware for bring-up only |
| Not allowed | A verdict from a reworked unit without the rework listed in the test record; verification on a debug build |
| Checks | Each test record's unit exists in the register; rework state in the record equals the register; firmware in a verification record is not a debug build |
| Tasks | `PR-T1` unit register on receipt → `PR-T2` rework log (continuous) → `PR-T3` next-revision issue list, each item accepted or scheduled by the owner |
| Gate deliverables | PG3: test access reviewed; spare footprints and not-fitted options listed. PG4: unit register. PG6: issue list ruled |
| Owner decisions | Quantity (PG0); who may rework units |
| Excluded | Yield, process capability, production test fixture, production programming: recorded as "outside this process" |

Build-stage vocabulary from industry is convention with no standards body behind it `[S]`. Only the prototype stage is defined here. One rule of production readiness is already decided by the owner (2026-11-21) and stated in 6.4: fiducials on the board, or an owner-confirmed deviation that they are on the production panel.

### 6.6 Product-type profile: finished product (in full)

| Kind | Content |
|---|---|
| Definition | Sold to an end user, or openly (web shop). An openly sold bare board is a finished product for EMC purposes `[R]` |
| Requires | The mechanics profile, or the recorded ruling "sold without enclosure" with its EMC and safety consequences |
| Requirements (PS) | `FP-001` the shipped configuration is defined: enclosure, cables, power supply, accessories · `FP-002` user documentation exists in each sales language · `FP-003` labelling and packaging are defined · `FP-004` system tests run in the shipped configuration |
| Checks | Test records for `FP-004` name the shipped configuration; label and manual verified on the unit (review item) |
| Tasks | `FP-T1` define the shipped configuration (PG1) → `FP-T2` manual and label drafts (P3) → `FP-T3` shipped-configuration tests (P5) |
| Gate deliverables | PG1: shipped configuration. PG5: tests in it. PG6: manual and label on the unit; with a market profile, its rows due up to PG6, and the `XL` and `POST` rows listed with status |
| External steps | With CE: emissions, immunity and radio tests on the complete product |
| Owner decisions | Is the board sold openly (D13); accessories shipped |

### 6.7 Product-type profile: module for integration (in full)

| Kind | Content |
|---|---|
| Definition | Sold only to manufacturers who build it into their own product. The integrator carries conformity of the final product `[S]` |
| Boundary | A component counts as apparatus only when intended for incorporation by the end user `[P]`. Selling the same board openly switches to 6.6 |
| CE mark | Allowed only if a CE-marking act applies to the module itself: a radio module under RED `[S]`; LVD-range equipment; machinery safety component; CRA from 11 Dec 2027. Otherwise CE-019 to CE-021 are ruled not applicable and the module carries no CE mark `[P]` |
| CRA | A module with firmware placed on the market separately is a product with digital elements in its own right `[P2]`. CE-016 to CE-018 apply to the module, not only to the integrator |
| Requirements | `MOD-001` (PS) the integration envelope is stated: supply, mounting, cabling, enclosure assumptions, host interface · `MOD-002` (ICD-EX) ICD-EX is baselined, versioned and published to integrators · `MOD-003` (PS) tests run in a stated reference configuration · `MOD-004` (PS) sales are restricted in writing to integrators |
| Integration manual (CE-025) | Acts applied and not applied; test configuration and results as information; installation conditions; firmware version and software bill of materials; safety ratings and insulation limits; substance status; declaration of incorporation if machinery applies |
| Tasks | `MOD-T1` integration envelope (PG1) → `MOD-T2` reference configuration built (P4) → `MOD-T3` integration manual (P6) |
| Gate deliverables | PG2: ICD-EX. PG5: reference-configuration tests. PG6: integration manual |
| Still owed with CE | Substance status as a supply-chain declaration `[R]`; REACH communication; every act whose trigger the module itself meets |
| Owner decisions | Scope of external tests: reference-configuration tests, or none with the rows `not_verified` |

### 6.8 Discipline profile: firmware (outline; gate deliverables and interface obligations complete)

Phase model named after IEC 62304 clause 5 `[S]`; no compliance claim. Sub-reviews: none yet; PG3 reviews the deliverables directly.

| Gate | Deliverables |
|---|---|
| PG2 | Architecture; toolchain with versions; FS; firmware side of ICD-EF and ICD-FH |
| PG3 | Detailed design; unit tests on the host with results; build manifest (version, commit, binary sha256, toolchain); pin map checked against ICD-EF and the schematic nets, build fails on mismatch |
| PG4 | Flashed identity read back from the device equals the manifest; hardware-revision check; integration tests on target |
| PG5 | Hardware-in-the-loop tests driving real I/O; timing measurements against budgets; release candidate |
| PG6 | Release record: version, commit, binary sha256, toolchain, compatible hardware revision(s), ICD hashes, test-report hash, known anomalies |

| Interface obligation | Rule |
|---|---|
| Reported identity | Template FS requirement: the device shall report firmware version and build hash on request. Without it the `firmware` field of every test record is `not_verified` |
| Identities | Hardware revision, firmware version, protocol version and quote issue are four separate identities |
| ICD-EF | Firmware never synthesises a hardware state the board does not provide. A pin change is an ICD change first |
| Binding | A local binary hash does not prove what is running. The device reports its identity; the test record stores it |
| Authority | Building and flashing are separate acts. Flashing shared hardware needs the owner's permission |

To be written: requirement and task IDs; coding standard; unit-test coverage rule; problem log; update and security policy (with the CRA rows when CE is selected); test-rig ownership.

### 6.9 Discipline profile: mechanics (outline; gate deliverables and interface obligations complete)

Named standards only `[R]`: ISO 128 and 129-1 (drawings), ISO 1101 and 8015 (geometric tolerancing), ISO 2768 or 22081 (general tolerances), ISO 286 (fits), IEC 60529 (ingress), IEC 62262 (impact). Sub-reviews: none yet; PG3 reviews the deliverables directly.

| Gate | Deliverables |
|---|---|
| PG2 | Concept layout; process choice; MS; mechanics side of ICD-EM |
| PG3 | 3D model; drawings with datums tied to ICD-EM; tolerance stack-up for board-to-enclosure, connector-to-aperture and button stacks; process review against the part manufacturer's rules; interference and clearance report against the board model, bound to both hashes; thermal estimate |
| PG4 | Part first-article: ballooned drawing, measured values; physical fit of the built board |
| PG5 | Thermal measurement at maximum load in the closed enclosure; ingress and impact pre-check; assembly trial with timing |
| PG6 | Final drawings and model; assembly instruction |

| Interface obligation | Rule |
|---|---|
| ICD-EM | Outline, holes, connector positions and height limits come from the ICD, not from either design file |
| Exchange | Board model as STEP with the native origin; every modelled reference exactly once; the exchange file hash recorded on both sides |
| Component models | Every new physical part has a verified 3D model before E4 |
| Ingress claim | A rating claim needs a test to IEC 60529. A bench check is pre-compliance; otherwise `not_verified` |
| EMC | Enclosure material, seams and apertures are in the market profile's re-test trigger list |

To be written: requirement and task IDs; part-manufacturer profile; material and finish policy; label and marking artwork flow.

### 6.10 Other profiles (outline of required content)

| Profile | Required content when written | Known today |
|---|---|---|
| UKCA | Acts and designated standards; UK-established operator; UK declaration; relation to CE; connected-product security regime `[R]` | Great Britain accepts UKCA or CE for EMC, electrical safety, radio, machinery and RoHS; Northern Ireland requires CE `[P]`. The page gives no end date |
| FCC | Rule part; authorisation route; responsible party in the US; lab recognition rules | Emissions only, no immunity `[R]`. Unintentional radiators by supplier's declaration; most intentional radiators need certification `[S]`. Lab-recognition rules changed in 2025; effective date **not found** |
| Other manufacturers | An instance of the 6.4 schema with sources, conflicts and `unconfirmed` | Differences in input format, capability model, part identity and reports |
| Other build stages | Out of scope. Adding one changes the end point and is an owner decision on this document | — |

## 7. Verification and test on hardware

### 7.1 Bring-up procedure

Steps 2–6, 8, 9 and the issue list follow practitioner sources that agree with each other `[S]`. Steps 1 and 7 are this document's additions. The procedure stops at the first discrepancy. Each step records expected value, measured value and verdict. Steps for a discipline that is not selected are dropped.

| # | Step | Record |
|---|---|---|
| 1 | Identify the unit against the order record: revision marking, variant, populated parts | Unit register entry |
| 2 | Unpowered visual inspection under magnification: polarity, rotation, bridges, missing parts | Photo hashes; findings |
| 3 | Unpowered resistance from each rail to ground and rail to rail | Table |
| 4 | First power from a current-limited bench supply, limit slightly above expected idle, loads disconnected. Stop on current limit | Voltage, current |
| 5 | Rails one at a time where enables allow | Expected / measured |
| 6 | Clocks and reset on a scope | Screenshot hashes |
| 7 | Reset and default states of ICD-EF (outputs safe without firmware) | Test cases bound to `IF-` rows |
| 8 | Debug connection and programming; read back identity | Manifest match |
| 9 | Interfaces one by one with minimal firmware | Per interface |
| 10 | Start the next-revision issue list | Issue list |

The procedure and its expected values are written and approved at PG3, before the order. On earlier projects the test plan existed before ordering with limits explicitly pending, and no limit was invented.

### 7.2 Design verification test plan and record

Convention `[R]`; no standard prescribes these fields.

| Field | Content |
|---|---|
| `id`, `requirements` | Test case ID; the requirement IDs it verifies |
| `method`, `setup`, `conditions` | `I` / `D` / `T`; wiring, fixtures, loads; supply, ambient, mode |
| `steps`, `hazards`, `est_minutes`, `needs_equipment` | Numbered steps, each naming the value to read; safety notes; time; instruments from the inventory |
| `procedure` | `{path, sha256}` |
| `expected` | Value with limits, from the requirement's criterion. Written before the unit exists |
| `measured`, `verdict` | Value from the result sheet; `pass` / `fail` / `not_verified`, computed |
| `unit` | Serial, hardware revision, variant, rework state, mechanical revision |
| `firmware` | Version and binary sha256 as reported by the device, or `not_verified` |
| `equipment`, `uncertainty` | Instrument ID, calibration due date or "uncalibrated"; uncertainty where the margin is small |
| `sample`, `tester`, `date` | n and why; who and when; owner-witnessed or not |
| `raw_data` | Path and sha256. For a manual reading: the filled result sheet or a photo of the instrument |
| `binds` | sha256 of design data and ICDs |

Rules:

- A test case without limits is not executable.
- **Result sheets.** The agent renders each sitting's test cases as one sheet (CSV or printable table) with empty measured cells, sized to the owner's sitting. The owner fills it. The agent transcribes with `transcribed_from`; the tool computes the verdict from the limits. The reviewing agent checks the transcription against the sheet hash.
- A result from uncalibrated equipment is indicative. The row is `not_verified` when the margin is inside the instrument's stated error.
- A failed criterion never means a relaxed criterion.

### 7.3 Bench pre-compliance (supplied by a market profile)

Technique notes are `[R]`. Results are **indicative**. They never set a compliance requirement to `pass`. The profile generates one task per activity whose equipment is in the PG0 inventory. An activity without equipment is a recorded omission; its rows stay `not_verified` or go to XL.

| Bench activity | Requires | What it can show |
|---|---|---|
| Conducted emissions | Line impedance network, spectrum analyser, ground plane | Close to lab results when the setup follows the measurement standard |
| Near-field probing | Probe set, analyser or scope | Locates sources; before/after comparison. No field-strength value |
| Radiated emissions | Antenna or cell, analyser | Relative only. Not a pass decision |
| Electrostatic discharge | Discharge gun, coupling plane | Realistic |
| Burst and surge | Calibrated generators | Realistic if calibrated |
| Safety | Calipers, earth-bond and insulation tester, thermocouples | Clearance and creepage review plus simple tests |
| Substance compliance | — | Supplier declarations per line |

Needs a lab in practice: radiated emissions to limits, radiated immunity, radio spectrum tests, RF exposure.

### 7.4 "Bench-tested and ready": the checkable definition

A statement about identified unit(s): serial, hardware revision, and, where the profile is selected, firmware version and hash and mechanical revision. All must hold:

1. Every requirement in the approved specifications has at least one bound verification entry. Gaps are listed.
2. Every entry has a verdict. No blanks.
3. **Every MUST requirement that has an `I`, `D` or `T` entry has `pass` on the identified unit(s), or an owner ruling by row ID: concession on a `fail`, waiver, or bound to an external step.** Otherwise the owner signs the list of gaps, not the declaration.
4. The declaration states the counts: MUST passed on hardware / MUST by owner ruling / MUST bound to an external step / `not_verified`, each listed by name. `not_verified` is never counted as a pass.
5. Each result is bound to sha256 hashes of the design data, the procedure and the raw data, and of the firmware binary where firmware is selected.
6. Test equipment is identified with its calibration status.
7. First-article and bring-up records are complete for every selected discipline's built items. The acceptance class is stated.
8. Interface tests passed against the baselined ICD hashes.
9. Where firmware is selected: the release record exists and names the compatible hardware revision.
10. The cost record is bound to the final cost drivers and is not stale.
11. Where a market profile is selected: pre-compliance results are attached; the status of each external step is stated (done with report hash, or not done); the obligations register names who holds each continuing duty.
12. The issue list is closed, or each item is accepted by the owner.
13. Each stage was reviewed by a session other than its author. The owner signs.

### 7.5 Explicitly outside

| Outside | Status in the records |
|---|---|
| Accredited or third-party lab tests; notified-body assessment | XL. Rows bound to it are `not_verified` until a report is bound |
| Signing the declaration of conformity; affixing CE; placing on the market; registrations | Owner acts after this process (`POST`). The process delivers drafts and the index |
| **Production conformity** (Module A): every sold unit is built to the tested revision; any difference goes through the re-test assessment | Owner duty after this process. Named in the obligations register |
| Series production: yield, production test, fixtures, process qualification | Not in this process. Recorded as excluded |
| Field feedback, maintenance, vulnerability handling in service | Not in this process. Named in the obligations register |

## 8. Cost

No published standard definition of a cost review gate was found. This section is a proposal.

### 8.1 The workbook as a controlled deliverable

The owner keeps the Excel workbook. It is a deliverable like a schematic: revision, hash, bound inputs, staleness rule. Whether the owner's existing layout is kept, and whether an agent edits the file, are decisions D22 and D23. The content below must be present in whatever layout is used.

| Content | Must contain | Filled by | Source | First at |
|---|---|---|---|---|
| Summary | Unit cost at each owner-set quantity break; currency; low and high; delta to the previous revision with reasons | Agent input, owner | Other sheets | PG2 |
| Bill of materials | Per line: part identity, quantity per unit, price per break, source and date, supplier, minimum order and attrition, quoted or estimate | Agent input | Distributor page with date (estimate) or quote | PG2 key parts; PG3 all |
| Board fabrication, assembly | Price per break; options; setup, stencil, per-joint and per-part fees; hand soldering | Agent input | Manufacturer profile fees until O1, then the captured quote | PG2 |
| Mechanics | Parts, finish, tooling, assembly labour | Owner | Quote or estimate | PG2 |
| Test and programming | Time per unit, rate, fixtures | Owner | Measured at PG5, estimate before | PG3 |
| One-off costs | Tooling, setup, fixtures, lab fees, registrations, standards bought. Listed apart; amortisation shown, never hidden in unit cost | Agent input, owner | Quotes, profile external steps | PG0 |
| Logistics and import | Freight, duty, handling, VAT treatment | Agent input | Manufacturer profile, accountant | PG3 |
| Scrap, margin, price, target | Assumption and basis; the owner's rule | Owner | Owner | PG1 |
| Assumptions | Every assumption with basis and scope. Rows that must not be added to a total are marked | Both | — | PG0 |

A bottom-up estimate independent of any quote and the supplier's quote are separate columns. The gap between them is the review topic `[S]`.

### 8.2 Binding and staleness

A cost record sits beside each workbook revision, because the workbook is a binary file that does not diff. It binds to **cost drivers**, not to design files, so a routing save does not make it stale. The driver record is generated by the agent from the design: board size, layer count, stackup, copper, finish, via options, assembly tier and sides, part count by class, quantity breaks, and the enclosure part list and process where mechanics is selected.

```yaml
cost_record:
  stage: rough | should_cost | design_bound | final      # rough and should_cost may have empty bound_to and are marked estimate
  workbook: {path: "cost/r4.xlsx", sha256: "<hash>"}
  bound_to:                                              # the list is supplied by the selected profiles
    - {artefact: cost_drivers, sha256: "<hash>"}
    - {artefact: bom, sha256: "<hash>"}
    - {artefact: purchase_list, sha256: "<hash>"}
  calculated_at: [{artefact: board, sha256: "<hash>"}]   # informative; does not drive staleness
  manufacturer_profiles: [{id: "", sha256: "<hash>"}]
  quotes: [{id: "Q003", sha256: "<hash>", package_sha256: "<hash>", valid_until: "2027-01-15"}]
  quantities: [1, 10, 50, 200]
  currency: EUR
  fx: [{pair: "USD/EUR", rate: null, date: "", source: ""}]
  price_date: "2026-11-20"
  unit_cost: [{qty: 50, low: null, high: null}]          # re-read from the file when bound
  one_off_total: null
  lines: {quoted: 0, estimated: 0}
  target: {requirement: PS-CST-001, value: null}
approvals:                                               # separate owner records, keyed by workbook sha256
  - {gate: PG2, workbook_sha256: "<hash>", authorized_by: "", date: ""}
```

| The cost record is **stale** when | Detected by |
|---|---|
| The cost-driver, bill-of-materials or purchase-list hash differs from the current one | Hash comparison |
| The quantity breaks differ from the PS constraint | Direct comparison |
| A quote passed its validity date, or the price date is older than the owner-set age. Applies up to ORDER; after ORDER built units are costed by invoice and only the forward quantity breaks age | Dates |
| A manufacturer profile hash changed (fees, customs rules) | Hash comparison |
| The workbook file hash differs from the record | Hash comparison |

Cached formula results go stale silently. The record's totals are re-read from the file when it is bound; on earlier projects formulas in a purchase sheet were rejected for this reason.

### 8.3 What the gate checks

| Check | Result |
|---|---|
| Record present, workbook hash matches | else major process finding (5.2) |
| Not stale | else major process finding: no "go" or "go with liens" from PG2 on, and no ORDER. Not waivable, not deferrable. Closes only by a re-bound, owner-approved record |
| Every line quoted or marked estimate; none blank; one-off costs listed | else finding |
| Delta to the previous approved revision explained | else finding |
| Price and stock recorded as dated observations, not reservations | else finding |
| Target cost | `pass` / `fail` on the constraint row if the owner set a number; otherwise "no target set", shown as an owner decision. It blocks only when the owner set the row to MUST |
| Owner approval | Required at PG2, O2 and PG6 |

Where cost can change, and what happens: PG0 rough range · PG1 target or none · PG2 v1, approval · PG3 bound to the drivers · O2 quote vs record, approval · PG4 invoice vs record · PG5 re-bound if drivers moved · PG6 final, approval. Every change record states its cost effect.

## 9. Project planning

### 9.1 Where tasks come from

The plan on day one is the core list below plus the `tasks`, `external_steps` and `owner_decisions` of every selected profile, filtered by the selection record. The project adds subtasks under them. Change records add or re-open tasks. The breakdown is deliverable-oriented: the lowest level produces a named deliverable `[S]`.

**Core work breakdown.** Links are finish-to-start unless marked. Milestones `M-…` have zero duration. Profile tasks hook in at the phase named in the profile.

| ID | Task | Predecessors | Resource |
|---|---|---|---|
| C-001 | Draft profile selection with consequences | — | agent |
| C-002 | Bench equipment inventory | — | owner |
| C-003 | Generate the plan from core + selection | C-001 | agent |
| C-004 | Date the plan | C-003 | owner |
| C-005 | Read PG0 record → **M-PG0** | C-002, C-004 | owner |
| C-101 | Draft PS (or derive it, 4.6) | M-PG0 | agent |
| C-102 | Mark owner sheets, batch by batch | C-101 (SS) | owner |
| C-103 | Validation plan | C-101 | agent |
| C-104 | Lint and review of PS | C-102, C-103 | reviewer |
| C-105 | Rule on target cost and open items; read PG1 record → **M-PG1** | C-104 | owner |
| C-201 | Allocation table | M-PG1 | agent |
| C-202 | ICD drafts | C-201 | agent |
| C-203 | System test plan | C-202 | agent |
| C-204 | Should-cost v1 | C-201 | agent, owner |
| C-205 | Review of P2 | C-202, C-203, C-204 | reviewer |
| C-206 | Approve cost v1; read PG2 record → **M-PG2** | C-205 | owner |
| C-301 | Test plan with limits; bring-up procedure | M-PG2 | agent |
| C-302 | Cost drivers; cost record bound | discipline design tasks | agent, owner |
| C-303 | Order package; draft option sheet | discipline output tasks | agent |
| C-304 | Independent design review | C-301, C-302, C-303 | reviewer |
| C-305 | Own look at the final data; read PG3 record → **M-PG3** | C-304 | owner |
| C-401 | O1 quote capture | M-PG3 | owner |
| C-402 | O2 option sheet and cost check; approval | C-401 | agent, owner |
| C-403 | O3 place the order → **M-ORDER** | C-402 | owner |
| C-411 | Incoming inspection, unit identification | manufacturer build and shipping | owner |
| C-412 | Bring-up | C-411 | owner |
| C-413 | Test setups; result sheets rendered | C-301; C-411 (SS) | agent |
| C-414 | Invoice vs cost record | C-411 | agent |
| C-415 | Review; read PG4 record → **M-PG4** | C-412, C-413, C-414 | reviewer, owner |
| C-501 | Test sittings | M-PG4 | owner |
| C-502 | Transcribe, compute verdicts, build the matrix | C-501 (SS, lag 1) | agent |
| C-503 | Interface tests against ICD hashes | M-PG4 | owner, agent |
| C-504 | Review of results and transcription | C-502, C-503 | reviewer |
| C-505 | Disposition every `fail`; read PG5 record → **M-PG5** | C-504 | owner |
| C-601 | Run validation scenarios | M-PG5 | owner |
| C-602 | Final cost record | M-PG5 | agent, owner |
| C-603 | Obligations register; final data index | M-PG5 | agent |
| C-604 | Review against 7.4 | C-601, C-602, C-603 | reviewer |
| C-605 | Sign the declaration or the gap list → **M-PG6** | C-604 | owner |
| C-900 | Change record (any time); re-dating after a re-open | trigger | agent, owner |

### 9.2 The task record

| Field | Type | Set by |
|---|---|---|
| `id`, `wbs`, `parent` | Stable ID, never reused; code; parent ID | Process |
| `name`, `source`, `discipline` | String; `core` / `profile:<id>` / `project`; electronics / firmware / mechanics / core | Process, profile |
| `predecessors` | List of {id, type FS / SS / FF / SF, lag in working days} | Process, profile |
| `duration_estimate`, `duration_source`, `duration_status` | Working days; where from; `measured` / `quote` / `published` / `estimate` | Agent proposes |
| `effort_hours` | For owner tasks: hours of the owner's time | Agent proposes, owner confirms |
| `resource` | `owner`, `agent`, `reviewer` or `external:<who>` | Process |
| `proposed_start`, `proposed_finish` | Date. No check treats these as planned | Agent or tool |
| `planned_start`, `planned_finish`, `dated_by`, `transcribed_by`, `date_source_sha256` | Date; who chose it; who typed it; the owner's text or sheet | **Chosen by the owner only** |
| `baseline_start`, `baseline_finish`, `baseline_id` | Date | Owner, on baselining |
| `actual_start`, `actual_finish` | Date | Recorded from evidence |
| `progress` | Derived from deliverable state, never typed | Tool |
| `time_cap` | Optional hours cap; at the cap the agent stops and reports cause, evidence and next action | Owner |
| `milestone`, `gate`, `deliverables` | Bool; gate ID; artefact IDs and hashes | Process |
| `status`, `claimed_by` | planned / active / done / blocked / waiting / reopened / excluded; the session writing its files | Derived, owner |
| float, critical | Computed for display, never stored as truth | Tool |

Plan header: `calendar: {workdays, owner_hours_per_day}` (owner-set, D24), `baseline_id`.

### 9.3 Rules

| Topic | Rule |
|---|---|
| Dates | The owner chooses the planned dates of every task and subtask in the plan. An agent never chooses a date. A tool never recomputes owner dates |
| Entering dates | Until the review page exists, the owner states dates in chat, a marked sheet or the CSV. An agent transcribes them with `dated_by`, `transcribed_by` and the source hash |
| Agent's part | Supplies tasks and links; proposes durations, effort and `proposed_*` dates; reports actuals from evidence; computes checks |
| Checks (findings) | A date violates a link; a task has no owner dates; the owner's effort on a day exceeds `owner_hours_per_day`; a milestone is later than its baseline; a profile task is missing; an external duration is `estimate` (listed, not blocking) |
| Stale plan | The plan hash differs from the one the gate was reviewed at, or a profile or requirement hash moved since the baseline without a change record |
| Milestones | Gates are zero-duration milestones with a decision. Each has a preceding owner task "read gate record" with effort hours. ORDER and external steps are milestones too |
| Baseline | The approved plan at a gate. Variance = actual or forecast minus baseline. Re-baselining is an owner act with a reason |
| Re-planning | A re-opened gate or a changed requirement produces a change record with the tasks re-opened and added. The tool writes a shifted date set for all successors into `proposed_*`. The owner accepts all, edits some, or rejects, in one act. Until then the plan carries one finding, "invalid since CR-n", not one per task. Variance is reported against the baseline before the re-open |
| External lead times | Manufacturer build, shipping and customs, long-lead parts, enclosure parts, lab slots: tasks with an external resource, so they sit on the critical path. Duration from a quote, else from the profile, with its status shown on the Gantt |
| The owner as constrained resource | Every decision, review, approval, order, measurement and query answer is an explicit owner task with effort hours. Plain critical-path calculation ignores resources `[S]`; the capacity check makes the queue visible |
| Measured, not self-reported | Actual durations come from recorded evidence. On earlier projects a self-reported duration was shorter than the measured one |

### 9.4 File format

| Choice | Proposal |
|---|---|
| Source of truth | One git-tracked CSV, one task per row. It opens in Excel and diffs in git |
| View | The review-page Gantt (section 11), derived. Mermaid as a fallback rendering in Markdown |
| Owner editing | Today: the CSV, or dictated and transcribed. Later: on the review page |
| Export | CSV always; image or print of the Gantt; a project-tool exchange format when a tool exists |
| Not chosen | A scheduling tool that computes dates as the source of truth: it conflicts with owner-chosen dates. Usable as an optional checker |

Mermaid limits `[P]`: finish-to-start links only, no lag, no baseline, no resources, no nesting, critical marking is manual. The task file therefore carries more than the fallback view shows.

### 9.5 Example

Shown as YAML for reading; the file is CSV with the same columns. Baseline dates equal planned dates for every row (baseline B1) and are omitted here.

```yaml
plan: {project: example-controller, baseline_id: B1, calendar: {workdays: [mon, tue, wed, thu, fri], owner_hours_per_day: 1}}
tasks:
  - {id: T-P3, wbs: "3", parent: null, name: "Detailed design", source: core, discipline: core,
     planned_start: "2027-01-04", planned_finish: "2027-01-22"}
  - {id: EL-T4, wbs: "3.4", parent: T-P3, name: "Placement and E4", source: "profile:discipline.electronics", discipline: electronics,
     resource: agent, duration_estimate: 5, duration_status: estimate, predecessors: [],
     planned_start: "2027-01-04", planned_finish: "2027-01-08"}
  - {id: EL-T5, wbs: "3.5", parent: T-P3, name: "Layout and E5", source: "profile:discipline.electronics", discipline: electronics,
     resource: agent, duration_estimate: 8, duration_status: estimate, predecessors: [{id: EL-T4, type: FS, lag: 0}],
     planned_start: "2027-01-11", planned_finish: "2027-01-20"}
  - {id: C-302, wbs: "3.8", parent: T-P3, name: "Cost record bound to drivers", source: core, discipline: core,
     resource: agent, duration_estimate: 1, predecessors: [{id: EL-T5, type: FS, lag: 0}],
     planned_start: "2027-01-21", planned_finish: "2027-01-21"}
  - {id: C-305, wbs: "3.9", parent: T-P3, name: "Read PG3 record", source: core, discipline: core,
     resource: owner, effort_hours: 1, predecessors: [{id: C-302, type: FS, lag: 0}],
     planned_start: "2027-01-22", planned_finish: "2027-01-22"}
  - {id: M-PG3, wbs: "3.10", parent: T-P3, name: "PG3 decision", source: core, discipline: core, milestone: true, gate: PG3,
     resource: owner, predecessors: [{id: C-305, type: FS, lag: 0}], planned_start: "2027-01-22", planned_finish: "2027-01-22"}
  - {id: T-P4, wbs: "4", parent: null, name: "Build and bring-up", source: core, discipline: core,
     planned_start: "2027-01-25", planned_finish: "2027-02-15"}
  - {id: C-403, wbs: "4.1", parent: T-P4, name: "Place order", source: core, discipline: core, milestone: true,
     resource: owner, predecessors: [{id: M-PG3, type: FS, lag: 0}], planned_start: "2027-01-25", planned_finish: "2027-01-25"}
  - {id: JLC-T4, wbs: "4.2", parent: T-P4, name: "Fabrication, assembly, shipping", source: "profile:manufacturer.jlcpcb", discipline: electronics,
     resource: "external:manufacturer", duration_estimate: 12, duration_status: estimate, predecessors: [{id: C-403, type: FS, lag: 0}],
     planned_start: "2027-01-26", planned_finish: "2027-02-10"}
  - {id: C-412, wbs: "4.3", parent: T-P4, name: "First article and bring-up", source: core, discipline: core,
     resource: owner, effort_hours: 3, duration_estimate: 3, predecessors: [{id: JLC-T4, type: FS, lag: 0}],
     planned_start: "2027-02-11", planned_finish: "2027-02-15"}
```

The generator writes each bar from the owner's start date and the working-day length between the owner's dates. It uses no `after`, so the view computes nothing. Mermaid's handling of explicit end dates was not verified `[R]`, and this example was not rendered: render it once before the document is issued.

```mermaid
gantt
    title example-controller, baseline B1 (owner-chosen dates)
    dateFormat YYYY-MM-DD
    excludes weekends
    section P3 Detailed design
    Placement and E4                :e4,   2027-01-04, 5d
    Layout and E5                   :e5,   2027-01-11, 8d
    Cost record bound to drivers    :cost, 2027-01-21, 1d
    Read PG3 record (owner)         :read, 2027-01-22, 1d
    PG3 decision                    :milestone, pg3, 2027-01-22, 0d
    section P4 Build and bring-up
    Place order (owner)             :milestone, ord, 2027-01-25, 0d
    Fabrication, assembly, shipping :crit, build, 2027-01-26, 12d
    First article and bring-up      :bring, 2027-02-11, 3d
```

## 10. Traceability, findings and change control

### 10.1 The chain

```
requirement ─► design element ─► check / review item / test case / external report ─► evidence ─► verdict (+ owner mark)
   (PS, ES, FS, MS, ICD, profile)   (board, code unit, part)                           (sha256s)
```

Every link is recorded. A break is reported as a break. Product rows trace down to discipline rows through `parents`; discipline rows trace sideways through the ICD they bind to.

### 10.2 Coverage matrix and reverse check

One row per (requirement, verification entry): requirement ID, fingerprint, priority, source (core or profile), method, gate, design element, binding, evidence path and hashes, verdict, owner mark, residual-risk note.

Trust a row only if its fingerprint and input hashes match the current bytes. Counting covered rows is not evidence; read the bindings.

Reverse check at PG2 and PG3, per selected discipline: list what no requirement or named rule accounts for (connectors, blocks, code modules, rule values, tool exclusions, enclosure features). Each becomes a `requirement_gap` or a recommendation to remove.

### 10.3 Verdicts and "review complete"

| Verdict | Meaning | Set by |
|---|---|---|
| `pass` | The bound check ran on the current bytes and passed; or a named human signed the review item; or the tool's comparison in a test record passed; or the owner recorded a passing external report | Tool, named human, owner |
| `fail` | A non-conformance: an open finding | Tool, reviewing agent or human |
| `not_verified` | Not checked, check missing, input missing, requirement not approved, or the evidence is an estimate or indicative | Tool or reviewer |
| `waived` | A `not_verified` row the owner accepted as unverified, with reason, `authorized_by` and date | Owner |

- Owner marks (deviation, concession, deferral) never change a verdict. A row with an accepted deviation stays `fail`. Marks only decide which gate decisions are permitted (5.2).
- An analysis on a value below `quoted` or `confirmed` (stackup, copper weight, environment) can produce `fail`. It never produces `pass`.
- A gate's summary is `fail` if any row in scope fails, else `not_verified` if any is, else "pass with N waived" if any is waived, else `pass`. These are never collapsed.

**Review complete** is a yes/no decidable from the files of 5.3: every specification, ICD and profile hash in the gate record equals its baseline; the matrix has exactly one row per verification entry with matching fingerprints; every `proposed` row is listed as an open item; every binding resolves; every section and every profile has a state; evidence hashes equal the current inputs; every waived, deferred, deviated or conceded row points at an owner ruling. Complete does not mean passed.

### 10.4 Findings

| Kind | Severity | Definition | Blocks the gate |
|---|---|---|---|
| Non-conformance | Major | Violates a MUST requirement or a mandatory rule: rule-check error, manufacturer capability, datasheet absolute maximum, a legal requirement of a selected market profile, or a process rule of the fixed core (5.2) | Yes |
| Non-conformance | Minor | Violates a NICE requirement or a guideline; function and manufacturability unaffected | No |
| Non-conformance | Clerical | Labels, text, records | No |
| `requirement_gap` | — | A check needed a value no specification states, or a design element has no requirement behind it | Its row is `not_verified` |
| Recommendation | — | Cites no requirement, rule or gate objective | No; not a finding |

A finding records: ID, gate, discipline, hashes, location, basis, requirement ID, description, evidence, kind, severity, originator, recommended resolution.

| Disposition | Who | Applies to | Effect on verdict |
|---|---|---|---|
| Fix | Authoring agent or owner | Any `fail` | None until new bytes are checked |
| Reject as non-issue | Owner; reviewing agent proposes | Reviewer-raised findings only | Finding closed with rationale |
| Waive | Owner | `not_verified` rows | `waived` |
| Accept deviation (before build) | Owner; names the bytes it covers | One located `fail` on design data | None: stays `fail` |
| Accept concession (PG4 onward) | Owner; names the unit(s) | One `fail` on a built unit | None: stays `fail` |
| Defer | Owner; target gate, reason | `fail` or `not_verified` | None |

- A finding raised by a tool check cannot be rejected. It stays in the report until the bytes change.
- A core process finding cannot be waived, deferred, deviated or conceded.
- Every tool exclusion and every rule-severity change must match an accepted deviation.
- A fix closes when the reviewer, not the author, confirms it on the new hash, from a report that states it is complete.

### 10.5 Re-open rules

| Change | Re-opens |
|---|---|
| Requirement fingerprint changed | Its matrix rows, its children in every discipline, and every gate those rows are judged at |
| Requirement added | New rows start `not_verified`; allocation at PG2 re-opens |
| Requirement removed | Design elements traced only to it are listed as orphans |
| ICD changed | Every consumer bound to the old hash; the interface tests |
| Profile added, or profile hash changed | The rows it adds or changes; the gates they are judged at; the plan; the cost record |
| Part, package or population choice | The discipline's review sections from part selection onward; cost drivers; the re-test assessment of each selected market profile |
| Layout, stackup or rule set | Layout review onward. A relaxed rule is a finding on the run where it appears and is not waivable |
| Firmware change after a test | Tests whose bound firmware hash moved; the market profile's re-test assessment where tested behaviour changed |
| Enclosure change | Fit check, thermal, ICD-EM consumers, the market profile's re-test assessment |
| New production bytes | Output review, the order package, the release record |
| Manufacturer substitution or query answer | A change record first; then the checks it touches |
| Tool or check definition changed | Rows whose evidence that tool produced are re-run |

When a gate re-opens, previous decisions and reports are preserved (5.2). Every re-open states its cost and plan effect.

## 11. Review page and tooling requirements

Requirements and goals only. The page needs a new design concept; that design is a follow-on job to be agreed with the owner (D14).

| # | The page MUST show or do | Notes |
|---|---|---|
| R1 | The specification tree with state per section, open TBD/TBR, selected and omitted profiles | Omissions permanently visible |
| R2 | Coverage: per requirement its bindings, evidence and verdict; counts per verdict, never one merged number | `not_verified` visually distinct from `pass` |
| R3 | Gate status PG0–PG6, ORDER and external steps: entry state, deliverables present or missing, permitted decisions, decision, liens, `reopened` | |
| R4 | Findings with basis, severity, disposition, and the hash they were raised on | |
| R5 | The plan as a Gantt: tasks from core and profiles, links, milestones, baseline vs actual, owner load against capacity, external tasks with duration status | |
| R6 | **Editable dates** on the Gantt, by the owner only; every edit written to the git-tracked plan file with the previous value kept; bulk accept of proposed dates after a re-open | |
| R7 | Cost status: bound revision, stale or not and why, unit cost per quantity break, target check, delta, approvals | |
| R8 | Design views per selected discipline: schematic, board (top and bottom), 3D or mechanical view, linked from findings and requirements | |
| R9 | Change records: what changed, what it re-opened, cost and plan effect | |
| R10 | For every shown fact, the hashes it is bound to, and a stale mark when they differ from the current bytes | |
| R11 | Owner acts (approve, waive, defer, deviation, concession, gate decision, confirm a transcription) as explicit, attributable actions written into hash-referenced records. Owner-made and agent-transcribed records are distinguishable | |
| R12 | A date or decision changed outside an owner-attributed act is detected and reported as a finding at the next check | The plan file is plain text that agents can write |
| R13 | Export of the plan (CSV) and the Gantt (image or print) | |
| R14 | The owner queue first: pending acts with options, evidence links and minutes needed | |
| R15 | Per profile: `unconfirmed` and `conflicts` lists, value statuses and ages, transitions with re-check dates | |
| R16 | The obligations register and the status of every external step | |

| # | Behaviour across screen sizes (goals) |
|---|---|
| S1 | Screen classes: laptop, desktop, wide, ultra-wide. The reference screens are the owner's own; widths are set in the follow-on job. Phone and tablet are out of scope unless the owner rules otherwise (D25) |
| S2 | Acceptance per class. Laptop: every panel reachable by stacking or switching, no feature lost. Desktop: two panels side by side. Wide and ultra-wide: three or more panels side by side (for example specification, design view and findings; or Gantt and gate status), no horizontal dead space, no overlong text lines |
| S3 | The Gantt uses the available width for the time axis; task names stay readable while scrolling in time |
| S4 | A design view keeps its viewport when the layout changes |
| S5 | Panel arrangement is remembered per screen class |
| S6 | Readable at a glance for a visual reader: status by position and shape as well as colour |

The panel model and the navigation are not specified here.

## 12. Adoption plan

Steps 1–6 need no code.

| Step | What | Actor | Output | Owner time (estimate) | What it proves |
|---|---|---|---|---|---|
| 1 | Pick the trial project. Answer a one-page sheet: D1 (narrowed: "use this draft for one trial project; nothing is accepted yet"), D2, D4, D8, D12, D13, D19, D20, D21, D24 | Owner | `decisions/D-*.yaml` | 30–45 min | Enough is decided to start |
| 2 | Selection record and PS template for that project, by hand; plan generated from 9.1 and the profile tasks | Agent drafts; owner confirms | Selection record; `plan/tasks.csv` | One sitting | The profile mechanism is understandable; the omissions are honest; a plan exists on day one |
| 3 | Product specification (4.6 and 5.4 if the design exists), first batches baselined | Agent; owner marks | `spec/ps.yaml`, owner sheets | One sitting per batch | The section list fits; rows per sitting; approved vs TBD |
| 4 | The owner downloads the EU acts as files from the official site. The agent reads the local files, records sha256, and re-checks 6.2. Acts not obtained stay at their label | Owner, agent | Applicability record; standards list | 30 min + reading | Whether the CE profile holds against primary texts; which standards to buy |
| 5 | One ICD; owner dates for every task; Gantt rendered. D6 and D7 exercised | Agent; owner dates | ICD file; dated plan | One or two sittings | Interfaces can be written down; the owner can date tasks in a usable way |
| 6 | Cost record bound to the current workbook and drivers; one gate record by hand. D5, D22, D23 exercised. **Owner reviews steps 2–6 and rules on the remaining decisions. Stop before code** | Agent; owner | Cost record; gate record | One sitting + review | The cost gate is checkable; signatures per gate counted; the process is corrected by evidence |
| 7 | Schemas and lint for specification, profile, plan, cost record and gate record; fingerprint and matrix command | Agent | Tools | — | The paper process is repeatable |
| 8 | Manufacturer profile as data with page snapshots; confirm-before-order questions sent | Agent; owner sends | Profile file; answers | Per question | Published vs confirmed values |
| 9 | Review-page design concept (separate job), then queue, plan, cost and specification views | Separate job | Concept | To be agreed | The owner sees one state across disciplines |
| 10 | First pass through ORDER, PG4, PG5, PG6 on hardware | All | Records of 5.3 | Per plan | The loop closes on a measured unit; 7.4 is decidable |

## 13. Decisions for the owner

Each ruling is recorded as `decisions/D-<n>.yaml`.

**Needed in step 1**

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D1 | Use this structure: fixed core plus profiles, gates PG0–PG6, end point at the bench | Use it for one trial project; accept nothing yet | Keep the earlier review-process draft and add profiles to it |
| D2 | **External lab test (open point from the brief).** Module A does not legally require an accredited lab `[P]` | A marked external step, planned and dated in every CE project; without a report the emissions, immunity and radio rows are `not_verified` and the declaration is not drafted as ready | Optional per project by recorded omission; or inside the process as a gate (moves the end point) |
| D4 | **Target cost (open point from the brief)** | Optional `constraint`. Set it to MUST when it should block: a `fail` then blocks ORDER until a deviation is accepted | Shown for information only (NICE), never blocking |
| D8 | How independence is recorded. That the author is not the reviewer is not open | Both session IDs and what the reviewer was given are recorded; the owner or a script starts the reviewer | The owner starts every reviewer session by hand |
| D12 | Is the owner EU-established? Member states and languages? | If yes, the owner is the responsible operator `[R]` | If no, an importer or mandated representative is named before PG1 |
| D13 | Finished product or module, per sold item | Finished product if it is sold openly at all | Module, only with a written restriction of sales to integrators |
| D19 | `pass` on a review item, and its granularity | Only a named human; one item per review section with an evidence table (4.3). The number of signatures per gate is counted in step 6 | Finer items and more signatures. A reviewing agent setting `pass` contradicts the working rules and is not offered |
| D20 | Gate ID prefix | `PG` | Another prefix |
| D21 | Project data layout | The paths of 5.3 | Another layout, same records |
| D24 | Owner capacity in the plan | One hour per working day in the plan calendar | No capacity model; the load check is off and recorded as `not_verified` |

**Decide where first exercised (steps 5–6), with provisional defaults**

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D3 | Bench pre-compliance and its scope | Inside the process at PG5, indicative, never `pass`; scope = what the equipment inventory supports | Leave it out; or buy or rent equipment as a one-off cost line |
| D5 | Cost staleness thresholds | Stale on driver or bill-of-materials hash change; price age 60 days up to ORDER; quote-to-record difference above 10 % re-opens; fee and customs values 30 days | Other numbers; or hash-only |
| D6 | Plan source of truth | Git-tracked CSV; owner-chosen dates; Gantt derived | A project tool file |
| D7 | Which tasks carry owner dates | Every task and subtask in the plan, as the brief states | Rolling wave as a recorded tailoring: all tasks to the next gate, milestones and summary tasks beyond. This narrows the brief |
| D22 | Workbook layout | Keep the owner's existing workbook; map its cells to the cost record | Adopt a template with the 8.1 content |
| D23 | Who edits the workbook | The agent prepares input sheets; the owner pastes and keeps the file | The agent edits the file; the owner approves by hash |

**Decide after step 6, with its evidence**

| # | Decision | Recommendation | Alternative |
|---|---|---|---|
| D9 | Acceptance class and per-order reports as required evidence | Name the class in the ES; ask the manufacturer in writing before the first order; without an answer the rows stay `not_verified` | Choose a manufacturer that publishes class and reports |
| D10 | Confirmation level a manufacturer value needs | `published` suffices for design rules at recommended values, when read from a saved snapshot by a second independent read or by the owner. `quoted` or `confirmed` for anything in `unconfirmed` or `conflicts`, for impedance, stackup and price | `confirmed` for every value |
| D11 | Query answers and their allowance in the plan | The owner answers; the agent drafts; one working day per query | Another allowance |
| D14 | When the review-page design concept is made | A separate job after step 6, starting from section 11 | Start it in parallel with steps 2–6 |
| D15 | Post-process duties: 10-year retention, production conformity, CRA support period and reporting contact, registrations | Obligations register at PG6 naming a person per duty | Out of this document entirely |
| D16 | Which standards to buy before the document cites clause text | VDI/VDE 2206; the current ISO 9001 edition; the EMC and safety standards the first project needs | Stay with secondary sources, marked as such |
| D17 | Import handling for ordered boards | Business import with the owner's VAT number; duty and handling as cost lines; confirmed with the accountant | Delivered duty paid, the manufacturer pre-collecting |
| D18 | Small-project tailoring | Gates may merge (PG1+PG2; PG4+PG5), recorded; no deliverable removed | Always all gates |
| D25 | Smallest supported screen | Laptop; phone and tablet out of scope | Tablet in scope |
| D26 | Prototype quantity rule; who may rework units; may an agent flash hardware | Quantity with a reason per project; rework by the owner; flashing only with permission per task | Standing permission for a dedicated test rig |

## 14. Sources

No paid standard was read in full text. Second-round pages were read on 2026-11-20 through a summarising fetch tool. This document's editor re-read no web source; labels are carried from the research and the review round.

**Legislation — read on a government copy of the EU text (`[P]`, may lack later amendments)**

- EMC 2014/30/EU: Art. 3, Chapter 2, Art. 15, Art. 19, Annex II, Annex IV — https://www.legislation.gov.uk/eudr/2014/30/annex/II (and sibling pages)
- LVD 2014/35/EU Annex III — https://www.legislation.gov.uk/eudr/2014/35/annex/III ; RoHS 2011/65/EU Art. 7 — https://www.legislation.gov.uk/eudr/2011/65/article/7
- RED 2014/53/EU Art. 17, Annex V — https://www.legislation.gov.uk/eudr/2014/53/article/17 ; Commission RED page — https://single-market-economy.ec.europa.eu/sectors/electrical-and-electronic-engineering-industries-eei/radio-equipment-directive-red_en
- Regulation 2019/1020 Art. 4 — https://www.legislation.gov.uk/eur/2019/1020/article/4 ; Regulation 765/2008 Art. 30(2), read in the review round on the same site
- CRA, Commission pages — https://digital-strategy.ec.europa.eu/en/policies/cyber-resilience-act ; https://digital-strategy.ec.europa.eu/en/factpages/cyber-resilience-act-implementation
- UK marking by sector (published 31 Mar 2026) — https://www.gov.uk/government/publications/product-regulations-by-sector-and-current-approaches-to-product-marking-ukca-and-ce-regimes
- NIST AI RMF core — https://airc.nist.gov/airmf-resources/airmf/5-sec-core/

**Read on a mirror or secondary page (`[P2]`):** CRA article text (Art. 3, 13, 32, 69, 71, Annex I) — https://www.european-cyber-resilience-act.com/ ; GPSR 2023/988 via government guidance — https://www.gov.uk/government/publications/general-product-safety-regulations-northern-ireland/eu-regulation-2023988-on-general-product-safety-detailed-guidance ; EU AI Act Art. 14 — https://artificialintelligenceact.eu/article/14/ ; encyclopedia pages on manufacturing readiness levels and critical chain.

**Snippet only (`[S]`), not established:** Machinery Regulation 2023/1230 and its corrigendum; Batteries Regulation 2023/1542; REACH candidate list; RoHS exemption renewals; RED 2022/30 repeal text and placement window; EN 18031 citation; Packaging Regulation 2025/40; omnibus proposal on digital declarations; FCC Part 15 and the 2025 lab rules; EMC status of components; radio module integration guidance; the 2026 editions of ISO 9001 and ISO/IEC/IEEE 12207; IPC-7352. **Not opened:** the Blue Guide, WEEE text, the Official Journal lists of harmonised standards. The official EU law site returned empty pages for every request.

**Manufacturer — one automated read each, no snapshot saved (`published`).** Keys as in 6.4: CAP https://jlcpcb.com/capabilities/pcb-capabilities · PCBA https://jlcpcb.com/capabilities/pcb-assembly-capabilities · PRICE https://jlcpcb.com/help/article/pcb-assembly-price · FAQ https://jlcpcb.com/help/article/pcb-assembly-faqs · FAQ2 https://jlcpcb.com/help/article/pcb-assembly-faqs-part-2 · IMP https://jlcpcb.com/impedance · GERB https://jlcpcb.com/help/article/how-to-generate-gerber-and-drill-files-in-kicad-8 · BOM https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly · CPL https://jlcpcb.com/help/article/pick-place-file-for-pcb-assembly · RAIL https://jlcpcb.com/help/article/how-to-add-edge-rails-fiducials-for-pcb-assembly-order · PRE https://jlcpcb.com/help/article/What-is-JLCPCB-Parts-Pre-order-Service · LEAD https://jlcpcb.com/help/article/smt-service-lead-time-overview · TIME https://jlcpcb.com/help/article/pcb-fabrication-services-and-production-time · ORDER https://jlcpcb.com/help/article/how-do-i-place-an-order · MARK https://jlcpcb.com/help/article/How-to-mark-on-PCB · CERT https://jlcpcb.com/certifications · IPCQ https://jlcpcb.com/help/answers/detail/694-What-is-Your-IPC-Grade-Standard-for-Rigid-Circuit-Boards · EUFAQ https://jlcpcb.com/help/article/eu-customs-reform-faq · VAT https://jlcpcb.com/help/article/32-EU-VAT-E-commerce-Rules-&-Adjustments . Comparison, one page each: https://www.eurocircuits.com/Preferred-data-formats ; https://www.pcbway.com/oem/quality-control.html ; https://community.aisler.net/t/kicad/88 . **Not read:** the quote form; the sample template files; electrical-test terms; other manufacturers' capability tables.

**Lifecycle, test and planning**

- Read (`[P]`): Mermaid Gantt — https://mermaid.js.org/syntax/gantt.html ; PlantUML Gantt — https://plantuml.com/gantt-diagram ; TaskJuggler manual — https://taskjuggler.org/tj3/manual/toc.html ; IDX project page — https://www.prostep.org/en/projects/ecad/mcad-collaboration-implementor-forum ; NASA SWEHB 7.09 — https://swehb.nasa.gov/x/dABiC ; EARS — https://alistairmavin.com/ears/
- Read in the first research round (record in the internal first-round research; not re-read): NASA NPR 7123.1D Appendix G and SE Handbook pages; ECSS-M-ST-10C, -10-01C, E-ST-10-06C — https://ecss.nl/ ; IEC 61160:2005 public preview
- Snippet, table of contents or secondary only: VDI/VDE 2206:2021; ISO/IEC/IEEE 15288:2023; ISO 9001 clause 8.3; ISO/IEC/IEEE 29148:2018; IEC 62304; ISO 21502 and 21511; PMBOK terms; AS9102; the IPC documents; build-phase vendor guides; cost-estimation vendor articles; bring-up notes — https://applied-ee.github.io/ee-notebook/
- Recall only: ISO 9000 terms; ECSS-E-ST-10-02C; ISO/IEC 17025; mechanical drawing and tolerancing standards; IEC 60529 and 62262; ICD content lists; test record fields; bench pre-compliance techniques; the list of changes that re-open a test report; all candidate harmonised standard numbers.

**Internal:** the first-round research and three critiques of the first draft; the first draft of the review process (requirement shape, TBD/TBR, baseline and change, retroactive specification, traceability and findings are reused here, generalised); a survey of the owner's earlier projects covering manufacturer preparation, firmware practice, hardware test, cost model and task ledger; three critiques of this document's draft. Evidence from earlier projects is cited generically. No earlier project recorded a placed order, a compliance file or a dated schedule; those parts rest on external sources only.

## Appendix A: mapping to the current repository

Snapshot 2026-11-20; the tree is being edited. The repository adapts to the process, not the reverse.

| Process element | Exists today | Missing |
|---|---|---|
| Evidence bound to sha256 | Yes: review source contract and evidence module | Binding to specification, ICD, plan, cost and profile hashes; page snapshots |
| Verdict vocabulary; `not_verified` kept apart | Yes: exit codes `0/5/6/2`, fabrication gate clauses | Requirement-level verdicts; mapping of permitted gate decisions to exit codes |
| No rule relaxed; rule-set diff | Yes: fabrication gate | Rule set derived from a manufacturer profile; relaxation list for profile revisions |
| Specifications, ICDs | `docs/product-spec.md` is the specification of the toolchain itself, not of a product built with it. A parts-and-nets synthesis input also carries the name "spec" | All of section 4 for a project |
| First review-process draft | `docs/review-process.md`, electronics-only, repository-fitted | Decide whether it becomes an electronics appendix here or is retired |
| Gates | Release gates G0–G6 in doctrine; review stages in the first draft | A mapping table G↔PG (D20); PG0–PG2 entirely; ORDER, PG4–PG6 as mechanism |
| Electronics review sections | Schematic review command; fresh rule check with zone refill and schematic parity; route-quality filter. Existing practice: a capped rule report is a lower bound, not a count; placement is paired with a scoped routing trial | E1, E3, E4 keep-outs, E6 with declared values; one review record per candidate |
| Fabrication outputs (E7) | Fabrication gate for synthesised boards | Imported boards; manufacturer-format bill of materials and placement export |
| Manufacturer profile | Rule profiles as data. The fiducial rule of 6.4 as a read-only check per board side, with the owner's deviation as a record bound to the board's sha256 (added 2026-11-21); its required values are inputs with their source | 6.4 schema, statuses, snapshots, `unconfirmed` list, order record; the fiducial values as profile data |
| Compliance, firmware, mechanics | Nothing (the repository is a board tool) | Profiles 6.2, 6.8, 6.9; interface checks |
| Findings | Queue with owners, triage and successor transfer. Triage is not a disposition | Basis and requirement fields; the 10.4 dispositions |
| Coverage matrix | Product ledger row format, for the tool's own features | Per-project matrix, kept apart from tool-capability rows |
| Cost | Nothing | Cost drivers, cost record, staleness check |
| Plan and Gantt | An engineering event log with measured durations | Task file, checks, Gantt, owner-date attribution |
| Owner queue | Nothing | 5.3 queue file and its view |
| Review page | Combined schematic and board review, responsive paired layout, viewport memory per sheet. Existing reference-review features are preserved unless the owner agrees a change | R1–R3, R5–R7, R9, R11–R16; the wide-screen design concept |
| Data-only projects | Yes: projects hold data, tools live in the repository | The 5.3 layout in project data |
| Doctrine layer | Skills for board work and release | Nothing here changes it; promotion into doctrine is a separate owner-authorised act |
| Name guard on `docs/` | A test scans `docs/` for project, board and path names | This file is not yet in `docs/`; the guard has not run on it. Run the default suite when it lands |
