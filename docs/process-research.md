# Research behind the process documents

**Status: reference material, gathered 2026-11-20.** It supports `docs/product-development-process.md` and `docs/review-process.md`. It is research, not rules: where it and those documents disagree, the documents are what the owner decides on.

Only the standards, regulation and published-practice research is kept here. Findings about particular earlier projects are not part of this file.

Each finding says how it was verified: `read_primary` (the publisher's page or official text was read), `search_snippet` (a search result or secondary summary only), `recall_unverified` (from memory, not checked). Only `read_primary` should be treated as established. No paid standard was read in full text.

## Formal design-review lifecycles (NASA NPR 7123.1D, ECSS, ISO 9001 8.3, IEC 61160, FDA/ISO 13485 design controls, stage-gate and EVT/DVT/PVT): what each review t

**Access:** Web access worked. Read-only was respected: no file created, edited or deleted; nothing run from sibling checkouts. PDFs that WebFetch could not parse were read by piping the harness-saved copies through pdftotext to stdout.

READ AT PRIMARY SOURCE
- NASA NPR 7123.1D Appendix G and Chapter 5 (nodis3.gsfc.nasa.gov). The fetch tool paraphrased the criteria tables rather than returning them verbatim, so criterion wording is paraphrase and item numbering should be re-checked before quoting.
- NASA SE Handbook sections 3.0, 3.11 and 6.7 (nasa.gov). Table 3.11-1 (project types A-F) and Table 6.7-1 are images and were NOT read.
- ECSS-M-ST-10C (31 July 2008), ECSS-M-ST-10-01C (15 Nov 2008), ECSS-E-ST-10C (6 March 2009), ECSS-E-ST-10-06C (6 March 2009): full text read from ecss.nl / an INAF mirror. Later revisions exist (M-ST-10C Rev.1 2009, E-ST-10C Rev.1 2017) and were NOT read.
- IEC 61160:2005 ed. 2.0: ONLY the free public preview (foreword, introduction, table of contents, clauses 1-3). Clauses 4-6 and Annexes A-F are paywalled; only their titles are verified.
- 21 CFR 820.30 as reproduced by Cornell LII (paraphrased by the fetch tool); FDA's QMSR page.
- FDA Design Control Guidance (1997) via a third-party full-text mirror (innolitics.com). The fda.gov PDF URL returned 404. Only the first 100,000 of 120,042 characters were read.
- stage-gate.com overview; Instrumental and Embedded Artistry pages on EVT/DVT/PVT. These are industry sources; I found no standards body defining EVT/DVT/PVT.

NOT VERIFIED AT PRIMARY SOURCE
- ISO 9001:2015 clause 8.3 and ISO 13485:2016 clause 7.3 are paywalled. ISO 9001 content comes from two consultancy summaries that agree with each other; ISO 13485 content comes from search snippets only.
- eCFR and Federal Register were blocked (redirect to an unblock page), so I could not confirm what the current Part 820 text looks like after the QMSR took effect on 2 Feb 2026. The LII copy of 820.30 showed no supersession banner, which may simply mean it is stale.
- The "requirements baseline vs technical specification" pair named in the task: in ECSS-E-ST-10C I found only clause 5.2.3.9 (list of documents constituting the requirements baseline) and the TS as the customer's design-independent requirements. The RB (customer) / TS (supplier response) pairing appears to belong to ECSS-E-ST-40C (software); a search snippet confirms two-step validation against TS and RB there, but I did not read that standard.
- Not covered: MIL-STD-1521B, IEEE 15288.2, ISO/IEC/IEEE 15288, NPR 7120.5.

Repo: only a light glance (docs/board-review.md, docs/schematic-review.md headings; src/kicad_fusion/fab/gate.py waiver handling) to anchor relevance. Treat as a snapshot.

### NASA: review order, and every review's entrance criteria are stated as requirement/baseline maturity

NPR 7123.1D 5.2.2.2 lists the minimum reviews: MCR, SRR, MDR/SDR, PDR, CDR, SIR, ORR, FRR, DR, DRR (TRR criteria are in Appendix G Table G-10). Reviews are event-based: held when entrance criteria are met, not on a calendar date (5.1.5). Appendix G entrance criteria (paraphrased): MCR - stakeholder expectations, goals/objectives and concept 'ready to be baselined', preliminary V&V approach. SRR - system requirements ready to be baselined, a preliminary V&V method identified for each requirement, interface definitions ready to be baselined, risk and configuration management plans. MDR/SDR - architecture and allocation of requirements to the next level ready to be baselined. PDR - preliminary design shown to meet all technical requirements or has waivers; V&V plan and ICDs baselined. CDR - detailed design shown to meet all technical requirements or has waivers; build-to specifications and acceptance plans ready to be baselined. TRR - test objectives documented, approved test plans/procedures, as-built documentation released and under configuration control, known discrepancies dispositioned.

- Source: https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7123_001D_&page_name=AppendixG ; https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7123_001D_&page_name=Chapter5
- Verified: `read_primary`
- What it means for the process: The requirements review (SRR) comes before any design review, and PDR/CDR cannot be entered without a claim that the design meets every requirement or carries a waiver. kfr's current reviews have no equivalent of MCR/SRR; they start at what NASA would call CDR-level artefacts (the CAD) with no baselined requirement set to judge against.

### NASA: success criteria recur across reviews and are requirement-centred

Recurring success criteria in Appendix G (paraphrased): requirements respond to stakeholder needs and parent requirements (SRR); flow-down complete and traceable (PDR); design expected to meet requirements with adequate margins (PDR, CDR); verification and validation requirements and plans complete (CDR); TBD/TBR items have acceptable disposition plans (every review); risks identified and acceptable (every review); tailoring is appropriate (SRR). G.1.1 says the entrance criteria are not a complete product list; G.1.2 says tailoring and customising are expected, and a decision not to tailor should itself be justified.

- Source: https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7123_001D_&page_name=AppendixG
- Verified: `read_primary`
- What it means for the process: Gives a ready-made, short checklist per gate. The 'every TBD/TBR has a disposition plan' criterion is the formal way to carry open spec items without pretending they are settled - it matches the repo's not_verified / exit 6 discipline.

### NASA: who decides, what record is kept, when a review counts as complete

NPR 7123.1D Chapter 5: the technical team writes the review plan (5.2.1.1); the Decision Authority decides whether the project progresses at each Key Decision Point (5.1.4) and signs a decision memo documenting successful completion (5.2.3.1i). Completion requires a distributed review board report and minutes (5.2.3.1b), agreed dispositions of RIDs/RFAs including with the technical authority (5.2.3.1a,c,d), and closure or a plan for open liens (5.2.3.1e). Work products marked 'baselined' should be at least final drafts going in and are formally baselined after the review (5.2.2.4). SE Handbook 3.0: a project may proceed with liens that must be removed within an agreed period; a failed KDP can be retried or the project terminated.

- Source: https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7123_001D_&page_name=Chapter5 ; https://www.nasa.gov/reference/3-0-nasa-program-project-life-cycle/
- Verified: `read_primary`
- What it means for the process: The review itself is advisory; a named decision authority signs. For kfr the owner is the Decision Authority, the agents are the technical team, and the signed decision memo plus the list of open liens is the minimum record.

### NASA: baselines accumulate by phase

SE Handbook 3.0: Phase A produces an accepted functional baseline; Phase B flows project-level performance requirements down to system and subsystem specifications and places top-level and flowed-down requirements under configuration control; Phase C establishes the complete design (product baseline). Review-to-phase mapping: Pre-A MCR; A SRR and MDR/SDR; B PDR; C CDR, PRR, SIR; D TRR, SAR, ORR, FRR.

- Source: https://www.nasa.gov/reference/3-0-nasa-program-project-life-cycle/
- Verified: `read_primary`
- What it means for the process: Requirements go under configuration control before detailed design starts. In kfr terms: the project specification gets a sha256 and a revision before schematic review, and every later review report names that hash alongside the CAD hashes.

### ECSS-M-ST-10C: phases, reviews and what each review releases

Seven phases 0, A-F (4.4.1); each ends in review(s) whose outcome determines readiness to move on. MDR (end of 0): release the mission statement, assess the preliminary technical specification. PRR (end of A): release the initial technical specification, confirm feasibility, select concept. SRR (during B): release of the final technical specifications, assess preliminary design definition and preliminary verification program. PDR (end of B): verify the preliminary design against project and system requirements; release the verification plan. CDR (end of C): release the final design, confirm external interface compatibility. QR (during D): confirm verification has demonstrated the design, including margins, meets the applicable requirements; verify the verification record is complete; verify acceptability of all waivers and deviations. AR (end of D): verify as-built against as-designed, authorise delivery. Configuration baselines are established at the conclusion of the reviews (4.4.1). PRR to PDR runs top-down, CDR to AR bottom-up (the V model). Additional project-specific reviews may be inserted (4.4.4).

- Source: https://ecss.nl/wp-content/uploads/standards/ecss-m/ECSS-M-ST-10C31July2008.pdf (clauses 4.4.1-4.4.4)
- Verified: `read_primary`
- What it means for the process: Three separate reviews exist only to mature and release the specification before design is judged. The final specification is released at SRR, and PDR/QR are explicitly 'design against requirements'. This is the missing front half of kfr's process.

### ECSS: the technical requirements specification is the reference for qualification and acceptance

ECSS-E-ST-10-06C 4.1: the TS is the document through which a customer expresses needs, environment and constraints as technical requirements; it is not intended to assume or refer to specific solutions; it is 'the technical reference for the qualification of the design and for the acceptance of the end product', and its requirements are subject to an agreed change process. ECSS-M-ST-10C 4.1.10 lists what the project requirements documents comprise: statement of work, technical requirements in a technical specification, management, engineering, product assurance and programmatic requirements, and a document requirements list. ECSS-E-ST-10C 5.2.3: resolve incomplete, ambiguous and contradictory requirements at the beginning of each phase (5.2.3.2); identify a verification method for every requirement and reflect it in a verification matrix (5.2.3.4); validate requirements against expressed needs with the customer in phase 0 (5.2.3.7); implement agreed requirement changes through all specification levels (5.2.3.8); list the documents constituting the requirements baseline (5.2.3.9); keep a requirements traceability matrix and document close-out in a verification control document (5.2.2).

- Source: https://ecss.nl/wp-content/uploads/standards/ecss-e/ECSS-E-ST-10C6March2009.pdf ; https://redmine.oas.inaf.it/attachments/download/420/ECSS-E-ST-10-06C(6March2009).pdf ; https://ecss.nl/wp-content/uploads/standards/ecss-m/ECSS-M-ST-10C31July2008.pdf
- Verified: `read_primary`
- What it means for the process: This is the closest published definition of the 'project specification' the owner says is missing: owner-authored, solution-independent, and the single reference for acceptance. It also supplies the two companion artefacts: a verification matrix (requirement to method) and a close-out record (requirement to evidence).

### ECSS-E-ST-10-06C: quality rules for each requirement

Clause 8.2: each requirement shall be quantifiable (8.2.1); should be justified, with the responsible entity identified (8.2.2); under configuration management, backwards-traceable and forward-traceable (8.2.3); unambiguous (8.2.4); unique (8.2.5); carry a unique identifier (8.2.6); separately stated (8.2.7); self-contained (8.2.8); verifiable using one or more approved methods (8.2.9); have a tolerance specified for each parameter (8.2.10). Clause 6.2 requirement types: functional, mission, interface, environmental, operational, human factor, logistics support, physical, product assurance induced, configuration, design, verification. Clause 7.2: the specification has a responsible entity (7.2.2), is consistent and conflict-free (7.2.3), names revision identifiers of applicable documents (7.2.4) and is under configuration management (7.2.5).

- Source: https://redmine.oas.inaf.it/attachments/download/420/ECSS-E-ST-10-06C(6March2009).pdf (clauses 6.2, 7.2, 8.2)
- Verified: `read_primary`
- What it means for the process: These are machine-checkable. An agent can lint a project specification for IDs, quantities with tolerances, a verification method per requirement and a rationale per requirement before any design review is allowed to start. The type list is a usable section skeleton for a board specification (function, interfaces, environment, physical, design constraints, verification).

### ECSS-M-ST-10-01C: how a review is run and recorded

Bodies (5.2): a review authority chaired by an independent representative; a review team that includes members with no direct involvement in the project; the project teams. The review examines a data package that complies with the list of documents specified for the review and is sufficient to demonstrate the review objectives (5.1). Prerequisites are confirmed before the review starts; if not met, the options are redefine the review, corrective action, or postpone (5.4). Findings are recorded as Review Item Discrepancies, defined as an issue 'not compliant with a requirement, a review objective or a design goal' (3.2.3); each RID carries the issue and the reference of the applicable document violated, a recommendation, major/minor classification, the supplier response, reviewer concurrence, actions and close-out reference (Annex B). Major means it impacts a review objective (5.6b). A RID closes when disposition and actions are agreed by all parties; open RIDs go to the review authority (5.6f,g). The review procedure defines prerequisites, objectives and success criteria and the data package list (Annex A). The authority decides whether objectives were met and issues a report (5.3.1, 5.5.6).

- Source: https://ecss.nl/wp-content/uploads/standards/ecss-m/ECSS-M-ST-10-01C15November2008.pdf
- Verified: `read_primary`
- What it means for the process: A finding is by definition a discrepancy against a named requirement, objective or goal, and must cite the document violated. A kfr review finding that cannot name a spec clause, a rule or a stated review objective is reviewer taste and should be labelled as a recommendation, not a finding.

### IEC 61160:2005: design review verifies against design input and cannot replace a specification

Scope 1.1: recommendations for design review 'as a means of verifying that the design input requirements have been met' and stimulating improvement. Objectives include assessing whether the solution meets the design input requirements, assessing the evidence supporting verification of design performance, and assessing completeness of drawings and specifications. Introduction: a design review is an advisory activity; the design manager keeps responsibility for the design and for the response to actions; design reviews 'cannot replace good product definitions, design specifications, and management of the design and development process'. 1.2: review stages are decided during design planning; drivers are customer and regulatory requirements, size and complexity, intended use and consequences of failure; an organisation may adopt the full programme or tailor a more limited one; small organisations may need outside reviewers. 1.3: a review should be held before order acceptance to establish scope and parameters, before detail design so the team knows all detail requirements, and during detail design to agree test procedures. Process clauses by title only: 6.2 planning, 6.3 personnel, 6.4 preparation of input package, 6.5 notification and agenda, 6.6 conduct, 6.7 minutes, 6.8 actions and recommendations, 6.9 follow-up and completion.

- Source: https://assets.vde-verlag.de/iec-normen/preview-pdf/info_iec61160%7Bed2.0%7Db.pdf (public preview: introduction, clauses 1-3, contents)
- Verified: `read_primary`
- What it means for the process: States the owner's diagnosis in a standard's own words: reviews cannot substitute for a product definition. Also confirms the first review belongs before design starts, to fix scope and parameters. Body clauses 4-6 and Annex A (stage/review table) were not readable and should not be cited for content.

### ISO 9001:2015 clause 8.3: the generic input-control-output-change loop

From two secondary summaries that agree (the standard itself is paywalled and was not read). 8.3.2 planning covers stages, required reviews, verification and validation, responsibilities and authorities. 8.3.3 inputs: functional and performance requirements, information from previous similar designs, statutory and regulatory requirements, standards or codes the organisation committed to, potential consequences of failure; inputs must be adequate, complete and unambiguous, conflicts resolved, and documented. 8.3.4 controls ensure: results to be achieved are defined; reviews evaluate ability to meet requirements; verification confirms outputs meet inputs; validation confirms fitness for intended use; actions are taken on problems; documented information is retained. 8.3.5 outputs meet input requirements and include or reference acceptance criteria. 8.3.6 changes are identified, reviewed and controlled; retain records of the changes, review results, authorisation and actions to prevent adverse impact.

- Source: https://blog.auditortrainingonline.com/blog/understanding-iso-90012015-clause-8.3-design-and-development ; https://urmconsulting.com/blog/iso-9001-2015-clause-8-3-design-and-development
- Verified: `search_snippet`
- What it means for the process: The five input categories are a minimal checklist for what a project specification must contain. 'Previous similar designs' and 'consequences of failure' are the two that hobby-scale specs usually omit. Secondary sources only: verify against the standard before quoting clause wording.

### FDA 21 CFR 820.30: design controls and the independence rule

As reproduced by Cornell LII (paraphrased): (b) plans describe activities and assign responsibility; (c) design input - requirements appropriate to intended use, a mechanism for incomplete, ambiguous or conflicting requirements, documented and approved with date and signature; (d) design output - documented so conformance to input can be evaluated, references acceptance criteria, identifies outputs essential to proper function, approved before release; (e) design review - formal documented reviews at planned stages, participants include the functions concerned and at least one individual without direct responsibility for the stage reviewed, results recorded with design identification, date and reviewers; (f) verification confirms output meets input; (g) validation confirms user needs and intended use on initial production units or equivalents; (i) changes are identified, documented, verified or validated, reviewed and approved before implementation; (j) a design history file contains or references the records showing the design followed the approved plan. Status caveat: FDA's QMSR took effect 2 February 2026 and incorporates ISO 13485:2016 by reference; FDA's page places design and development under 21 CFR 820.10(c) and ISO 13485 clause 7. I could not reach eCFR to confirm the current text of Part 820.

- Source: https://www.law.cornell.edu/cfr/text/21/820.30 ; https://www.fda.gov/medical-devices/postmarket-requirements-devices/quality-management-system-regulation-qmsr
- Verified: `read_primary`
- What it means for the process: Gives the cleanest minimum set of records: approved inputs, approved outputs, dated review results naming the design and the reviewers, verification results, change approvals, all in one file. The independence rule maps directly onto agents: the reviewing agent must not be the authoring agent.

### FDA Design Control Guidance (1997): input is the most important control; scaling for small firms

Read via a third-party mirror of the guidance text. Section C calls design input 'the single most important design control activity'; concept documents such as marketing memos are not design input and must be expanded into engineering-level requirements that are unambiguous, quantified with tolerances, self-consistent and verifiable. The waterfall figure shows review and verification between phases, but 'in practice, feedback paths would be required between each phase' and the model's 'usefulness in practice is limited'. Section E: 'In a small company, complete independence is very difficult to obtain'; a fresh perspective from someone not significantly involved is the fallback; a single design review may suffice for a simple design or minor upgrade. Planning extent 'is dependent on the size of the developing organization'. Section I: a small project needs little beyond documenting the change, verifying or validating it and keeping review records. Verification is against specified requirements; validation is against user needs and intended use.

- Source: https://innolitics.com/articles/fda-guidance-design-control-guidance/ (mirror; fda.gov/media/116573/download returned 404)
- Verified: `read_primary`
- What it means for the process: A regulator explicitly distinguishes a concept memo from a specification and permits one review for a simple design. This supports a small spec plus one or two gated reviews for kfr, while ruling out treating a chat request or a README paragraph as the requirement baseline.

### ISO 13485:2016 clause 7.3 (snippets only)

Search snippets from secondary guides: 7.3.3 inputs shall be able to be verified or validated, and include usability and risk management outputs; 7.3.5 review records identify the design under review, the participants and the date; 7.3.9 change review evaluates the effect on constituent parts and product already delivered, and records of changes, their review and actions are kept; 7.3.10 a design and development file is maintained per device type or family and includes or references the records demonstrating conformity and the records of changes.

- Source: https://www.nqa.com/medialibraries/NQA/NQA-Media-Library/PDFs/NQA-ISO-13485-Gap-Guide.pdf (not opened; search snippet)
- Verified: `search_snippet`
- What it means for the process: Corroborates the 820.30 skeleton and adds one useful rule: a change review must consider what was already built or delivered. For kfr that means boards already fabricated against an earlier specification revision.

### Stage-Gate: a gate is deliverables plus criteria plus a decision

Stages: Discovery, Concept, Build the Business Case, Development, Testing and Validation, Launch, each preceded by a gate. A gate consists of defined deliverables from the previous stage, criteria for readiness and for business value, and an output decision of Go, Kill, Hold or Recycle; a Go also commits resources, timeline, the deliverables for the next gate and its date. Gatekeepers are the people who own the resources. The system is described as right-sized for context and risk; the page does not describe the lite/xpress variants.

- Source: https://www.stage-gate.com/blog/the-stage-gate-model-an-overview/
- Verified: `read_primary`
- What it means for the process: Supplies the decision vocabulary kfr lacks: a review outcome is not only pass/fail but go, hold, recycle (redo the stage) or kill, and a Go names what the next gate will require. The owner is the sole gatekeeper.

### EVT/DVT/PVT: hardware build gates are exits against the product requirements

Industry practice, no standards body found. Instrumental: EVT exit is one production-worthy configuration that 'meets all of the product requirements for functionality, performance and reliability'; DVT exit is high confidence in corrective actions for yield issues using mass-production parts and tools; PVT exit is mass-production yields at mass-production speed on at least one line. If the exit is not met the build is repeated (EVT2, DVT-2). The source gives no formal entry criteria. Embedded Artistry: EVT units are measured against the Product Requirements Specification and should meet it before proceeding to DVT. Quantities differ widely between sources and should not be relied on.

- Source: https://instrumental.com/build-better-handbook/evt-dvt-pvt ; https://embeddedartistry.com/fieldmanual-terms/engineering-validation-and-test/
- Verified: `read_primary`
- What it means for the process: Even the least formal hardware lifecycle names a requirements document as the test reference. For a one-off or small-batch board, only the EVT idea transfers: the first built board is tested against the specification, and a failed exit means another spin, not a relaxed criterion.

### NASA tailoring: what small projects may shrink and what they may not drop

SE Handbook 3.11: tailoring means seeking relief from a requirement and results in a waiver or deviation; customisation means changing how a practice is carried out and needs no waiver but should be documented. Small projects may combine reviews (for example SRR with SDR/MDR) if the intent of both is met, write plans as a few paragraphs inside the project plan, and replace a formal multi-week review with a short tabletop review with a few stakeholders. Dropping a required review entirely needs a waiver. Tailoring results and rationale are recorded in a compliance matrix. Criteria for how far to tailor include acceptable risk, complexity, lifetime and cost. NPR 7123.1D 5.2.2.2 says the same: combined or resequenced reviews are customisation; a review not held needs a waiver or deviation.

- Source: https://www.nasa.gov/seh/3-11_tailoring_and_customization ; https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7123_001D_&page_name=Chapter5
- Verified: `read_primary`
- What it means for the process: The rule for scaling down: reduce formality and merge reviews freely, but record what was merged and why, and treat skipping a review as an owner-signed waiver. kfr already has the waiver shape (reason, authorized_by, date) in its fabrication gate.

### Synthesis (agent inference from the sources above): the common skeleton

Every framework read shares these parts. (1) Order: need/concept review, then requirements review, then preliminary design review, then detailed design review that releases for build, then test readiness, then qualification/verification close-out, then acceptance. NASA: MCR, SRR, MDR/SDR, PDR, CDR, TRR, later readiness reviews. ECSS: MDR, PRR, SRR, PDR, CDR, QR, AR. FDA/ISO: input approval, staged reviews, verification, validation, transfer. Hardware: spec, EVT, DVT, PVT. (2) Entry criteria are a named data package at a stated maturity plus prerequisites confirmed before starting (NASA entrance criteria; ECSS 10-01 5.4; IEC 61160 6.4 input package). (3) Exit criteria are success criteria stated against requirements, with open items carried as liens or actions with owners. (4) Independence: at least one reviewer without direct responsibility (820.30(e); ECSS 10-01 5.2d). (5) The review advises; a named authority decides and signs (NASA decision memo; ECSS review authority; IEC 61160 design manager). (6) Record: identification of the design reviewed, date, participants, findings with dispositions, decision, kept in one file (DHF; ECSS reports; NASA board report). (7) Changes after a baseline are identified, reviewed, verified and authorised before implementation, with impact on already-built items considered (9001 8.3.6; 820.30(i); 13485 7.3.9). (8) The tie to requirements is mechanical: each requirement has an ID and a verification method at the requirements review, the design is claimed compliant or waived at PDR/CDR, and close-out maps each requirement to evidence at QR/AR.

- Source: Synthesis of the NASA, ECSS, IEC, ISO and FDA sources cited in the findings above; the cross-framework alignment is this agent's inference, not a quoted claim
- Verified: `read_primary`
- What it means for the process: This is the paper skeleton the owner asked for. kfr currently implements parts of items 2, 3, 6 and 7 for CAD artefacts (hash-bound inputs, exit codes 5/6, waivers) but has nothing for item 8 because there is no requirement set with IDs to trace to.

**Recommended elements**

- A per-project specification, authored or approved by the owner before any design review, that states needs and constraints without prescribing the solution and is declared the sole reference for acceptance (ECSS-E-ST-10-06C 4.1).
- Organise the specification by requirement type: function, interfaces, environment, physical/mechanical, design constraints, cost, regulatory, and verification (ECSS-E-ST-10-06C 6.2; ISO 9001 8.3.3 adds prior similar designs and consequences of failure).
- Give every requirement a unique ID, a quantified value with tolerance, a rationale, and a named verification method (inspection, analysis, test, or tool check), and lint these mechanically before a review may start (ECSS-E-ST-10-06C 8.2).
- Hold a requirements review first (SRR equivalent) whose only output is the owner-approved, hashed, revisioned specification plus a list of open TBD items each with a disposition plan.
- Bind every later review report to the specification revision hash as well as the CAD hashes, so a review against a superseded specification is detectably stale.
- Define each review by a one-page procedure: prerequisites, the data package list, objectives, success criteria, and the decision options (ECSS-M-ST-10-01C Annex A).
- Check prerequisites before a review starts and, if they fail, record one of three outcomes: redefine the review, corrective action, or postpone (ECSS-M-ST-10-01C 5.4).
- Require every finding to cite the requirement ID, rule, or stated review objective it violates and classify it major or minor; anything that cites none is recorded as a recommendation, not a finding (ECSS-M-ST-10-01C 3.2.3, 5.6, Annex B).
- Keep a compliance matrix that maps each requirement to its verification method, its evidence, and its status (pass, fail, not_verified, waived), and treat an empty evidence cell as exit 6.
- Require the design-review entry claim used by NASA at PDR and CDR: the design is shown to meet all requirements or has waivers.
- Separate the reviewing agent from the authoring agent for each stage, as the minimum form of independence (21 CFR 820.30(e); ECSS-M-ST-10-01C 5.2d).
- Keep the roles distinct: agents review and recommend, the owner alone decides and signs go, hold, recycle or kill, and a go names what the next gate requires.
- Keep one design history file per project that contains or references the specification revisions, review records (design identity, date, reviewers, findings, dispositions, decision), verification evidence, waivers and change records.
- Route any change to an approved specification or a released design through a change record that states what changed, which requirements and earlier reviews it re-opens, the effect on boards already built, and the owner's authorisation.
- Scale down by merging reviews and reducing formality, never by silently skipping one: record merges with a reason, and treat an omitted review as an owner-signed waiver (NASA SE Handbook 3.11).
- For a small board, a workable minimum is four gates: specification review, schematic review against the specification, layout/release review against the specification and fabrication rules, and first-article test against the specification.
- Distinguish verification (design output meets the specification) from validation (the built board does what the owner actually needed) and schedule at least one validation step on real hardware.

**Warnings**

- Reviewing without a requirement baseline: IEC 61160 states that design reviews cannot replace good product definitions and design specifications; without one, findings reduce to tool rules and reviewer preference.
- Treating a concept note, chat request or README paragraph as the specification: FDA guidance says concept documents are not design input until expanded into quantified, verifiable engineering requirements.
- Writing the specification after the design so that it describes what was built; ECSS requires the TS not to assume or refer to specific solutions.
- Satisfying a requirement by editing the requirement during a design review; requirement changes need their own change record and owner authorisation, the same discipline AGENTS.md already applies to rules and waivers.
- Requirements with no verification method or no tolerance: they cannot be closed and silently become pass-by-default.
- Counting passed checks instead of tracing each requirement to evidence; a clean ERC/DRC run verifies tool rules, not the specification.
- Self-review: the same agent authoring and reviewing a stage removes the one independence requirement every framework keeps even for small organisations.
- Importing aerospace ceremony wholesale (review boards, collocation meetings, multi-week RID cycles, programme-level documents); NASA, IEC and FDA all say to tailor to size, risk and complexity.
- Dropping a review and calling it tailoring; NASA distinguishes customising or combining a review (allowed, documented) from not holding it (waiver required).
- Letting a hold or conditional go carry open liens with no owner or due condition; NASA and ECSS both require open items to be tracked to closure or escalated to the deciding authority.
- Reading the waterfall literally: FDA notes feedback paths between phases are required in practice, so the process must define how a later finding re-opens an earlier baseline.
- Quoting the sources beyond what was verified: ISO 9001 and ISO 13485 clause wording here is from secondary summaries, IEC 61160 beyond clause 3 was not read, NASA criteria are paraphrased, and 21 CFR 820.30 was restructured by the QMSR effective 2 February 2026.
- EVT/DVT/PVT definitions and unit counts vary by company and have no standards body behind them; do not cite them as a standard.

## The project specification as the starting point of the review process: how to write, structure, baseline and use a hardware/PCB requirements specification, bind

**Access:** Web access worked (WebSearch + WebFetch). READ AS PRIMARY: alistairmavin.com/ears (EARS author's page); NASA SE Handbook online pages (Appendix C, Appendix D text, 4.2, 5.3, 6.2); ISO/IEC/IEEE 29148:2018 official preview PDF from iteh (table of contents only - extracted with pdftotext to stdout; the normative text of 5.2.5/5.2.6 is NOT in the preview); IPC-2221C official TOC PDF (TOC only); Doorstop docs (item reference, validation); StrictDoc user guide + feature map; sphinx-needs need-directive page; OpenFastTrace docs (writing a specification, broken requirement branches); OMG ReqIF 1.2 about page; GitHub spec-kit spec-template.md and commands/specify.md; SEBoK System Requirements Definition; ECSS-E-ST-10-06C and ECSS-E-ST-10-02C via the third-party rendering ecss-reader.pages.dev (not ecss.nl itself, so clause numbers should be re-checked against the official download; 10-02C 2009 edition is superseded by Rev.1 2018). COULD NOT ACCESS: INCOSE Guide to Writing Requirements summary sheet and draft PDFs (HTTP 403) - INCOSE content comes from a Jama Software summary page (secondary) and is partial (C8, C9, C13, C14 not confirmed there); full ISO 29148 text (paywalled) - characteristic names are recall cross-checked only against secondary sources; MIL-STD-961E PDF (fetch failed) - six-section claim is unverified recall; Kiro docs page (404) - search snippet only; NASA Table D-1 and Table 4.2-2 are images, columns not readable; SysML v2 textual syntax only from search snippets of vendor/tutorial pages. NOT FOUND: any single authoritative standard or template for a PCB-level requirements specification, and any authoritative standard for deriving a hardware spec retroactively - both sections below are synthesis from adjacent sources and are labelled so. NOT DONE: sibling checkouts were not reviewed by this agent (topic was the web research; no sibling tool was run). Repo files were read only as a snapshot: boards/blink.yaml, src/kicad_fusion/fab/gate.py, docs/product-spec.md. No file was created or edited by me; the WebFetch/Bash tools themselves auto-saved two downloaded PDFs and one text dump under the session's tool-results directory in the user profile (outside the repository).

### ISO/IEC/IEEE 29148:2018 gives the document skeleton: StRS (what the owner needs) above SyRS (what the product shall do)

Verified from the official preview TOC: 5.2.4 Requirements construct, 5.2.5 Characteristics of individual requirements, 5.2.6 Characteristics of a set of requirements, 5.2.7 Requirement language criteria, 5.2.8 Requirements attributes, 6.6.2 Change management, 8.3 StRS outline, 8.4 SyRS outline. SyRS content (9.5.x): overview, purpose, scope, system overview, functional requirements, usability, performance, system interface requirements, system operations, modes and states, physical characteristics, environmental conditions, security, information management, policy and regulation, life-cycle sustainment, packaging/handling/shipping, 9.5.18 Verification, 9.5.19 Assumptions and dependencies. StRS content (9.4.x) includes stakeholders, operational constraints, operational modes/states, user requirements, operational concept/scenarios, project constraints. Annex C is normative 'Tailoring policies' and 4.5 allows tailored conformance.

- Source: https://cdn.standards.iteh.ai/samples/72089/62bb2ea1ef8b4f33a80d984f826267c1/ISO-IEC-IEEE-29148-2018.pdf
- Verified: `read_primary`
- What it means for the process: Gives a defensible, tailorable section list for the per-project spec; note that 'Verification' and 'Assumptions and dependencies' are standard sections of the spec itself, not afterthoughts - exactly the two things the current flow lacks.

### 29148 / INCOSE characteristics of a well-formed requirement and of a requirement set

Individual (29148:2018 5.2.5, names from recall; matches INCOSE GtWR v4 C1-C9): necessary, appropriate, unambiguous, complete, singular, feasible, verifiable, correct, conforming. Set (5.2.6, recall): complete, consistent, feasible, comprehensible, able to be validated. Jama's summary of INCOSE GtWR v4 (INCOSE-TP-2010-006-04, June 2023) confirms C1 Necessary, C2 Appropriate (detail matches level of abstraction), C3 Unambiguous, C4 Complete (stands on its own), C5 Singular, C6 Feasible, C7 Verifiable, set-level C10 Complete, C11 Consistent, C12 Feasible, C15 Correct; and rules such as R1 conform to an agreed pattern, R2 active voice, R4 define terms, R7 no vague terms ('sufficient','adequate'), R8 no escape clauses ('where possible'), R18 single sentence, R19 no combinators, R31 no implementation unless rationale, R34 measurable performance. Exact normative wording was not accessible (ISO paywall, INCOSE 403).

- Source: https://www.jamasoftware.com/requirements-management-guide/writing-requirements/incose-requirements-writing-guide/ (secondary, read); ISO 29148:2018 5.2.5/5.2.6 text not accessible
- Verified: `recall_unverified`
- What it means for the process: These nine + five are the lint rules for a spec review step ('is this spec fit to be a baseline?') that should precede any design review; several (singular, verifiable, no vague terms, tolerances present) are mechanically checkable by an agent.

### EARS: five sentence patterns that force a trigger/state/response into every requirement

Generic: 'While <optional pre-condition>, when <optional trigger>, the <system name> shall <system response>' with zero or many preconditions, zero or one trigger, exactly one system name, one or many responses. Patterns: Ubiquitous 'The <system> shall <response>'; State-driven 'While <precondition>, the <system> shall ...'; Event-driven 'When <trigger>, the <system> shall ...'; Optional feature 'Where <feature is included>, the <system> shall ...'; Unwanted behaviour 'If <trigger>, then the <system> shall ...'; Complex = combinations. Origin: Mavin et al., Rolls-Royce, RE'09 (origin from search snippet).

- Source: https://alistairmavin.com/ears/
- Verified: `read_primary`
- What it means for the process: Hardware requirements map cleanly: ubiquitous for envelope/mass/rails, state-driven for operating modes (while on battery...), unwanted-behaviour for fault cases (if input exceeds X V, then...), optional-feature for assembly variants. A constrained pattern is also parseable, which suits agent-operated checks.

### NASA SE Handbook Appendix C: shall/will/should, rationale, TBD vs TBR, banned unverifiable words

'shall' = requirement, 'will' = fact/declaration of purpose, 'should' = goal. Product requirements take the form 'The product shall ...'; performance values include tolerances; state the problem not the implementation. Each requirement is accompanied by a rationale including assumptions; assumptions are confirmed before baselining. Minimise TBDs: 'It is better to use a best estimate for a value and mark it To Be Resolved (TBR) with the rationale' and record what closes it, who owns it and the deadline; keep a list of TBD/TBR. Verifiability check: 'Does a means exist to measure the accomplishment of the requirement and verify compliance?'; avoid 'flexible', 'robust', 'user-friendly', 'adequate', 'etc.', 'and/or'. Each requirement uniquely numbered and bidirectionally traceable. SEBoK adds: TBD = value unknown, TBR = value given but confidence low; 'TBXs can lead to risk if not addressed ... prior to significant work in establishing the design solution'.

- Source: https://www.nasa.gov/reference/appendix-c-how-to-write-a-good-requirement/ ; https://sebokwiki.org/wiki/System_Requirements_Definition
- Verified: `read_primary`
- What it means for the process: TBD/TBR is the honest equivalent of this repo's not_verified at specification time: an open value is recorded with owner and closing condition instead of being silently filled in. A TBR-with-estimate is how an agent may propose a number without it becoming a requirement.

### Verification methods: NASA uses Analysis/Demonstration/Inspection/Test; ECSS uses Test/Analysis/Review-of-design/Inspection

NASA SEH 5.3: Analysis = mathematical modelling/analytical techniques to predict suitability, used when no built product exists; Demonstration = showing use of the end product achieves the requirement without detailed data; Inspection = visual examination of a realized end product; Test = using the end product to obtain detailed data. Verification = 'Was the end product realized right?' (against approved requirements); Validation = 'Was the right end product realized?' (against ConOps). ECSS-E-ST-10-02C 5.2.2: Test, Analysis, Review-of-design (approved records/evidence such as design documents and drawings that unambiguously show the requirement is met), Inspection; listed in order of precedence, and requirements verified only by analysis or review-of-design need a risk assessment. ECSS stages: qualification, acceptance, etc.

- Source: https://www.nasa.gov/reference/5-3-product-verification/ ; https://ecss-reader.pages.dev/docs/standards/engineering/ECSS-E-ST-10-02C (third-party rendering of the ECSS standard)
- Verified: `read_primary`
- What it means for the process: A CAD-stage flow can only close requirements by Analysis and Review-of-design/Inspection of CAD; anything whose method is Test or Demonstration on real hardware must stay not_verified until built. Assigning the method per requirement up front makes that split explicit rather than implied, and the ECSS risk-assessment rule fits the existing estimate-clause/waiver idea.

### The verification matrix (VCRM / VCD) is the object that ties spec to review, and it has a defined minimum row

ECSS VCD (Annex B) per requirement: identifier and text; traceability between requirements; levels and stages; verification method(s); link to verification plan; references to the documents demonstrating compliance; compliance status (yes / no / partial); close-out status (open / closed) with reasons. It is a living document; the first issue needs only the columns up to the plan link, evidence and close-out are filled later. NASA Appendix D: matrix identifies each requirement by unique identifier, is 'definitive as to the source, i.e., document from which the requirement is taken', and 'Only shall requirements should be included' (the exact column list is an image and was not readable). NASA 5.3: 'Verification results should be recorded in a requirements compliance or verification matrix'. SEBoK: define verification success criteria, strategy and method when the requirement is written.

- Source: https://ecss-reader.pages.dev/docs/standards/engineering/ECSS-E-ST-10-02C ; https://www.nasa.gov/reference/appendix-d-requirements-verification-matrix/ ; https://www.nasa.gov/reference/5-3-product-verification/
- Verified: `read_primary`
- What it means for the process: This is the missing backbone: one row per requirement with method, the check or review item that covers it, evidence reference (here: sha256 of inputs + report), compliance yes/no/partial and open/closed. 'Open with no evidence' is exactly not_verified / exit 6.

### A requirement change re-opens verification: stated explicitly in ECSS, implied in NASA

ECSS-E-ST-10-02C 5.4.3: re-verification extent is determined when a failure is repaired, on design changes, and when 'requirements change after initial verification'; 'The Verification Control Document (VCD) shall be updated by the supplier to record as open' the affected requirements, which stay open until re-verified and the customer agrees close-out. NASA 5.3: verification is performed once only 'as long as the design doesn't change'; a product change may mean verification 'may need to be planned and performed again'. NASA 6.2: validated requirements 'are placed under formal configuration control'; changes after baselining 'should be approved by a Configuration Control Board (CCB) or equivalent authority'; 'all changes be thoroughly evaluated to determine the impacts on the cost, schedule, architecture'; 'A single change can have a far-reaching ripple effect'; documentation updates are part of the change package; requirements creep = requirements growing 'imperceptibly'.

- Source: https://ecss-reader.pages.dev/docs/standards/engineering/ECSS-E-ST-10-02C ; https://www.nasa.gov/reference/5-3-product-verification/ ; https://www.nasa.gov/reference/6-2-requirements-management/
- Verified: `read_primary`
- What it means for the process: Defines the rule to write down: both a design change and a requirement change set affected rows back to open; the owner is the 'CCB or equivalent authority'; an agent may propose a change request but not baseline it. In a hash-bound flow the trigger is mechanical: the requirement's content hash or the design input hash moved.

### Two existing tools already implement hash/revision-driven re-opening, and their mechanisms are small enough to copy

Doorstop: one YAML file per item in git; attributes active, derived, normative, level, header, text, ref/references, links, reviewed. 'reviewed' stores the item's fingerprint at last review; each link stores 'the parent item UID and the fingerprint of the parent item'; fingerprint is SHA256 (URL-safe Base64) over UID, text, ref, link UIDs and references (extra attributes can be added via .doorstop.yml 'reviewed' list); 'When the fingerprint of a parent item changes, the link is reported as suspect during validation'; validation also warns 'item has unreviewed changes'. 'derived: true' marks an item that is not expected to have a parent link. OpenFastTrace: item ID is 'type~name~revision' (e.g. req~this-is-the-id~1); 'Needs: dsn, uman' declares which artifact types must cover it; 'Covers:' lists covered IDs; Status draft/proposed/approved/rejected; link states include Outdated (covering item points at an older revision), Orphaned, Unwanted, Duplicate; ''Outdated' coverage typically happens when an existing specification item was updated, but the coverage wasn't' - described as 'one of the most useful safeguards in OFT'.

- Source: https://doorstop.readthedocs.io/en/latest/reference/item.html ; https://doorstop.readthedocs.io/en/latest/cli/validation.html ; https://openfasttrace.itsallcode.org/user_guide/use_cases/writing_a_specification.html ; https://openfasttrace.itsallcode.org/user_guide/use_cases/understanding_and_fixing_broken_requirement_branches.html
- Verified: `read_primary`
- What it means for the process: Doorstop's reviewed-fingerprint + suspect-link is the same idea as this repo's 'compare hashes, never timestamps'; OFT's 'Needs' is the declarative form of 'each requirement must bind to a check, a review item, or explicit not_verified' - an uncovered Needs entry is a finding, not a silent gap.

### Requirements-as-code formats compared for a git-tracked, hash-bound, agent-operated flow

Doorstop (Python): YAML item per file, sha256 review fingerprints, suspect links, 'derived' flag; closest fit in data shape. OpenFastTrace (Java 17+, GPL-3.0): Markdown items with type~name~revision IDs, Needs/Covers, coverage tags in source; strong coverage semantics, but a JVM dependency and manual revision bumps. StrictDoc (Python): one .sdoc file per document, custom [GRAMMAR] with required/typed fields, UID/STATUS/STATEMENT/RATIONALE/COMMENT, Parent/Child/File relations with roles, optional MID, git macros, ReqIF import/export and diff/changelog marked Experimental; richer documents but own DSL and web UI. sphinx-needs: RST directives ('.. req::' with :id:, :status:, :tags:, :links:), needs.json export, link conditions; good if the repo already builds Sphinx docs (this one does not appear to). ReqIF (OMG, v1.2 July 2016): XML for 'exchanging requirements data between organizations' - an interchange format, not an authoring format. SysML v2 textual: 'requirement def <'ID'> Name' with satisfy/verify relations - search snippets from tutorials only, syntax not confirmed against the OMG spec; heavy for a single-owner board project. Plain YAML with an own schema: no dependency, trivially hashable, validated by the repo's own code. Judgement (mine, not from a source): plain YAML in the repo's own schema, borrowing Doorstop's fingerprint/suspect rule and OFT's Needs/Covers and Status vocabulary, with ReqIF/Doorstop export only if exchange is ever needed.

- Source: https://doorstop.readthedocs.io/en/latest/reference/item.html ; https://strictdoc.readthedocs.io/en/stable/stable/docs/strictdoc_01_user_guide.html ; https://sphinx-needs.readthedocs.io/en/latest/directives/need.html ; https://github.com/itsallcode/openfasttrace ; https://www.omg.org/spec/ReqIF/1.2/About-ReqIF
- Verified: `read_primary`
- What it means for the process: The repo already owns a clause/waiver/not_verified engine with exit codes 0/5/6/2 (src/kicad_fusion/fab/gate.py) and a rule that all tooling lives in src/; a native YAML requirement record that the gate consumes fits that better than adopting a second tool with its own status model.

### ECSS-E-ST-10-06C: requirement types and formulation rules for a technical requirements specification

Types (clause 6): functional, mission, interface (physical, thermal, electrical, protocol), environmental, operational, human factor, logistics support, physical (mass/dimension limits with tolerance), product-assurance induced (reliability, availability, maintainability, safety), configuration, design (imposed standards, component selection, margins), verification (imposed methods/facilities). Rules (clause 7/8): an entity is identified as responsible for the specification; requirements grouped by type; referenced documents carry revision identifiers; 'The specification shall be under configuration management'; the TS contains only technical requirements (no cost, quantity, delivery terms); each requirement quantifiable, justified, backwards- and forwards-traceable, unambiguous, unique, with 'A unique identifier', separately stated, self-contained, 'verifiable using one or more approved verification methods', and 'The tolerance shall be specified for each parameter'. shall/should/may/can; avoid 'and/or', 'etc.', 'relevant', 'appropriate', 'sufficient', 'minimize', 'maximize', 'state of the art'.

- Source: https://ecss-reader.pages.dev/docs/standards/engineering/ECSS-E-ST-10-06C (third-party rendering; official: https://ecss.nl/standard/ecss-e-st-10-06c-technical-requirements-specification/)
- Verified: `read_primary`
- What it means for the process: A second independent source for the same rule set as 29148/INCOSE, and its 'only technical requirements' rule suggests keeping cost/volume/schedule targets in a separate 'project constraints' block (29148 StRS 9.4.19) so they are not mistaken for verifiable board requirements.

### Typical contents of a PCB/hardware requirements spec - no single authoritative template found; composed from 29148 SyRS, ECSS types and the IPC-2221C design-input sections

IPC-2221C TOC (official): 1.6 Classification of Products (1.6.1 board type, 1.6.2 Performance Classification, 1.6.3 Producibility Level), 3.1.2 End-Product Performance Requirements, 3.3 Schematic/Logic Diagram, 3.5 Parts List, 3.6 Test Requirement Considerations (bare-board test, HiPot, impedance, assembly testability, boundary scan, functional test, ICT), 4 Materials, 5 Mechanical/Physical (board size/shape, bow and twist, vibration, datum features, thickness tolerance, panelization), 6 Electrical (power distribution, clearance, creepage, impedance controls), 7 Thermal management, 8 Component and assembly issues. IPC performance classes 1/2/3 and producibility levels A/B/C; 'The user is responsible for specifying the performance class' (search snippet). Composed section list for a board spec: purpose/scope/context; functions and operating modes; external interfaces with ICD and connector pinouts; power input range, rails, budget and sequencing; performance; environment (temperature, humidity, vibration, altitude); mechanical envelope, mounting, keep-outs, height limits; regulatory/EMC/safety (creepage/clearance class); reliability/lifetime/derating policy; manufacturing (IPC class, fab capability, layer count/stackup, finish, assembly process); testability (test points, programming/debug access, ICT/functional test); design constraints (preferred parts, second source, lifecycle); project constraints (cost, volume, schedule); assumptions; open issues TBD/TBR.

- Source: https://www.electronics.org/TOC/IPC-2221C-TOC.pdf (TOC read); section list is synthesis from 29148 9.5, ECSS-E-ST-10-06C clause 6 and this TOC
- Verified: `read_primary`
- What it means for the process: Use as the category checklist for spec completeness (SEBoK: 'for the set of requirements to be complete each category topic ... must be addressed'); a category that does not apply is recorded as 'not applicable, decided by <owner>, <date>', not left blank.

### A widely circulated hardware design-review checklist has no item that checks the design against a specification

The AllSpice design review checklist template has sections Schematic review, Power and decoupling, Component selection and derating, PCB layout review, BOM and lifecycle, Release and documentation ('The review is tied to the exact design version being released', 'Every section is signed off by its owner'). Items are all datasheet/rule conformance (pull-ups in range, decoupling per datasheet, trace width for current, clearances for voltage, DFM rules). There is no item for requirements conformance, system power budget, EMC, mechanical fit or DFT.

- Source: https://www.allspice.io/post/design-review-checklist-template
- Verified: `read_primary`
- What it means for the process: Independent confirmation of the owner's diagnosis: checklist-style reviews verify the design against tool rules and component datasheets, not against a requirement baseline. The spec-conformance step has to be added deliberately; it does not come with common checklists.

### Spec-driven AI tooling shows both the useful mechanism and the anti-pattern for agent-written specs

GitHub spec-kit spec template: mandatory sections User Scenarios, Requirements (IDs FR-001...), Success Criteria (SC-001..., measurable, technology-agnostic), Assumptions; unclear items are marked '[NEEDS CLARIFICATION: retention period not specified]'. But the specify command instructs the agent to 'Make informed guesses based on context and industry standards', 'Use reasonable defaults for unspecified details (document assumptions in Assumptions section)' and 'LIMIT: Maximum 3 [NEEDS CLARIFICATION] markers total'. Kiro (search snippet only): requirements.md with EARS acceptance criteria ('WHEN ... THE SYSTEM SHALL ...'), then design.md, then tasks.md, with user approval of each document before the next phase. Research (search snippets): the RECOVER study restricted an LLM to explicitly stated requirements because it 'often fabricated details', at the cost of missing implicit requirements, and has no traceability back to the source conversation; arXiv 2307.07381 names extrinsic hallucination (claims that cannot be checked against the source) as a major obstacle and warns against using generated requirements unchecked.

- Source: https://raw.githubusercontent.com/github/spec-kit/main/templates/spec-template.md ; https://raw.githubusercontent.com/github/spec-kit/main/templates/commands/specify.md ; https://arxiv.org/abs/2411.19552 ; https://arxiv.org/pdf/2307.07381 ; https://kiro.dev/docs/specs/concepts (404 on fetch)
- Verified: `read_primary`
- What it means for the process: The clarification marker and the per-phase human approval are worth adopting; the 'informed guess, max 3 questions' default is the opposite of this repo's doctrine and must be inverted: an agent's guess is a proposal with origin=agent and status=proposed, never a requirement, and the number of open questions is not capped.

### Deriving a spec retroactively for an existing design: only analogies found, no hardware standard

IEC 62304 clause 4.4 (legacy software, search snippets of consultancy pages, not the standard text): risk assessment, gap analysis of existing documentation against the required deliverables, gap closure plan, and a documented rationale for continued use. Academic requirements-recovery work (search snippets): the as-built system contains undocumented behaviour from fixes and misunderstandings, so recovered requirements describe what it does, not what was intended; recovered use cases 'are never complete and accurate'. Doorstop's 'derived' attribute marks items with no stakeholder parent. NASA Appendix C: assumptions are stated explicitly with the rationale and confirmed before baselining.

- Source: https://spyro-soft.com/blog/how-to-implement-a-legacy-software-gap-analysis-as-required-by-iec-62304-2015 (snippet) ; https://doorstop.readthedocs.io/en/latest/reference/item.html ; https://www.nasa.gov/reference/appendix-c-how-to-write-a-good-requirement/
- Verified: `search_snippet`
- What it means for the process: For boards that already exist: write down what the design demonstrably does as 'as-built observations' with evidence, propose candidate requirements from them marked origin=recovered/status=proposed, and let the owner confirm, correct or reject each. A requirement reverse-engineered from the design and then verified against the same design is circular and proves nothing - the 'a number that good is a bug' habit applies.

### MIL-STD-961 six-section specification format pairs Section 3 Requirements with Section 4 Verification

From recall: a defense specification has 1 Scope, 2 Applicable documents, 3 Requirements, 4 Verification, 5 Packaging, 6 Notes, and each Section 3 requirement has a corresponding Section 4 verification provision. The search did not confirm this (results confused it with the standard's own clause numbering) and the PDF fetch failed.

- Source: https://everyspec.com/MIL-STD/MIL-STD-0900-1099/MIL-STD-961E_11343/ (only the scope sentence was readable)
- Verified: `recall_unverified`
- What it means for the process: If confirmed, it is a third precedent for 'no requirement without its verification entry'; do not cite it in the process document until someone reads the standard.

**Recommended elements**

- Make a per-project requirements specification the first gated artefact of the process: a review may not start (tooling exit 2 or an explicit 'no baseline' state) until a spec with an owner-approved baseline hash exists for that project.
- Structure the spec with a tailored 29148 SyRS outline: purpose/scope/context, functions and modes, interfaces (ICD, connector pinouts), power (input, rails, budget, sequencing), performance, environment, mechanical envelope and mounting, regulatory/EMC/safety, reliability/lifetime, manufacturing (IPC class, fab capability, stackup), testability, design constraints, project constraints (cost, volume, schedule - kept separate from verifiable technical requirements), verification, assumptions and dependencies, open issues.
- Give every requirement a stable unique ID that is never reused, one 'shall' statement in an EARS pattern, a numeric value with unit and tolerance where applicable, a rationale, a source (who stated it, where, when), a verification method, and a status.
- Record the origin of every requirement as one of stated-by-owner, derived (with parent ID), recovered-from-existing-design, or proposed-by-agent, and allow only the owner to move a requirement to approved, with authorized_by and date as already required for waivers.
- Assign each requirement a verification method from a fixed set (Analysis, Inspection/Review-of-design, Demonstration, Test) at writing time, and state which of those can be closed at CAD stage and which can only be closed on built hardware.
- Maintain a verification cross-reference matrix with one row per requirement: ID, method, the bound check ID or review item ID, evidence reference with sha256 of the inputs, compliance (yes / no / partial), and close-out state (open / closed with reason).
- Require every requirement to bind to at least one automated check, one named human review item, or an explicit not_verified entry, and treat a requirement with no binding as a finding rather than as silently out of scope.
- Baseline the spec by content hash, store a per-requirement fingerprint over the normative fields (ID, statement, value, tolerance, method, parents), and record in each verification row the requirement fingerprint and design-input hashes it was closed against.
- Re-open a verification row automatically when either the requirement fingerprint or the design input hash it was closed against has changed, and re-open child requirements when a parent's fingerprint changes.
- Route every post-baseline change through a change request that names the requirement IDs touched, the reason, the impact (which rows re-open), and the owner's decision; an agent may draft the request but not apply it.
- Use TBD (value unknown) and TBR (estimate given, confidence low) as first-class states with an owner, a closing condition and a date, list them in one open-issues table, and report any requirement still TBD/TBR as not_verified at the gate.
- Review the spec itself before reviewing the design: lint each requirement against the 29148/INCOSE characteristics (singular, unambiguous, verifiable, feasible, no vague or escape terms, tolerances present) and check the set for completeness per category, consistency and duplicates.
- For an existing design, produce a retroactive spec in two separated layers - as-built observations with evidence, and candidate requirements marked recovered/proposed - and have the owner confirm, correct or reject each candidate before it enters the baseline.
- Mark a category that does not apply to a project as 'not applicable' with the owner's name and date, so that an empty section is distinguishable from an unconsidered one.
- Keep the spec as plain version-controlled YAML in the repository's own schema, validated by code in src/, borrowing Doorstop's reviewed-fingerprint/suspect-link rule and OpenFastTrace's Needs/Covers and draft/proposed/approved/rejected vocabulary instead of adding an external requirements tool.
- Distinguish verification (design meets the written requirements) from validation (the written requirements are what the owner actually needs) and give the owner an explicit validation sign-off on the baseline.

**Warnings**

- Agent-invented requirements: popular spec-driven templates tell the agent to 'make informed guesses' and cap clarification questions at three; in an owner-decides flow that silently converts guesses into the baseline - a guess must stay a proposal until the owner approves it.
- Circular retro-specs: deriving requirements from an existing design and then verifying that design against them always passes and establishes nothing; recovered requirements need independent confirmation from the owner or an external source (datasheet, ICD, standard, enclosure drawing).
- Satisfying a requirement by editing the requirement: changing a value, tolerance, verification method or status to obtain a pass is the same failure the repo already forbids for rules and waivers, and needs the same fingerprint diff against the previous baseline to catch it.
- Unverifiable wording ('robust', 'adequate', 'sufficient', 'user-friendly', 'where possible', 'etc.', 'and/or', 'minimize') and values without tolerances produce requirements no check can close.
- Compound requirements (several 'shall's or 'and' joining two obligations) hide partial compliance behind a single pass/fail row.
- Implementation written as requirement ('shall use part X') freezes design choices without rationale; allow it only as an explicit design constraint with a stated reason.
- TBDs left without owner, closing condition and date become permanent, and design work proceeding on them is unrecorded risk.
- Counting covered requirements as evidence of conformance: a row whose bound check does not actually exercise the requirement is false coverage - the binding itself needs review, and totals are not proof.
- Verification closed against an earlier design or requirement revision is stale; trust only rows whose recorded hashes match the current bytes, never timestamps.
- Checklist-only reviews (tool rules, datasheet conformance) can pass a board that does not do what the owner needs; common published checklists contain no requirements-conformance item at all.
- Mixing cost, quantity and schedule targets into the technical requirements makes them look verifiable by design checks when they are project constraints decided elsewhere.
- Requirements creep: additions made during review without a change request grow the baseline imperceptibly and invalidate earlier close-outs.
- Over-engineering: applying all INCOSE rules and a heavyweight tool to a small board can cost more than it returns; tailor the rule set deliberately and record the tailoring.
- Sources not fully verified in this research: exact ISO 29148 5.2.5/5.2.6 wording, INCOSE C8/C9/C13/C14, the MIL-STD-961 section structure, SysML v2 textual syntax and Kiro's workflow are recall or snippet level and should not be quoted in the process document without a primary read; ECSS text was read through a third-party rendering.

## Electronics/PCB-specific design review practice: review sequence, checklists, IPC standards, diff-based review tooling, roles, finding classification/dispositio

**Access:** Web access worked (WebSearch + WebFetch). READ AS PRIMARY: NASA NPR 7123.1D Appendix G (nodis3.gsfc.nasa.gov), NASA SE Handbook Appendix C and D (nasa.gov), NASA SWEHB 7.10, NASA/JPL ASIC Guide Sect. 1.5, NASA klabs design-review note, 21 CFR 820.30 (law.cornell.edu), IPC-2221B / IPC-2152 / IPC-7351B table-of-contents + scope pages (official electronics.org TOC PDFs, read page by page), electronics.org design-standards list (titles only), azonenberg schematic and layout checklists (raw GitHub), AllSpice design-review docs and checklist article, CADLAB.io, KiCanvas README, InteractiveHtmlBom README, KiBot docs (index, preflight list, diff output) and README, kicad-cli 9.0 docs, KiCad 9.0 PCB editor DRC section, Espressif ESP32-S3 schematic checklist, applied-ee notebook (early design reviews, bring-up checklists), Eurocircuits input-data requirements, Ucamco Gerber page, Altium requirements article, Wikipedia Fagan inspection and IEEE 1028. Note: WebFetch returns a small-model summary with short quotes, so quoted strings are fragments, not full clauses.

COULD NOT ACCESS (stated plainly): IPC-6012, IPC-A-600 and IPC-2581 TOC PDFs (HTTP 500) - their scope text and the Class 1/2/3 definitions are therefore only search-snippet/vendor-blog level; IPC-D-356 and IPC-2231 only by title/snippet; the full paid text of every IPC standard (only TOC + first scope page are public); ECSS-M-ST-10-01C PDF downloaded but text not extractable here (no PDF text tool) - RID content is search-snippet only; pcbchecklist.com (domain expired, redirects); OHWR layout-review record (404); AllSpice PR template page (empty); KiBot per-preflight description pages (404); NASA Appendix D matrix columns (table is an image) - columns given are recall; IEEE 1028 standard text itself (only a generic Wikipedia summary); AS9102 FAI only via search snippets; SmartBear/Cisco study only via search snippets. No hardware-specific (PCB) peer-review effectiveness dataset was found - the numbers available are software-inspection data.

NOT DONE: sibling-project review was not part of this agent's topic and no sibling checkout was opened or run. Local reading was limited to two kfr files (src/kicad_fusion/ir/spec.py, docs/board-review.md) plus AGENTS.md from context, to anchor relevance; the repo is being live-edited so treat those as a snapshot. Nothing was created, edited or committed (two WebFetch PDF downloads were saved automatically by the harness into the session tool-results folder, outside the repo).

### Formal lifecycle practice baselines requirements BEFORE any design review (NASA NPR 7123.1D App. G)

Sequence MCR -> SRR -> MDR/SDR -> PDR -> CDR. SRR entrance: requirements "ready to be baselined" and "Preliminary verification and validation method identified for each requirement." PDR entrance: "A preliminary design that can be shown to meet all technical requirements and performance measures or has waivers." CDR entrance: "A baselined detailed design that can be shown to meet all technical requirements and performance measures or has waivers." CDR success: "The detailed design is expected to meet the requirements with adequate margins." Every review's entrance repeats: prior RFAs/RIDs "addressed and resolved, or a timely closure plan exists for those remaining open"; every success list repeats: "TBD and TBR items are clearly identified with acceptable plans and schedule for their disposition." PDR success: "Requirements are traceable to parent technical requirements."

- Source: https://nodis3.gsfc.nasa.gov/displayDir.cfm?Internal_ID=N_PR_7123_001D_&page_name=AppendixG
- Verified: `read_primary`
- What it means for the process: Direct support for the owner's diagnosis: a design review is defined as 'show the design meets the baselined requirements or has waivers'. kfr needs a gate 0 (spec review/baseline) and each later gate needs entrance criteria (previous gate's findings closed or with closure plan, TBD/TBR list explicit).

### Hardware-specific review sequence with a specifications review first (NASA/JPL ASIC Guide Sect. 1.5)

Sequence: specifications/requirements review -> implementation (schematic) review -> PDR (before physical design) -> chip sign-off -> CDR (after physical design, 'go-ahead for production') -> build-readiness review. Spec review goal: "well-defined, implementable, and verifiable specifications." Implementation review checks that all original specifications are implemented. Action-item record fields: review title, review date, item number, originator + organization, topic, description, recommended resolution, disposition status ("accepted/rejected/taken under advisement"), disposition rationale, responsible individual/manager/organization. "Typically, the review is not considered closed until all the action items are satisfactorily resolved." Remaining violations at PDR/CDR must be waived jointly by customer and vendor. Review material is sent to board members ahead of the review.

- Source: https://parts.jpl.nasa.gov/asic/Sect.1.5.html
- Verified: `read_primary`
- What it means for the process: Closest primary-source analogue to a board flow: spec review, pre-layout review (schematic/PDR), post-layout review (CDR), build review. Gives a ready field list for a kfr finding/action record and the rule that a waiver is a two-party (authority) decision, matching AGENTS.md 'waivers are a human decision'.

### Design controls: input approved, output judged against input, independent reviewer, record (21 CFR 820.30)

(c) Design input: "The procedures shall include a mechanism for addressing incomplete, ambiguous, or conflicting requirements"; approval "including the date and signature of the individual(s) approving the requirements, shall be documented." (d) Design output: "shall contain or make reference to acceptance criteria" and be documented so conformance to input can be evaluated. (e) Design review: "formal documented reviews of the design results are planned and conducted at appropriate stages" including "an individual(s) who does not have direct responsibility for the design stage being reviewed"; review record holds identification of the design, date and reviewers. (f) "Design verification shall confirm that the design output meets the design input requirements." (i) changes approved before implementation. (j) Design History File holds the records.

- Source: https://www.law.cornell.edu/cfr/text/21/820.30
- Verified: `read_primary`
- What it means for the process: Compact regulatory statement of the whole loop kfr lacks: approved spec (dated, signed by owner) -> outputs with acceptance criteria -> independent review -> verification against the spec -> change control -> record. 'Independent' maps to: the reviewing agent must not be the agent that generated that stage.

### How a requirement must be written to be reviewable (NASA SE Handbook Appendix C)

Rules: "Shall = requirement" (will = fact, should = goal); one thought per requirement; state what, not how; unique number per requirement; rationale per requirement; verifiable by test, demonstration, inspection or analysis with measurable success criteria; avoid unverifiable words (flexible, robust, user-friendly); minimise TBDs - use a best estimate marked TBR with rationale, closing action, responsible party and due date. Validation checklist categories: clarity, completeness, compliance, consistency, traceability, correctness, functionality, performance (margins/tolerances), interfaces, maintainability, reliability, verifiability.

- Source: https://www.nasa.gov/reference/appendix-c-how-to-write-a-good-requirement/
- Verified: `read_primary`
- What it means for the process: This is the acceptance test for the project specification itself (the gate-0 checklist). An unverifiable requirement cannot produce pass/fail, so it would surface in kfr as exit 6 forever.

### Requirements verification matrix as the bridge from spec to review evidence (NASA SE Handbook Appendix D)

Page states the matrix "defines how all the requirements are verified" and "Only 'shall' requirements should be included in these matrices." The column list could not be read (table is an image); from recall the columns are: requirement no., source document/paragraph, shall statement, verification success criteria, verification method (test / analysis / inspection / demonstration), facility, phase, performing organization, results/evidence reference.

- Source: https://www.nasa.gov/reference/appendix-d-requirements-verification-matrix/
- Verified: `read_primary`
- What it means for the process: Purpose statement is read; column list is UNVERIFIED RECALL. A per-project compliance matrix (requirement ID -> method -> evidence artifact hash -> status) is the mechanism that lets a review report 'checked against spec' separately from 'checked against generic rules'.

### IPC-2221B: generic design standard; what it is and is NOT

Scope: "establishes the generic requirements for the design of organic printed boards and other forms of component mounting or interconnecting structures." Purpose: to be used with a sectional standard; "This standard is not intended for use as a performance specification for finished printed boards nor as an acceptance document for electronic assemblies." Hierarchy (IPC-2220 family): IPC-2222 rigid, IPC-2223 flex, IPC-2225 MCM-L, IPC-2226 HDI. TOC shows 1.6.2 Performance Classification, 1.6.3 Producibility Level, 3.1.2 End-Product Performance Requirements, Table 3-1 'PCB Design/Performance Tradeoff Checklist', 3.6 Test Requirement Considerations (testability, boundary scan, ICT), 6.3 Electrical Clearance with seven categories B1-A7 distinguished by internal/external, coated/uncoated and altitude (sea level to 3050 m vs above), Table 6-1 Electrical Conductor Spacing, 6.4 Impedance Controls, 7 Thermal, 8 Component and Assembly, 9 Holes (annular ring, aspect ratio), 11.3 Deviation Requirements, Figure 11-1 design/fabrication sequence flow chart. Interpretation: "Deviation from a 'shall' requirement may be considered if sufficient data is supplied to justify the exception."

- Source: https://www.electronics.org/TOC/IPC-2221B.pdf
- Verified: `read_primary`
- What it means for the process: IPC-2221 rules are generic, but they are parameterised by project facts only a specification can supply: performance class, producibility level, working voltage per net pair, coating, operating altitude, end-product performance requirements. Without a spec, a 'clearance check' has no defensible input. Class 1/2/3 and producibility A/B/C definitions themselves were not readable (TOC only).

### IPC-2152: conductor sizing from required current and allowed temperature rise

Scope: "a general guide to understanding the relationship between current, conductor size, and temperature." Purpose: "guidance on determining the appropriate conductor sizes on the finished PB as a function of the current carrying capacity required and the acceptable conductor temperature rise." Charts for still-air and vacuum/space environments; appendix covers derating, parallel conductors, vias, board thickness, copper weight, planes, voltage-drop analysis. A trade article (snippet only) says it replaces the conductor-sizing charts of IPC-2221.

- Source: https://www.electronics.org/TOC/IPC-2152.pdf ; https://pcdandf.com/pcdesign/index.php/2009-archive-articles/5305-the-new-ipc-2152 (snippet)
- Verified: `read_primary`
- What it means for the process: Trace-width review needs two spec values per power net: maximum continuous current and acceptable temperature rise (plus ambient/environment). These belong in the project specification's power section; the check itself is generic.

### IPC-7351B: land patterns; has its own classification, environment and testability sections

Scope: "generic requirements on land pattern geometries used for the surface attachment of electronic components." Purpose: land size/shape/tolerance to get a solder fillet meeting IPC J-STD-001 and "to allow for inspection, testing, and rework." Caution: "individual component data sheets may not meet standardized component outlines"; courtyard values relate to reflow; heat dissipation not considered. TOC: 1.3 Performance Classification, 1.3.1 Producibility Levels, 3.3.2 End-Use Environment Considerations, Table 3-24 product categories and worst-case use environments, 3.4.4 Fiducial Marks, 5 Testability (nodal access, test land size/spacing), 16 Zero Component Orientations. Successor guideline listed by IPC: IPC-7352. Density levels A/B/C (most/nominal/least land protrusion) are from recall, not read.

- Source: https://www.electronics.org/TOC/IPC-7351B.pdf
- Verified: `read_primary`
- What it means for the process: Footprint review is generic (footprint vs datasheet vs IPC-7351) but the density level and assembly process (reflow/wave, hand rework) are project choices that the spec's manufacturing section must state.

### IPC standards map (titles) and what could only be confirmed second-hand

Official titles read from IPC's list: IPC-2221 Generic Standard on Printed Board Design; IPC-2222 Sectional Design Standard for Rigid Organic Printed Boards; IPC-2223 flex; IPC-2226 HDI; IPC-2141 Controlled Impedance Circuit Boards and High Speed Logic Design; IPC-2251 Design Guide for the Packaging of High Speed Electronic Circuits; IPC-2231 DFX Guidelines; IPC-2152 current carrying capacity; IPC-7351 land patterns (+ IPC-7352 guideline); IPC-7093 BTC, IPC-7095 BGA design/assembly; IPC-2581 Generic Requirements for Printed Board Assembly Products Manufacturing Description Data and Transfer Methodology; IPC-D-356 Bare Board Electrical Test Information in Digital Form. SNIPPET-ONLY (vendor blogs, standards not read): IPC-6012 = qualification and performance specification for rigid boards with Class 1 (general electronic), Class 2 (dedicated service, uninterrupted service desired but not critical), Class 3 (high reliability); IPC-A-600 = visual acceptability illustrations companion to IPC-6012; fabricators default to Class 2 if unspecified; boards called out as Class 3 are often not designed to Class 3 (annular ring). RECALL ONLY: IPC-A-610 (assembly acceptability) and J-STD-001 (soldering requirements) govern the assembled board.

- Source: https://www.electronics.org/ipc-design-standards ; snippets: https://www.protoexpress.com/blog/ipc-6012-ipc-600-standard-use/ , https://iconnect007.com/article/118261/identifying-product-board-class-and-prequote-software/118264/pcb
- Verified: `read_primary`
- What it means for the process: Titles are read_primary; IPC-6012/A-600 class definitions are search_snippet; A-610/J-STD-001 are recall_unverified. For kfr: design standards (222x, 7351, 2152, 2141) drive design-time rules; data standards (Gerber X2/X3, IPC-2581, ODB++, IPC-D-356) drive the fab-output gate; acceptance standards (6012, A-600, A-610) drive first-article acceptance. The spec must name the class once, and every gate inherits it.

### Published schematic checklist - category structure and the few spec-facing items (azonenberg)

Sections: General; Passive components; Power supply (System power input, Regulators, Decoupling, General, Errata); Signals (Digital, Analog, Clocks, Strap/init pins, External interface protection, Debugging/reworkability); Thermal. Notable items: "CAD ERC 100% clean" with every waived ERC error individually inspected and signed off; "Verify pin numbers of all schematic symbols against datasheet or external interface specification document"; "Verify pinning of all cables to other boards in the system"; "Verify estimated power usage per rail against regulator rating"; "Confirm power rail sequencing against device datasheets"; "Ceramic capacitors appropriately de-rated for C/V curve"; "Fusing and/or reverse voltage protection at system power inlet"; "ESD protection on data lines going off board"; "Pullup/pulldowns on all signals that need defined state at boot"; "Test points on all power rails"; "Read errata sheets (if available) for all major devices"; "Power estimates / Thermal calculations for all large / high power ICs".

- Source: https://raw.githubusercontent.com/azonenberg/pcb-checklist/master/schematic-checklist.md
- Verified: `read_primary`
- What it means for the process: Nearly every item is checked against datasheets or generic good practice. Only the interface/cable pinout items and the power-budget items reference a project-level document - and they presuppose one exists ('external interface specification document', 'estimated power usage per rail'). A kfr schematic gate can reuse this category list as the generic half, and must add the spec-traced half.

### Published layout checklist - structure and the pre/post-layout coupling (azonenberg)

Sections: General; Decoupling; DFM/Yield Enhancement; Footprints; Differential Pairs; High-Speed Signals; Power; Sensitive Analog; Mechanical; Thermal; Solder Paste; Solder Mask; Silkscreen; Flex Specific; CAM Production. First item: "Schematic review complete and signed off, including pin swaps done during layout"; then "Layout DRC 100% clean". DFM: "All design rules within manufacturer's capability", "Stackup verified with manufacturer and specified in fab notes", "Controlled impedance specified in fab notes if applicable", "Board finish specified in fab notes", fiducials asymmetric. Mechanical: "Confirm PCB dimensions and mounting hole size/placement against enclosure or card rack design", connectors comply with mechanical standard, clearance for mating cables/heatsinks/screws. Power: "Sufficient width for planes/traces for required current". Silkscreen: "Traceability markings (rev, date, name, etc) provided". CAM: "rerun DRC and zone fills before exporting CAM files", "Export gerber/drill files at the same time to ensure consistency", "Visually verify final CAM files".

- Source: https://raw.githubusercontent.com/azonenberg/pcb-checklist/master/layout-checklist.md
- Verified: `read_primary`
- What it means for the process: Shows the gate dependency (layout review requires a signed-off schematic review, including back-annotated pin swaps) and that layout review needs three external baselines: fabricator capability, the enclosure/mechanical definition, and required current per net. Fabricator capability and mechanical envelope are spec content; 'stackup verified with manufacturer' matches AGENTS.md 'a stackup not confirmed by a fabricator is an estimate'.

### AllSpice checklist: build-order sections, three checkpoints, release rules - and no requirements section

Sections: Schematic review (8 items), Power and decoupling (4), Component selection and derating (6), PCB layout review (7), BOM and lifecycle (5), Release and documentation (5). Timing: "Run the checklist after schematic capture, again after layout, and before release." Release items: the review is tied to the exact design version being released; every section is signed off by its owner; open comments are resolved or recorded with a reason; fabrication and assembly outputs come from the released version; release notes list changes since last release. Review "closes only when each owner signs off on a specific design version." BOM items: every designator has an MPN, DNP set in attributes, single-source parts have approved second source, lifecycle checked for every MPN, BOM matches the variant being built. The article contains no general requirement-compliance section; the only spec-style example is a comment tag asking whether a part "meet[s] our spec".

- Source: https://allspice.io/post/design-review-checklist-template
- Verified: `read_primary`
- What it means for the process: Good model for the generic half and for release discipline (version-bound sign-off, outputs regenerated from the released revision - compatible with kfr's sha256 binding). It also evidences that mainstream published checklists skip the specification; adopting them unmodified would reproduce the gap the owner identified.

### AllSpice Design Review model: pull request + ECO, one review type per stage, including a Requirements review

"It's a combination of a traditional design review and an Engineering Change Order (ECO)"; under the hood a Git pull request. Listed uses "for every phase": requirements review; system block diagram review; component selection review; preliminary and critical schematic review; PCB component placement, stackup, high-speed, and layout review; manufacturing file review (Gerbers, placement, PDFs). Diffs compare a design state against a baseline (main = baseline, develop = new work); goal: "show reviewers what changed, not make them re-review the whole design from scratch." A review with no committed baseline may show everything as new. Comments are "tied to the exact part of the design being reviewed"; teams "leave comments, resolve feedback, and track related issues or milestones"; "Close the review by merging, reverting, or deleting it based on the outcome." The page does not define severity levels or finding statuses.

- Source: https://learn.allspice.io/docs/design-reviews
- Verified: `read_primary`
- What it means for the process: The stage list is a ready-made review sequence that starts with requirements. Diff review only works after a baseline exists: kfr needs one full review per stage that establishes the baseline, then delta reviews bound to (old hash, new hash). Severity/disposition taxonomy must come from elsewhere (see NASA/Fagan findings).

### Diff/visual review tooling around KiCad: CADLAB, KiCanvas, InteractiveHtmlBom, KiBot

CADLAB.io: Git-based (GitHub/GitLab/Bitbucket/Gitea), "review changes with visual diff", "interactive annotations" on the design; native Eagle and KiCad. KiCanvas: "interactive, browser-based viewer for KiCad schematics and boards", embeddable, but "currently in early alpha. There will be bugs and missing features"; KiCad 6+ only. InteractiveHtmlBom: interactive HTML BOM for KiCad, EasyEDA, Eagle, Fusion360, Allegro; reverse lookup by clicking a footprint; "dynamic highlight of nets"; self-contained HTML; "particularly useful when hand-soldering a prototype". KiBot: generates fabrication and documentation files "easily, repeatable, and most of all, scriptably", runs from Makefile or CI/CD (GitHub Action); preflights include ERC, DRC, Check Zone Fills, Fill Zones, Update XML, Check Fields, Set Text Variables; filters can change a violation to error/warning/ignore and ignored errors are still "reported as warnings"; a `diff` output "Generates a PDF with the differences between two PCBs or schematics".

- Source: https://cadlab.io/ ; https://github.com/theacodes/kicanvas ; https://github.com/openscopeproject/InteractiveHtmlBom ; https://kibot.readthedocs.io/en/latest/configuration/preflight.html ; https://kibot.readthedocs.io/en/latest/configuration/outputs/diff.html ; https://github.com/INTI-CMNB/KiBot
- Verified: `read_primary`
- What it means for the process: All of these review the design against itself (previous revision) or against tool rules - none carries requirements. They are reference behaviour for kfr's review page (diff vs baseline, comments anchored to design objects, preflight checks before any output). KiBot's 'ignored still reported' is the same principle as AGENTS.md 'report it; do not filter'.

### kicad-cli as the CI rule engine and fabrication-data exporter

`sch erc` and `pcb drc` both offer `--exit-code-violations` ("Return an exit code depending on whether or not ... violations exist"), `--format report|json`, `--severity-all`; `pcb drc --schematic-parity` ("Test for parity between PCB and schematic"). Exports: `sch export pdf|netlist|bom`; `pcb export gerbers`, `drill` (excellon or gerber), `pos`, `ipc2581` (version B or C), `ipcd356` ("IPC-D-356 netlist for electrical test"), `odb`, `step`, `pdf`, `svg`; `jobset run --stop-on-error`.

- Source: https://docs.kicad.org/9.0/en/cli/cli.html
- Verified: `read_primary`
- What it means for the process: Confirms the generic-rule half of every gate can be automated and evidence-bound (JSON report + exit code), and that the fab-output gate can demand an IPC-D-356 netlist and IPC-2581/ODB++ alongside Gerbers for cross-checking. None of it evaluates the project's requirements.

### KiCad DRC: zone refill, schematic parity, and waiver-like exclusions with comments

DRC options: refill all zones ("zones will be refilled every time the design rule checker is run"; otherwise results may be wrong), report all errors per track, "test for differences between the schematic and PCB" (no effect in standalone PCB editor). Per-rule severity: "error marker, a warning marker, or no marker (ignored)"; "Setting a rule to Ignore ... will completely disable the corresponding design rule check." Individual violations: 'Exclude this violation' "ignores this particular violation, but does not affect any other violations"; 'Exclude with comment' asks for a reason; exclusions persist across runs. Check groups: electrical, design for manufacturing, schematic parity, signal integrity, readability, miscellaneous. Report saved as plain-text .rpt.

- Source: https://docs.kicad.org/9.0/en/pcbnew/pcbnew.html (DRC section, offset ~200000)
- Verified: `read_primary`
- What it means for the process: KiCad's native exclusion carries only a free-text comment - no authorizer, no date - and severity-to-Ignore silently disables a rule. kfr's process must therefore (a) diff severity settings and exclusions between runs and (b) require every exclusion to match an entry in a waiver register with reason, authorized_by and date, per AGENTS.md.

### Vendor hardware design guidelines are a third rule source (Espressif schematic checklist)

Chip-vendor checklist sections: Power Supply, Chip Power-up and Reset Timing, Flash and PSRAM, Clock Source, RF, UART, SPI, Strapping Pins, GPIO, ADC, SDIO, USB, Touch Sensor. Examples: supply "3.3 V and the output current is no less than 500 mA"; "CHIP_PU must not be left floating" and must rise after the 3.3 V rail; 40 MHz crystal within +/-10 ppm; RF traces need 50 ohm impedance control; "GPIO0, GPIO3, GPIO45, and GPIO46 are strapping pins". TI and Octavo publish equivalent per-processor schematic review checklists (seen in search results only).

- Source: https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html
- Verified: `read_primary`
- What it means for the process: Review criteria come from three distinct sources that the record should keep apart: (1) the project specification, (2) component-specific rules from datasheets/vendor guidelines/errata, (3) generic rules (ERC/DRC, IPC, fab capability). Component selection review should collect the applicable vendor checklists as inputs to the schematic gate.

### Pre-layout vs post-layout checkpoints and closing the loop (applied-ee notebook)

Self-review with a structured checklist first, ideally after "stepping away from the design for at least a day"; then peer review. "Schematic review happens first, before layout begins"; layout review once "placement and routing are substantially complete"; sweet spot "when the schematic is substantially complete but before layout has started." "Review the block diagram first." "Check power distribution as a complete system." Self-review categories: power supply and distribution; signal integrity and connectivity; protection and robustness; test and debug access; mechanical and connector interface. "Every issue identified in a review should be recorded (even informally ...)" and "the designer resolves each finding and the reviewer confirms resolution." The page does not mention checking against requirements.

- Source: https://applied-ee.github.io/ee-notebook/docs/design-development/schematic-design/early-design-reviews
- Verified: `read_primary`
- What it means for the process: Supports a hard checkpoint between schematic and layout, and the two-party closure rule (author fixes, reviewer confirms). Again no requirement baseline in the published practice.

### First-article / bring-up as the last review, recorded as expected vs measured

Stages: Pre-Power (magnified visual inspection for bridges, missing/rotated parts; continuity; rail-to-ground resistance - "A reading of zero ohms is a dead short - do not apply power"); Power-On (current-limited bench supply set slightly above expected idle current, power domains one at a time, "Check voltage at the output of each regulator" before powering downstream, check for heat); First Measurements ("Measure every supply rail at the IC power pins, not at the regulator output"; oscillator running at correct frequency; JTAG/SWD connects; UART/I2C/SPI respond); Functional Smoke Test. Record expected, measured and actual values: "What matters is that the data exists and can be referenced later"; feed observations into a rev-2 change list. AS9102 (aerospace FAI; search snippets only) uses Form 1 part-number accountability and Form 3 characteristic accountability recording each design characteristic's measured result and non-conformances.

- Source: https://applied-ee.github.io/ee-notebook/docs/design-development/prototyping-and-bring-up/bring-up-checklists ; AS9102 via search snippets (e.g. https://www.lockheedmartin.com/content/dam/lockheed-martin/uk/documents/suppliers/SQAG001.pdf)
- Verified: `read_primary`
- What it means for the process: Bring-up 'expected' values (rail voltages, idle current, clock frequency) are specification acceptance criteria; without a spec the bring-up checklist has no pass/fail column. AS9102 part is search_snippet only. kfr's process should pre-generate the bring-up sheet from the spec and return measured values as evidence closing spec requirements whose verification method is 'test'.

### Fabrication-output review: what the fabricator needs and warns about (Eurocircuits, Ucamco)

Eurocircuits: accepts native KiCad/Eagle, Gerber X3 (best for PCB + assembly data), X2, ODB++; drill as XNC/Excellon with PTH/NPTH classification; a Gerber Job file whenever Gerber is supplied; separate BOM file ("The BOM information held in a CAD system is usually insufficient"); CPL placement; one archive containing one version of the design; "Only provide the data necessary to produce your board"; layer function clear from file names; review output in a Gerber viewer before ordering. Ucamco: Gerber attributes carry meta-information such as "whether a graphics object is an SMD pad, a via pad or a fiducial, or net names"; "The Gerber job file transfers PCB fabrication characteristics, such as thickness or finish." Stack-up/netlist/units requirements were not covered on these pages.

- Source: https://www.eurocircuits.com/input-data-requirements ; https://www.ucamco.com/en/gerber
- Verified: `read_primary`
- What it means for the process: Fab-output gate content: single unambiguous revision, complete layer set + drill + outline + job file with thickness/finish, BOM/CPL consistent with the released variant, visual CAM check. Finish, thickness, class and stackup in the job file/fab notes must equal the spec's manufacturing section - a spec-traced check.

### Inspection roles, process and defect definition (Fagan)

Steps: planning, overview, preparation, inspection meeting, rework, follow-up. Roles: author/designer; reader (paraphrases the document); reviewers; moderator ("responsible for the inspection session, functions as a coach"); recorder (documents defects). Entry and exit criteria are explicit; exit criteria come from a high-level document used as the standard for checking the low-level one. A defect is "Any failure of the low-level document to satisfy the high-level requirements". Defects classed major or minor (minor = does not threaten correct functioning). Follow-up: moderator verifies fixes and that no new defects were introduced; non-trivial rework gets re-inspection. Effectiveness claims on the page: fixing early costs "up to 10 to 100 times less" (Fagan 1976); IBM 80-90% defect detection is tagged 'citation needed'.

- Source: https://en.wikipedia.org/wiki/Fagan_inspection
- Verified: `read_primary`
- What it means for the process: In formal inspection a defect is DEFINED relative to the higher-level document - with no specification there is formally nothing to be defective against except generic rules. Gives kfr its role set and the follow-up step (re-verify after rework against the new bytes).

### NASA peer review/inspection practice: roles, severity, closure, effectiveness

"The moderator is the single person responsible for overseeing the inspection process"; author performs rework and confirms corrections with the moderator; managers generally should not attend and "defects found during inspections are never used to evaluate authors"; hardware and system engineers review for hardware control, fault handling, testability. Moderator checks entry criteria and at follow-up verifies "that all exit criteria for inspection are met"; otherwise the product returns to rework. Recorder keeps the defect list with classifications and dispositions; moderator records time per phase and reports defect counts by severity and type. Classes: major, minor, clerical; "Major defects are required to be removed"; "Minor and trivial defects are removed at the author's discretion". Each open issue is resolved as a non-issue, a defect, or a problem report/change request. Meetings "no more than 2 hours". "a well-performed inspection typically removes between 60 and 90 percent of the existing defects." Details deferred to NASA-STD-8739.9 (not read).

- Source: https://swehb.nasa.gov/display/SWEHBVD/7.10+-+Peer+Review+and+Inspections+Including+Checklists
- Verified: `read_primary`
- What it means for the process: Supplies the severity scheme (major = must fix / minor = advisory / clerical), the three legal outcomes of an open issue, the minimum review record, and a session-size limit. Software-oriented source; apply to hardware by analogy.

### Peer-review effectiveness numbers are software-derived and partly vendor-sourced

SmartBear/Cisco study (2500 reviews, 50 developers, 3.2 M LOC): review no more than 200-400 LOC at a time; defect density drops sharply above ~200 and is near zero after 400; not more than 60-90 minutes per session; inspection rate under 300-500 LOC/hour; the '70-90% defect discovery' yield is SmartBear's own extrapolation. Fagan's classic figures: ~100-125 SLOC/hour preparation, 130-150 SLOC/hour meeting, meetings <= 2 hours (lecture notes). No hardware/PCB-specific effectiveness dataset was found.

- Source: https://smartbear.com/learn/code-review/best-practices-for-peer-code-review/ (search snippet) ; https://www.math.unipd.it/~tullio/IS-1/2004/Approfondimenti/Inspections-Walkthroughs.pdf (search snippet)
- Verified: `search_snippet`
- What it means for the process: Use only as a qualitative rule: bound each review session (one sheet / one functional block / one delta), because detection falls with size and duration. Do not quote the percentages as PCB facts.

### ECSS review standard uses RID forms with major/minor classification and joint closure

ECSS-M-ST-10-01C 'Organization and conduct of reviews' (15 Nov 2008): problems, questions and solutions from examining the documentation are recorded on review item discrepancy (RID) forms; clause 5.6 RID processing; Annex B (normative) RID DRD. Predecessor form ECSS-M-30-01A: the review group classifies each RID as major or minor, gives a final recommendation, passes it to the decision-making authority if required; closure recorded by joint signature of supplier and customer. The 10-01C PDF was downloaded but its text could not be extracted, so clause wording is unverified.

- Source: https://ecss.nl/wp-content/uploads/standards/ecss-m/ECSS-M-ST-10-01C15November2008.pdf (not readable) ; https://crae.upc.edu/en/crae-projects/ecss-documents/documents/ecss-m-30-01a-rid_form.doc (snippet)
- Verified: `search_snippet`
- What it means for the process: Second independent framework (European space) with the same shape: one form per discrepancy, major/minor, escalation of majors to a decision authority, two-party closure. Corroborates the NASA/Fagan pattern; exact fields need the standard read directly.

### A clean tool run is not proof the design meets requirements; reviewers need the system description as input (NASA Office of Logic Design)

The review goal is "proving that the design will reliably meet all requirements and specifications." "Running HDL simulations and test benches is insufficient proof of a design's correctness." "The FPGA application can not be properly reviewed without knowing it's electrical environment." Reviewer inputs listed: system description (PDR/CDR packages or specifications), board schematics, design sources, tool logs, board artwork for signal/power integrity. "each warning must be dispositioned, after each synthesis run." Timing margins to be evaluated over the full required temperature/voltage range, any reduced range justified.

- Source: https://klabs.org/DEI/References/design_guidelines/nasa_guidelines/review/review.htm
- Verified: `read_primary`
- What it means for the process: Hardware-specific statement of the owner's point: ERC/DRC/gate-clean (tool rules) is necessary and insufficient; the reviewer's data package must include the specification and operating environment. Also: every warning gets a disposition, none is silently filtered.

### Minimal contents of a PCB project requirements document per a mainstream EDA vendor (weak source)

Requirements document "contains the general overview, timeline, technical specifications, and the basic design diagram"; technical items listed: number of inputs, communication interfaces, memory arrangement, power requirements, PCB size limitations, required mounting hole coordinates. "Before you start your design, walk through the document with your client" and "ask your client to approve the document detailing all project requirements." A Siemens blog (snippet only) lists requirements as its own checklist item alongside schematic, BOM, fab/assembly drawings and test instructions.

- Source: https://resources.altium.com/p/optimize-pcb-designs-product-development-clear-client-requirements
- Verified: `read_primary`
- What it means for the process: Vendor blog, not a standard. No authoritative, PCB-specific template for a board-level requirements specification was found; the category list for kfr's project spec has to be assembled from the parameters the checklists and IPC standards consume (see recommended elements) - treat that list as a design decision for the owner, not as a cited standard.

### Synthesis (this agent's classification, not stated by any single source): what is checked against the specification vs against generic rules

SPEC-TRACED (needs a project requirement to have a pass/fail): functions present per block diagram; external interfaces and connector pinouts/keying vs interface definition; input power range, rail voltages/tolerances, per-rail load and power budget, sequencing intent; signal performance targets (data rates, accuracy, noise); working voltages per net pair, coating and altitude that select IPC-2221 clearance category, plus safety creepage/isolation; max continuous current and allowed temperature rise per power net (IPC-2152 inputs); ambient range and thermal limits; board outline, mounting holes, height limits, connector positions vs enclosure; IPC performance class and producibility level; target fabricator/assembler capability, layer count, stackup, finish, impedance targets; test access and bring-up expected values; lifecycle, second-source, cost and quantity targets; regulatory targets (EMC, safety, RoHS/REACH); DNP/variant definition. GENERIC or COMPONENT-DERIVED (checkable without a spec): ERC clean; DRC clean with zones refilled; schematic-PCB parity; symbol pin numbers and footprint vs datasheet; decoupling per datasheet; strap/reset/boot pin states per datasheet; pull-ups on open-drain; derating rules; crystal load caps; ESD on off-board lines; return-path continuity; diff-pair coupling/skew; thermal relief; paste/mask/silk rules; fiducials; fab-file consistency (Gerber/drill exported together, IPC-D-356 netlist matches). Evidence base: the published checklists read above consist almost entirely of the second group and only presuppose the first.

- Source: Derived from: https://raw.githubusercontent.com/azonenberg/pcb-checklist/master/schematic-checklist.md ; https://raw.githubusercontent.com/azonenberg/pcb-checklist/master/layout-checklist.md ; https://allspice.io/post/design-review-checklist-template ; https://www.electronics.org/TOC/IPC-2221B.pdf ; https://www.electronics.org/TOC/IPC-2152.pdf
- Verified: `read_primary`
- What it means for the process: The underlying items are read_primary; the two-column split is an inference by this agent and should be reviewed by the owner. It is the proposed skeleton for kfr's two-ledger review record (spec compliance ledger vs generic-rule ledger) and for the section list of the project specification.

**Recommended elements**

- Define a Gate 0 'project specification review' that must be passed (owner approval with name and date, spec file sha256 recorded) before any CAD review starts; a review opened without a baselined spec reports every spec-traced clause as not_verified (exit 6), never as pass.
- Write the project specification as uniquely numbered 'shall' requirements, one thought each, each with rationale, a measurable acceptance criterion and a verification method (analysis, inspection, test, demonstration, or automated tool check).
- Give the specification fixed sections so nothing is silently omitted: purpose and block-level functions; external interfaces and connector pinouts; power (input range, rails, per-rail current, sequencing); electrical performance; mechanical envelope (outline, mounting, height, connector positions); environment (temperature, altitude, humidity, vibration, coating); safety/regulatory/EMC targets and working voltages; manufacturing (IPC class, producibility level, fabricator/assembler capability, layer count, stackup, finish, impedance); test and bring-up expectations; sourcing/cost/lifecycle; variants; explicit out-of-scope list.
- Allow open items only as TBR entries carrying a best estimate, rationale, owner and due gate, and list all open TBD/TBR items at the top of every review record.
- Keep a requirements compliance matrix per project: requirement ID -> verification method -> gate at which it is checked -> evidence artifact with sha256 -> status (pass / finding / not_verified / waived), and derive the gate exit code from it using the existing 0/5/6/2 contract.
- Run the review as ordered gates with entrance criteria: G0 specification, G1 architecture/block diagram/power tree, G2 component selection and BOM, G3 schematic (pre-layout), G4 placement + stackup + constraints, G5 routing/layout (post-layout), G6 DFM/DFA/DFT against the named fabricator and assembler, G7 fabrication-output package, G8 first article and bring-up.
- Make each gate's entrance criterion 'all major findings of the previous gate closed, or an owner-approved closure plan recorded', and make the layout gate require a signed-off schematic gate including any pin swaps made during layout.
- Keep two separate ledgers in every gate report - spec-traced checks (cite requirement IDs) and generic checks (ERC/DRC, IPC, datasheet/vendor guideline, fabricator capability) - so a clean tool run can never be read as requirement compliance.
- Record for every generic check which rule source it came from (tool rule set hash, IPC document, datasheet/vendor guideline revision, fabricator capability sheet) and treat the applicable vendor hardware-design checklists and errata as inputs collected at the component-selection gate.
- Assign roles per review: author (generating agent or human), independent reviewer (never the author of that stage), moderator/recorder (administers entry/exit criteria and the record), and decision authority (the human owner, the only role that may waive or accept a deferral).
- Use one finding record format: ID, gate, design revision hash, location (sheet/reference/net/coordinates), linked requirement ID or generic rule source, description, evidence, severity, originator, recommended resolution, disposition, disposition rationale, responsible party, closing evidence hash, closed-by.
- Classify findings as major (violates a requirement or a mandatory rule; blocks the gate), minor (advisory; fixed at author's discretion), clerical, and keep not_verified as its own state rather than a severity.
- Allow exactly four dispositions - fix, waive (reason + authorized_by + date, human only), defer (owner-approved, with target gate and owner), reject as non-issue (with rationale) - and close a 'fix' only when the reviewer confirms it against the new design hash.
- Mirror every KiCad DRC/ERC exclusion and every rule-severity change in the waiver register, and fail the gate when an exclusion or severity change exists without a matching authorized waiver.
- After a stage has a baselined full review, review subsequent changes as diffs bound to (baseline hash, new hash), and require a new full review when the specification revision changes.
- Bound each review session to one sheet, functional block or delta so that review scope stays small, and record the scope actually covered so that unreviewed areas remain explicitly not_verified.
- Define the fabrication-output gate as: outputs regenerated from the released revision after zone refill and a fresh DRC with schematic parity, Gerber and drill exported together, IPC-D-356 netlist (and IPC-2581/ODB++ where used) cross-checked against the design, fab notes stating class, stackup, finish and impedance exactly as in the specification, one revision per package, visual CAM check recorded.
- Generate the bring-up/first-article sheet from the specification (expected rail voltages, idle current, clock frequencies, interface responses) with expected / measured / verdict columns, and feed measured results back into the compliance matrix as the evidence for requirements verified by test.
- Fix the minimum review record: design identification and hashes, specification revision and hash, gate, date, participants and roles, checklist and rule-set versions, tool versions, scope covered, findings with dispositions, open items and TBRs, compliance-matrix snapshot, and the owner's decision (proceed / proceed with actions / repeat gate).
- Put the specification under change control: a change to a requirement, acceptance criterion or waiver is its own owner-approved change with a reason, and is never made by the agent whose check it would turn green.
- Give the three existing meanings of 'spec' distinct names in the process document (tool product specification, connectivity/synthesis spec, project requirements specification) so reviews cite the right one.

**Warnings**

- Treating ERC/DRC/gate-clean as 'the design is correct': tool rules verify internal consistency and manufacturability, not that the board does what it must (NASA: simulations/tool runs are 'insufficient proof of a design's correctness').
- Adopting a published checklist as the whole review: the widely used checklists (azonenberg, AllSpice, applied-ee) contain almost no requirement-traced items, so they reproduce the missing-specification gap by construction.
- Writing requirements that cannot be verified ('robust', 'low noise', 'small') or without an acceptance criterion - they can only ever be reported as not_verified, or worse get passed on reviewer taste.
- Editing the specification, a waiver, a rule severity or a DRC exclusion to make a check pass; KiCad's 'Ignore' severity disables a rule completely and an exclusion carries only a free-text comment with no authorizer or date.
- Conflating review-page 'Ignore' state, KiCad exclusions and authorized waivers - three different things with different authority.
- Starting diff-based review without a baselined full review: with no baseline everything shows as new (AllSpice), and with a baseline nobody ever re-examines the unchanged parts against a changed specification.
- Author acting as own reviewer - including the same agent (or the same prompt/context) generating and then approving a stage; formal practice requires a reviewer without direct responsibility for the stage.
- Reviewing too much in one sitting; defect detection drops with size and duration (software data, used here only qualitatively).
- Calling out IPC Class 3 (or any class) in fab notes without designing to it, or leaving the class unstated so the fabricator silently defaults (reported as Class 2 by fabricator blogs; IPC-6012 text itself was not read).
- Using IPC-2221 as an acceptance document: its own purpose clause says it is not a performance specification for finished boards nor an acceptance document for assemblies (those are IPC-6012/A-600/A-610).
- Releasing fabrication outputs that were not regenerated from the reviewed revision, exported at different times, or generated without refilling zones - the reviewed design and the manufactured design then differ.
- Treating an unconfirmed stackup, impedance or fabricator capability as fact; published practice is 'stackup verified with manufacturer and specified in fab notes'.
- Collapsing 'not checked' into 'passed': unreviewed scope, unreadable inputs and unresolved TBD/TBR items must remain visible in the record.
- Closing findings on the author's word; closure needs reviewer confirmation against the new bytes, and non-trivial rework needs re-inspection.
- Using defect counts to judge the author (human or agent) - NASA guidance forbids it because it suppresses reporting.
- Quoting effectiveness percentages (60-90 %, 70-90 %, 80-90 %) as PCB facts: they are software-inspection figures, some vendor-sourced or flagged 'citation needed'; no PCB-specific dataset was found.
- Relying on KiCanvas as sole review evidence: its README states it is early alpha with missing features.
- Citing 21 CFR 820.30 as current law without checking: from recall (unverified) FDA's QMSR replaced it in 2026 by incorporating ISO 13485; it is used here only as a clear model of design controls.
- Name collision in kfr: 'spec.yaml' is a connectivity spec and docs/product-spec.md specifies the tool; neither is the project requirements specification, and reusing the word without qualification will hide the gap again.
- Several items in this report are search-snippet or recall only (IPC-6012/A-600 class definitions, IPC-7351 density levels, ECSS RID clauses, AS9102, NASA verification-matrix columns, SmartBear numbers) - verify against the primary document before writing them into doctrine.

## Standards backbone for developing a small mechatronic product (electronics + firmware + mechanics) to a bench-tested state, plus project scheduling

**Access:** All sources read on 2026-11-20. WebSearch and WebFetch worked. I fetched and read these pages directly: Mermaid Gantt docs, PlantUML Gantt docs, TaskJuggler manual (table of contents and `depends` page), EU AI Act Article 14 (artificialintelligenceact.eu mirror, not EUR-Lex), NIST AI RMF Core (airc.nist.gov), prostep ivip ECAD/MCAD project page, NASA SWEHB topic 7.09, and Wikipedia on MRL (secondary).

Not reachable:
- De Gruyter VDI 2206 paper (HTTP 405).
- PMI CPM article (HTTP 403).
- NASA NPR 7123.1D PDF: it downloaded but could not be read, because no PDF text extraction is available here. Appendix G criteria are therefore not quoted.
- TaskJuggler intro page (404).
- A nasa.gov Appendix G page (404).

All paid standards (VDI/VDE 2206, ISO/IEC/IEEE 15288, ISO 9001, IEC 62304, ISO/IEC/IEEE 12207, ISO 21502, ISO/IEC 42001, AS9102, IPC-A-610, IEC 60529) were not read in full text. Facts about them are search snippets of tables of contents or secondary summaries, or recall, and are labelled so.

Read-only was respected: I created, edited and committed nothing. One side effect: the WebFetch tool itself saved the NASA PDF under [omitted]Users\[omitted]\.claude-anthropic\projects\D--Projects-KiCad-Fusion-routing\a3fb05b6-c30c-4966-973c-7eb38025c807\tool-results\webfetch-1795183516915-hmfksb.pdf. That is outside the repository, and I did not write it deliberately.

### Standards backbone: small mechatronic product to a bench-tested state

All sources read 2026-11-20. Labels: **[P]** = read-primary (page fetched and read, publisher is the origin). **[P2]** = page fetched and read, but a secondary source. **[S]** = search snippet only. **[R]** = recall-unverified.

No paid standard was read in full text. Every statement about normative wording is [S] or [R] and must be checked against a purchased copy before the process document cites clause text.

#### 1. V-model for multi-discipline development

**VDI/VDE 2206:2021-11** "Development of mechatronic and cyber-physical systems" replaces the 2004 edition.
- Section 6 covers: product life-cycle classification, the V-model, core tasks in the middle strand, tasks in the inner and outer strands, and nesting of the V-model. Section 7 is a main-feature list; an annex holds guiding questions. [S, table of contents: https://m.vdi.de/fileadmin/pages/vdi_de/redakteure/richtlinien/inhaltsverzeichnisse/3280487.pdf ; https://www.din.de/en/wdc-beuth:din21:342674320/toc-3280487/download]
- Three strands [R, consistent with the table of contents]:
  - middle: the core tasks along the V;
  - inner: requirements engineering, running continuously;
  - outer: modelling and analysis.
- Core tasks along the V [R]: requirements elicitation; system architecture and design; implementation of system elements (mechanics, electronics, software in parallel); system integration and verification; validation and transition.
- Six checkpoints: business model, specification, architecture, implementation, integration, transition. They are for examining results and open questions with guiding questions, not six fixed approval meetings. [S, third-party summary: https://umbrex.com/resources/frameworks/manufacturing-industrial-equipment-frameworks/vdi-vde-2206-mechatronic-development-v-model/ ; authors' paper abstract: https://ris.uni-paderborn.de/record/24080]
- The authors' paper states that the introduction of checkpoints and the integration of requirements engineering are the new content. [S: https://www.degruyterbrill.com/document/doi/10.1515/auto-2020-0015/html — fetch failed with HTTP 405]
- The checkpoints do not cover the production system [S, Paderborn record]. That fits the brief's end point.
- Could not confirm: exact checkpoint definitions and guiding-question text.

**ISO/IEC/IEEE 15288:2023** (2nd edition, replaces 2015).
- Clause 6.4 holds 14 technical processes: business or mission analysis; stakeholder needs and requirements definition; system requirements definition; system architecture definition; design definition; system analysis; implementation; integration; verification; transition; validation; operation; maintenance; disposal. [S: https://standards.iteh.ai/catalog/standards/iso/4109ef6c-8070-4ebe-89d8-c45ae8413981/iso-iec-ieee-15288-2023 ; https://sebokwiki.org/wiki/ISO/IEC/IEEE_15288]
- For the brief's scope, operation, maintenance and disposal are out. Leaving them out should be a recorded tailoring decision.

**Level pairing** [R; standard V-model practice, with terms from 15288 and VDI 2206]:

| Left leg (specify) | Right leg (prove) | Question answered |
|---|---|---|
| Stakeholder / product requirements | Validation (bench, against intended use) | Did we build the right product? |
| System requirements + architecture + ICDs | System test / system verification | Does the integrated product meet its system requirements? |
| Discipline design (electronics, firmware, mechanics) | Integration test (board + firmware, board + enclosure) | Do the parts work across their interfaces? |
| Unit design (circuit block, software unit, part) | Unit test (block test, unit test, part inspection) | Does each unit meet its own spec? |

Rule: each right-leg test plan is written when its left-leg partner is baselined, not after implementation.

#### 2. ISO 9001:2015 clause 8.3

Sub-clause titles (8.3.1 General to 8.3.6 Changes) are confirmed [S, ISO table of contents via https://store.accuristech.com/wrc/products/preview/1902439]. The content below is from secondary guides [S: https://www.isms.online/iso-9001/clause-8-3-design-and-development-of-products-and-services/ ; https://open-exam-prep.com/study-guides/cqi-irca-qms-lead-auditor/clause-8/clause-8-design].

| Sub-clause | Requirement in short | Process mapping |
|---|---|---|
| 8.3.2 Planning | Stages, the reviews / verification / validation required, responsibilities and authorities, interfaces between those involved, documented information needed | Lifecycle + profile selection + Gantt |
| 8.3.3 Inputs | Functional and performance requirements, statutory / regulatory requirements, standards; adequate, complete, unambiguous; conflicts resolved | Owner-approved specification |
| 8.3.4 Controls | Review, verification, validation as three distinct controls; actions on problems; records retained | Gates; author is not reviewer |
| 8.3.5 Outputs | Meet inputs; adequate for later processes; include or reference acceptance criteria; retained | Hash-bound deliverables |
| 8.3.6 Changes | Identified, reviewed, controlled; retain the change, the review result, the authorisation and the action taken | Change shows what it re-opens |

Could not confirm verbatim wording. A revision of ISO 9001 was reported as planned [R]; I could not confirm whether it has been published.

#### 3. Interface control

"ICD" is practice from NASA and systems engineering. Interface management is a process in NPR 7123.1 [R]. No single standard prescribes the contents; the tables below are engineering convention [R].

| ICD | Contents |
|---|---|
| Electronics – firmware | Pin map (MCU pin, net, direction, alternate function, electrical level, reset state, pull). Peripheral allocation (bus, address, speed, DMA / IRQ). Clock tree and frequencies. Power sequencing and reset timing. Boot mode straps. Programming / debug interface. Update path and rollback. Memory map (flash partitions, bootloader, config, calibration). Hardware revision identification (ID straps / EEPROM). Timing budgets. Safe-state on fault. |
| Electronics – mechanics | Board outline and thickness. Mounting holes (position, diameter, keep-out, earthing). Connector positions and mating direction. Height keep-outs per side. Thermal interface (dissipation per part, pad area, allowed temperatures). Light pipes / buttons. Label and marking area. Datum scheme. Tolerances. |
| Firmware – host | Physical layer and framing. Message catalogue with IDs. Field types and endianness. Timing / timeouts. Error handling. Versioning and compatibility rule. Checksum / authentication. State machine. |

**Exchange formats**
- IDF: outline, keep-outs and placement. Devised at Mentor Graphics. Less detail than STEP. [P2: https://en.wikipedia.org/wiki/Intermediate_Data_Format]
- STEP (ISO 10303 AP203/AP214/AP242) for 3D geometry. [R]
- IDX (prostep ivip "Incremental Data Exchange"):
  - Schema V6.0 "completed and released in December 2025"; 3D keep-outs deferred to V7. [P: https://www.prostep.org/en/projects/ecad/mcad-collaboration-implementor-forum]
  - A Baseline file carries the full design; a Proposal carries only added / modified / deleted objects; a Response accepts or rejects each. [S: https://blogs.sw.siemens.com/electronic-systems-design/2024/10/08/development-of-the-ecad-mcad-collaboration-idx-standard/]
  - Tool support lags: Altium is reported to support IDX 2.0 only. [S: https://techdocs.altium.com/display/ADOH1/IDX+Support]
  - KiCad IDX support: not found, not checked.

**Change control.** The IDX baseline / proposal / response model is the published pattern, and it generalises:
- an ICD is a baselined, versioned, hashed artefact owned by neither discipline;
- a change is a proposal naming the affected items;
- both sides record accept or reject;
- the owner approves;
- every consumer bound to the old hash goes stale.

#### 4. Hardware build phases

**These are industry convention, not a standard.** No standards body defines them. The sources are vendor and consultancy guides, definitions vary by company, and the published quantities (100 to 1,000 units at EVT) describe consumer mass production, not this scope. [S: https://instrumental.com/wp-content/uploads/2020/10/EVT-DVT-PVT-Whitepaper.pdf ; https://embeddedartistry.com/fieldmanual-terms-tags/npi-process/ ; https://formlabs.com/blog/validation-testing-product-development-poc-evt-dvt-pvt-mp/ ; https://www.fictiv.com/?p=1151]

| Phase | Purpose | Exit (as published) | Relevance here |
|---|---|---|---|
| Proto | Prove key concepts | One design concept chosen | In scope |
| EVT | Works-like + looks-like units; functional, performance and reliability requirements met by one configuration | Design meets functional requirements | In scope; maps to "bench-tested" |
| DVT | Production-intent parts and tooling; test limits enforced; compliance and environmental tests typically here | Confidence in corrective actions; cosmetic limits set | Partly: CE lab test sits here |
| PVT | Production line at rate and yield | Mass-production yield at speed | Out of scope (recorded exclusion) |

#### 5. Hardware test practice

**Board bring-up** [S, practitioner sources, consistent with each other: https://applied-ee.github.io/ee-notebook/docs/design-development/prototyping-and-bring-up/bring-up-checklists ; https://resources.altium.com/p/expert-tips-safely-powering-your-new-pcb-first-time ; https://jlcpcb.com/help/article/pcba-first-power-on-troubleshooting ; https://resources.pcb.cadence.com/blog/the-definitive-guide-to-pcb-bring-up]

1. Unpowered visual inspection under magnification: polarity, rotation, bridges, missing parts.
2. Unpowered resistance from each rail to ground and rail to rail.
3. First power from a bench supply, current limit slightly above expected idle. Stop if it enters constant-current mode.
4. Rails one at a time where enables allow. Log expected / measured voltage and current.
5. Clocks and reset on a scope.
6. Debug-probe connection and programming.
7. Interfaces one by one with minimal firmware.
8. Start the next-revision issue list during bring-up.

**DVT plan structure** [R; convention, consistent with ISO 9001 8.3.4 and ISO/IEC 17025 ideas]
- Per test case: ID, requirement ID(s), method, setup, conditions, expected value with limits, measured value, verdict (pass / fail / not_verified), unit serial and hardware revision, firmware version + hash, equipment ID with calibration due date, measurement uncertainty where relevant, sample size and rationale, tester, date, raw-data hash.
- With n = 1, results show conformance of that unit only. State this in every report.

**First-article inspection**, using AS9102 as the model:
- Form 1 Part Number Accountability; Form 2 Product Accountability (materials, special processes, functional testing); Form 3 Characteristic Accountability (every ballooned characteristic with requirement, result, tool). [S: https://www.lockheedmartin.com/content/dam/lockheed-martin/eo/documents/suppliers/rms/rms-quality-fai-July-2022.pdf]
- Rev C is reported to add a field for embedded software and to expect the reviewer and approver to be different people. [S, single vendor source, weak: https://gndctl.com/insights-library/how-to-fill-out-as9102-forms]

**IPC-A-610** (current revision reported as J, 2024). [S: https://blog.ansi.org/ansi/acceptability-electronic-assemblies-ipc-a-610j-2024/]
- Class 1: general electronic products. Class 2: dedicated service. Class 3: high performance.
- The customer chooses the class; Class 2 is the usual commercial default. [S: https://escatec.com/blog/which-ipc-a-610-class-is-best-for-your-printed-circuit-board-assembly]

**Readiness sources**
- NASA NPR 7123.1 Appendix G holds entrance / success criteria tables: Table G-8 for PRR, Table G-10 for TRR. [S: https://explorers.larc.nasa.gov/APSMEX25/SMEX/pdf_files/NASA02_NPR_7123_1D.pdf — PDF downloaded but unreadable here; **criteria text could not be confirmed**]
- NASA SWEHB 7.09: TRR confirms "all preparations for testing—such as software, hardware, test environments, and documentation—are complete" and "All requirements are adequately covered by test cases". [P: https://swehb.nasa.gov/x/dABiC]
- DoD MRL (definitions cite the DoD MRL Deskbook) [P2: https://en.wikipedia.org/wiki/Manufacturing_readiness_level]:
  - MRL 4: "Capability to produce the technology in a laboratory environment."
  - MRL 5: prototype components in a production-relevant environment.
  - MRL 6: prototype system or subsystem in a production-relevant environment.
  - MRL 8: pilot line demonstrated.
  - Nine threads: technology and industrial base, design, cost and funding, materials, process capability and control, quality, workforce, facilities, manufacturing management.
- The brief's end point corresponds to roughly MRL 4 to 5 (my mapping, not a published one). The threads make a useful checklist skeleton.

#### 6. Firmware lifecycle skeleton

**IEC 62304** clause 5 [S, table of contents: https://webstore.ansi.org/preview-pages/IEC/preview_iec62304%7Bed1.1%7Den.pdf ; https://www.mathworks.com/discovery/iec-62304.html]:
- 5.1 development planning; 5.2 requirements analysis; 5.3 architectural design; 5.4 detailed design; 5.5 unit implementation and verification; 5.6 integration and integration testing; 5.7 system testing; 5.8 release.
- Plus 6 maintenance, 7 risk management, 8 configuration management, 9 problem resolution. [R]
- It is a medical-device standard. Use it as a naming model only; no compliance claim.

**ISO/IEC/IEEE 12207:2017** mirrors the 15288 process names for software. A 2026 edition is reported as superseding it. [S: https://standards.ieee.org/standard/12207-2017.html — confirm the edition before citing]

**Scaled skeleton** [R]
- Plan; requirements traced to system requirements and the electronics–firmware ICD; architecture; units with host-run unit tests.
- Integration tests on target; hardware-in-the-loop tests driving real I/O on the bench.
- Problem log and configuration management.
- Release record: semantic version, git commit, binary sha256, toolchain versions, compatible hardware revision(s), ICD hash, test-report hash, known anomalies.
- Coding standard: MISRA C (named only).

#### 7. Mechanical deliverables and reviews

Named standards only [R]: ISO 128 / ISO 129-1 (drawings, dimensioning); ISO 8015 and ISO 1101 (GPS, geometric tolerancing) or ASME Y14.5; ISO 2768 / ISO 22081 (general tolerances); ISO 286 (fits); IEC 60529 (IP code: first digit solids 0–6, second digit water 0–9); IEC 62262 (IK).

Deliverables and reviews [R]:
- 3D model plus drawings with datums tied to the electronics–mechanics ICD.
- Tolerance stack-up (worst-case, and RSS where justified) for board-to-enclosure, connector-to-aperture and button stacks.
- DFM review against the chosen process and the manufacturer's published rules (draft, wall thickness, minimum feature).
- IP rating: a claim needs a test to IEC 60529. A bench check is pre-compliance only and is reported `not_verified` otherwise.
- Thermal check: estimate, then measurement at maximum load in the closed enclosure.
- Fit check against the board STEP model (interference / clearance report bound to both hashes), then a physical fit check.
- First article of parts: ballooned drawing, measured values.

#### 8. Project scheduling

**Terms**
- ISO 21502:2020 has schedule clauses 7.6.x (estimating durations, developing, controlling the schedule). WBS guidance is the separate ISO 21511:2018. [S: https://committee.iso.org/sites/tc258/home/projects/published/iso-21511-ed1.html ; DIN table of contents]
- PMBOK [S, secondary: https://open-exam-prep.com/study-guides/capm/predictive-plan-based-methodologies/critical-path-and-schedule-calculations]:
  - WBS = deliverable-oriented hierarchical decomposition; the lowest level is the work package.
  - Four logical relationships: FS, SS, FF, SF, with lag (delay) or lead (negative lag).
  - Total float = the delay possible without delaying project finish. Free float = the delay possible without delaying any successor's early start.
  - Critical path = the longest path, with total float zero.
  - CPM = a forward pass (early start / finish) then a backward pass (late start / finish).
- Rolling-wave planning: near-term work is detailed, later work stays at planning-package level. [R, PMBOK]
- Milestones are zero-duration; gates are milestones with a decision. [R]
- Baseline = the approved schedule; variance = actual or forecast minus baseline; re-baselining is an authorised change. [R]
- External lead times (PCB fab / assembly, parts, enclosure, test-lab slot) are modelled as tasks with an external resource, or as FS lag, so they appear on the critical path. [R]

**Single constrained human.** CPM ignores resources. Critical chain is the longest path once resource constraints are counted. It discourages multitasking and uses project and feeding buffers. [P2: https://en.wikipedia.org/wiki/Critical_chain_project_management]
- Consequence here: owner tasks (decisions, reviews, approvals, ordering) must be explicit tasks with the owner as resource and levelled. Otherwise agent work piles up at gates.

**Formats**

| Format | Can do | Cannot do | Source |
|---|---|---|---|
| Mermaid `gantt` | Sections; `after` (FS) and `until`; durations; `done` / `active` / `crit` / `milestone` tags; excludes; renders natively in Markdown hosts | No SS / FF / SF; no lag; no baseline; no resources; no percent complete; `crit` is manual styling, not computed; flat (no WBS nesting) | [P] https://mermaid.js.org/syntax/gantt.html |
| PlantUML gantt | Start/end tied to another task's start/end; lag ("starts 3 days after"); percent complete; resources and days off; milestones; closed days | No baseline; no critical-path calculation; no WBS summary tasks; no levelling | [P] https://plantuml.com/gantt-diagram |
| TaskJuggler (tj3 v3.8.4) | Text-based scheduler: `depends` / `precedes` with `onstart` / `onend` and `gaplength` / `gapduration`; effort / duration / length; `allocate`; `scenario`; `booking`; `complete`; `minstart` / `maxstart`; nested tasks; reports and export | Computes dates itself, which conflicts with owner-set dates unless every task carries fixed start / end. Ruby dependency; no in-browser rendering. HTML / CSV reports and MS Project export not confirmed from the page read [R that they exist] | [P] https://taskjuggler.org/tj3/manual/toc.html ; https://taskjuggler.org/tj3/manual/depends.html |
| MS Project XML (MSPDI) | Full model: all link types, lag, baselines, actuals, resources, WBS | Verbose, GUID-heavy, poor diffs; needs MS Project / ProjectLibre to view | [R] |
| CSV / Excel | Owner-editable; one row per task | No rendering or validation by itself; .xlsx is binary (no diff); links are strings needing a parser | [R] |

**Recommendation** (my judgment)
- Source of truth: one git-tracked plain-text task table (CSV or YAML, one task per row or record) holding the section (b) data model.
- Date columns are owner-only. Agents supply tasks and links from the core and the profiles, and compute checks only (CPM, float, link violations, owner over-allocation), reported as findings, never as date edits.
- Mermaid or the review-page Gantt is a derived view. An Excel export / import can be offered for the owner's editing.
- TaskJuggler fits only as an optional checker, since its purpose is to compute dates.

#### 9. Cost estimation

All sources are vendor or practitioner material: weak.

- Unit cost = BOM at the relevant quantity break (MOQ, reel / attrition overbuy) + bare PCB + assembly + test + enclosure + scrap + logistics. NRE is separate and amortised over volume. [S: https://www.elisaindustriq.com/resources/blog/product-costing-in-electronics-manufacturing ; https://resources.altium.com/p/designing-meet-target-bom-price-unit]
- NRE (stencil, setup, tooling, fixtures, programming, lab fees) dominates at low volume. [S, Altium]
- Should-cost = a bottom-up estimate independent of any supplier quote [S: https://lightsource.ai/blog/should-cost-modeling-consumer-electronics]. A quote is the supplier's price. The gap between them is the review topic.
- Target costing: allowable cost = target price − margin, allocated to subsystems as a design input. [R]
- **Cost review gate: no published standard definition found.** The DoD MRL "cost and funding" thread is the closest recognised structure [P2].
- Proposed gate checks:
  - the workbook names the BOM / design hash, the quantities, the price-source date and the currency;
  - it is stale if any bound hash differs or the price date exceeds an owner-set age;
  - every line is either quoted or marked as an estimate;
  - NRE is listed;
  - the delta to the previous estimate is explained;
  - if the owner sets a target, pass / fail against it; otherwise "no target set" is recorded as an owner decision.

#### 10. Human oversight of AI-assisted engineering

| Source | Wording | Strength for "agent proposes, human approves; author is not reviewer" |
|---|---|---|
| EU AI Act Art. 14(1) | High-risk systems designed so "that they can be effectively overseen by natural persons" | Direct analogy only. Applies to high-risk AI systems; an engineering-assistant workflow is not obviously in scope. Do not claim legal applicability. |
| Art. 14(4)(b) | "to remain aware of the possible tendency of automatically relying or over-relying on the output ... (automation bias)" | Supports real, not rubber-stamp, review |
| Art. 14(4)(d) | "to decide ... not to use the high-risk AI system or to otherwise disregard, override or reverse the output" | Supports human authority to reject |
| Art. 14(5) | Identification "separately verified and confirmed by at least two natural persons" (biometric case) | Precedent for independent verification; narrow scope |
| NIST AI RMF GOVERN 3.2 | "Policies and procedures are in place to define and differentiate roles and responsibilities for human-AI configurations and oversight of AI systems." | Strong (voluntary framework) |
| NIST AI RMF MAP 3.5 | "Processes for human oversight are defined, assessed, and documented" | Strong |
| NIST AI RMF MEASURE 1.3 | "Internal experts who did not serve as front-line developers for the system and/or independent assessors are involved in regular assessments" | Best published support for author-is-not-reviewer |
| NIST AI RMF MANAGE 2.4 | Mechanisms "to supersede, disengage, or deactivate AI systems" | Supports the stop authority |
| ISO/IEC 42001:2023 | Annex A.3.2 roles and responsibilities; the control that carries human oversight is disputed between secondary sources (A.9.x vs A.8.4) | **Weak: could not confirm** |
| ISO 9001 8.3.2 / 8.3.4; AS9102C | Responsibilities and authorities; review / verification / validation; reviewer and approver differ | Independence from the quality standards; the AS9102C point is single-source weak |

Sources: Art. 14 [P, mirror of the Official Journal text: https://artificialintelligenceact.eu/article/14/ ; the mirror states application dates 2 Dec 2027 (Annex III) and 2 Aug 2028 (Annex I), which differ from the original 2026 date — confirm on EUR-Lex]. NIST [P: https://airc.nist.gov/airmf-resources/airmf/5-sec-core/]. ISO 42001 [S: https://www.isms.online/iso-42001/annex-a-controls/a-3-internal-organization/a-3-2-ai-roles-and-responsibilities/ ; https://open-exam-prep.com/study-guides/iso-42001-foundation/annex-a-use-supply-certification/controls-a9-use].

No source found states "agent proposes, human approves" in those words for engineering work. The rule is the owner's, supported by analogy.

#### (a) Proposed lifecycle

Gates are owner decisions. Checkpoint names in brackets are VDI 2206 (third-party naming).

| Phase → gate | Purpose | Entry | Electronics | Firmware | Mechanics | Core (cost / plan / compliance) | Exit decision |
|---|---|---|---|---|---|---|---|
| P0 Concept → G0 [business model] | Decide to start; select profiles | Owner idea | – | – | – | Profile selection with recorded exclusions; first WBS; rough cost | Owner: go; profiles fixed |
| P1 Requirements → G1 [specification] | Baseline product and system requirements | G0 | Requirements allocated | Requirements allocated | Requirements allocated | Specification (owner-approved); validation plan; compliance plan (directives, standards list); target cost or "none"; dated Gantt | Specification approved; every requirement has a verification method |
| P2 Architecture → G2 [architecture] | Split into disciplines; freeze interfaces | G1 | Block diagram, key parts, power budget | Architecture, toolchain | Concept layout, process choice | Three ICDs baselined; system test plan; should-cost v1 | ICDs approved; cost reviewed |
| P3 Detailed design → G3 [implementation: design review, release to build] | Complete the design before spending | G2 | Schematic, layout, ERC / DRC, BOM, fabrication data | Detailed design, unit tests on host | 3D model, drawings, stack-up, DFM, fit check against board STEP | Cost workbook bound to BOM / design hash; DVT plan; independent review | Owner releases the order (human act) |
| P4 Build and bring-up → G4 (test readiness) | Get units; make them testable | G3, parts received | Incoming inspection / FAI, bring-up log | Programmed; hardware-revision check; integration tests on target | Part FAI; physical fit | Actual cost vs estimate; issue list | Test readiness: setups, equipment calibration, test cases cover the requirements |
| P5 Integration and verification → G5 [integration] | Prove against the specification | G4 | DVT results | HIL and system tests; release candidate | Thermal, IP pre-check, assembly | Bench pre-compliance (EMC pre-scan, safety checks); traceability matrix | All verdicts recorded; fails and `not_verified` items dispositioned by the owner |
| P6 Validation and close → G6 [transition] | Declare bench-tested | G5 | Final revision data | Released version + hash bound to hardware revision | Final drawings | Final cost; technical-file index; **external: accredited lab test (marked external step, owner decision)** | Owner declares "bench-tested and ready" or lists the gaps |

#### (b) Minimal task / schedule data model

| Field | Type | Set by |
|---|---|---|
| `id` | stable string | process |
| `wbs` | code, e.g. 3.2.1 | process |
| `parent` | id or null | process |
| `name` | string | process / profile |
| `source` | core, or profile id | process |
| `discipline` | enum | process |
| `predecessors` | list of {id, type FS / SS / FF / SF, lag} | process / profile |
| `duration_estimate` | working days | agent proposes, owner confirms |
| `resource` | owner, agent, or external:<supplier> | process |
| `planned_start`, `planned_finish` | date | **owner only** |
| `baseline_start`, `baseline_finish` | date + baseline id | owner (on baselining) |
| `actual_start`, `actual_finish` | date | recorded from evidence |
| `percent_complete` | 0–100 | derived from deliverable state |
| `total_float`, `free_float`, `critical` | computed | tool (never stored as truth) |
| `milestone` | bool | process |
| `gate` | gate id or null | process |
| `deliverables` | list of artefact ids / hashes | process |
| `status` | planned / active / done / blocked / excluded (with decision reference) | derived / owner |

Checks, reported as findings: a date violates a link; the owner is over-allocated; a task has no dates; a milestone is later than its baseline; a profile task is missing; the plan hash is not equal to the hash the gate was reviewed at.

#### (c) Checkable definition of "bench-tested and ready"

Statement for one identified unit (serial, hardware revision, firmware version + hash, mechanical revision). All of the following must hold:

1. Every requirement in the approved specification has at least one test case; coverage is 100% or the gaps are listed.
2. Every test case has a verdict of pass, fail, or `not_verified`. There are no blanks.
3. No open fail without an owner disposition. Every `not_verified` item is listed by name; it is never counted as a pass.
4. Each result is bound to sha256 hashes of the design data, the firmware binary, the test procedure and the raw data.
5. Test equipment is identified and its calibration status recorded.
6. The bring-up log and first-article records are complete for the board and the mechanical parts. The IPC-A-610 class is stated and inspection is recorded.
7. Interface tests have passed against the baselined ICD hashes.
8. The firmware release record exists and names the compatible hardware revision.
9. The cost workbook is bound to the final design hash and is not stale.
10. The bench pre-compliance results are attached. The external lab test status is stated explicitly: done, or not done.
11. The issue list is closed or each item is accepted by the owner.
12. Each stage has been reviewed by someone other than its author; the declaration is signed by the owner.

Stated limit: n = 1 demonstrates conformance of that unit, not of a production process (compare MRL 4 to 5).

#### (d) Common failure modes

- Test plans written after the design, so the tests confirm what was built instead of what was required.
- Interfaces left implicit: pin-map changes not propagated to firmware; the board outline changed after the enclosure was frozen.
- Firmware binaries not bound to a hardware revision.
- `not_verified` items silently counted as pass; bench pre-compliance reported as CE compliance.
- EVT / DVT / PVT vocabulary imported with mass-production criteria that cannot apply to one unit.
- Cost estimate not re-run after BOM changes; price breaks taken at the wrong quantity; NRE omitted.
- Schedule without owner tasks, so review queues stay invisible; external lead times missing; a tool silently recomputing owner dates.
- No baseline, so slippage is unmeasurable.
- Rubber-stamp review (automation bias); author and reviewer the same agent or context.
- Requirements or waivers edited to make a check pass.
- Profile left out with no recorded decision; profile added later without re-opening the affected gates.
- Uncalibrated or unrecorded equipment; single-sample results generalised.
- Standards cited from secondary summaries without the purchased text.

**Warnings**

- No paid standard was read in full text (VDI/VDE 2206, ISO/IEC/IEEE 15288, ISO 9001, IEC 62304, ISO/IEC/IEEE 12207, ISO 21502, ISO/IEC 42001, AS9102, IPC-A-610, IEC 60529). Clause content is from tables of contents, secondary summaries or recall. Buy or borrow the texts before the process document quotes them.
- VDI 2206 checkpoint names (business model, specification, architecture, implementation, integration, transition) come from third-party summaries. The authors' paper could not be fetched (HTTP 405), and the strand and core-task description is recall-unverified.
- NASA NPR 7123.1 Appendix G entrance and success criteria for PRR and TRR could not be read (PDF text extraction unavailable). Only the table numbers and the SWEHB summary are confirmed.
- EVT / DVT / PVT are industry convention with no standards body behind them. All sources are vendor or consultancy guides, and their published quantities and criteria describe mass production.
- ISO/IEC 42001: secondary sources contradict each other on which Annex A control covers human oversight. Do not cite a control number without the standard.
- EU AI Act Article 14 applies to high-risk AI systems. Using it for an engineering-assistant workflow is an analogy, not a legal obligation. The text was read on a mirror site, whose stated application dates (Dec 2027 / Aug 2028) should be confirmed on EUR-Lex.
- No published source was found that states 'agent proposes, human approves' for engineering work, and no standard definition of a cost review gate was found. Both are proposals supported by analogy.
- Edition drift: ISO/IEC/IEEE 12207:2017 is reported as superseded by a 2026 edition (snippet only). A revision of ISO 9001:2015 may exist (could not confirm). IPC-A-610 is reported at revision J. Confirm current editions before citing.
- Cost-estimation sources are vendor blogs (weak). The AS9102C 'reviewer and approver differ' claim rests on a single vendor source.
- TaskJuggler's HTML / CSV reports and MS Project export were not confirmed from the manual pages read. SS / FF / SF coverage is inferred from the onstart / onend keywords, which the page lists without explaining.
- KiCad support for IDX was not checked. Altium is reported to support only IDX 2.0, while the schema is at V6.0.
- Open owner decisions surfaced: (1) accredited EMC / CE lab test as a marked external step versus inside the process; (2) whether a target cost is checked at the cost gate; (3) the IPC-A-610 class; (4) which standard editions to purchase; (5) the schedule source-of-truth format (recommended: git-tracked plain-text task table with owner-only date columns, Gantt as a derived view).
- Side effect: the WebFetch tool saved a NASA PDF under the user's .claude-anthropic tool-results directory, outside the repository. No other file was created or changed.

## CE compliance profile for a small electronic product (board + firmware + enclosure), built by a non-EU contract manufacturer and sold under the owner's own name

**Access:** All sources read on 2026-11-20. No files were created or edited and no repository tools were run.

Labels used in the report:
- [P] read-primary: an official text or official page was fetched and read. WebFetch returns the page through a summarising model, so wording is paraphrase with short quotes, not a byte-exact copy.
- [S] snippet: taken from a search-result summary; the underlying page was not opened.
- [R] recall-unverified: from my own knowledge, not checked today.

Access limits:
- EUR-Lex returned empty pages for every request (EMC, RED, 2019/1020, GPSR, CRA, 2026/339). No EUR-Lex text was read directly.
- EU directives adopted before 2021 were read on legislation.gov.uk, the UK government's copy of the EU text. It may not show post-Brexit EU amendments.
- The Cyber Resilience Act articles were read on european-cyber-resilience-act.com, an unofficial mirror. Its dates match the Commission's own CRA pages, which were read directly.
- Not reachable: fcc.gov (403), ecfr.gov and federalregister.gov (redirect to an unblock page), the Commission EMC Guide PDF (404), the Commission economic-operators page (404), CRA Annex VII on the mirror (404).
- Not opened at all: GPSR text, Batteries Regulation text, Machinery Regulation text, REACH text, WEEE text, the Blue Guide, ETSI EG 203 367, and the Official Journal lists of harmonised standards. Everything about them is [S] or [R].
- Standard numbers and editions were not checked against the Official Journal; all are [R].

### CE compliance profile: research input

Read date for every source: 2026-11-20. Labels: **[P]** read-primary, **[S]** snippet, **[R]** recall-unverified. Source keys (S1...) resolve in the list at the end. This is research input, not legal advice.

#### Four findings that change the profile

1. **The RED cybersecurity delegated act is on a fixed sunset.** Delegated Regulation 2022/30 has applied since 1 August 2025 and is repealed with effect from 11 December 2027 by Delegated Regulation (EU) 2026/339 (adopted 16 Feb 2026, OJ 29 Apr 2026). The Cyber Resilience Act (CRA) takes over on that date [P: S7]. Equipment placed on the market from 1 Aug 2025 to 10 Dec 2027 stays under 2022/30 for market surveillance [S: S24].
2. **CRA reporting already applies.** Article 14 (vulnerability and incident reporting) has applied since 11 September 2026; the main obligations apply from 11 December 2027 [P: S12, S15].
3. **Machinery changes law on a single day.** Directive 2006/42/EC applies to anything placed on the market before 20 January 2027; Regulation 2023/1230 applies from 20 January 2027 (the corrigendum changed 14 to 20 January) [S: S18].
4. **An accredited lab is not a legal requirement under Module A.** The EMC Directive requires the manufacturer to perform an EMC assessment and hold test reports; it does not name a third party [P: S1]. The lab is a practical necessity for defensible radiated measurements [R]. This refines the owner's open point; it does not remove it.

#### 1. CE marking steps

| Step | Content | Label |
|---|---|---|
| Identify legislation | Every applicable act applies at once; one DoC covers all of them | [R] |
| Choose standards | Harmonised standards cited in the OJ give presumption of conformity; partial use must be stated and the gap explained | [P: S1] |
| Conformity assessment | Module A (internal production control, self-declaration) for EMC, LVD, RoHS | [P: S1, S10, S11] |
| | RED: Module A for Art. 3(1); for Art. 3(2) and 3(3) only if harmonised standards are applied in full, otherwise Annex III or IV (notified body) | [P: S8] |
| | CRA: Module A for default products; important class I needs B+C or H where standards are missing or partly applied; class II always third party | [P: S15] |
| Technical documentation | Drawn up before placing on the market; includes risk analysis | [P: S1, S10] |
| EU declaration of conformity | One per model, signed under the manufacturer's sole responsibility | [P: S1, S2] |
| Affix CE | On each unit; minimum height 5 mm | [P: S1]; height [R] |
| Retention | 10 years after placing on the market (EMC, LVD, RoHS). CRA: 10 years or the support period, whichever is longer | [P: S1, S10, S11, S15] |

**Who is the manufacturer.** The party that markets the product under its own name or trade mark carries the manufacturer's obligations, wherever it is built [P: S5, EMC Art. 11]. The owner is therefore the manufacturer; the contract manufacturer is a supplier. If the owner is established in the EU, there is no importer in the legal sense and the owner is also the Article 4 operator [R].

**Manufacturer marking.** Type, batch or serial number; name or trade mark; one postal address; instructions in the language of each member state of sale [P: S5].

**Authorised representative.** Optional, by written mandate. Design conformity and drawing up the technical documentation cannot be delegated. Minimum tasks: hold the DoC and documentation for 10 years, answer authorities, cooperate [P: S5].

**Importer.** Applies only when the manufacturer is outside the EU: verifies assessment, documentation and marking, adds its own name and address, keeps the DoC 10 years [P: S5].

**Regulation 2019/1020 Article 4.** A product under EMC, LVD, RED, RoHS, Machinery and others may be placed on the market only if an EU-established operator exists: the EU manufacturer, else importer, else mandated representative, else fulfilment service provider. Tasks: verify that DoC and documentation exist, hold them, inform and cooperate with authorities. Its name and postal address must be on the product, packaging, parcel or accompanying document [P: S6]. Applied since 16 July 2021 [R].

**GPSR 2023/988.** Applies to products placed on the market from 13 December 2024. Requires an internal risk analysis, technical documentation kept 10 years, product identification, and name, postal address and electronic address. Article 16 requires a responsible person in the EU, in the same cascade [P: S17, UK government guidance on the EU text]. For CE-marked products it acts as a safety net for risks the harmonised acts do not cover, and it sets online-offer information duties (Art. 19) [S: S27; R]. It covers consumer products, including those consumers are likely to use [R].

**In transition.** "Omnibus IV" (COM/2025/503 and 504) would make the DoC digital and add a digital contact. Trilogue was under way in mid-2026; adoption could not be confirmed [S: S23].

#### 2. Applicable legislation

| Act | Trigger | Key obligation | Typical standards [R] | Label |
|---|---|---|---|---|
| EMC 2014/30/EU | Finished apparatus for an end user that can emit or be disturbed; not radio equipment | Annex I essential requirements, Module A | EN 55032 / EN 55035; EN IEC 61000-6-1 to -6-4; EN IEC 61326-1; EN 61000-3-2, -3-3 | [P: S1, S3] |
| LVD 2014/35/EU | Rated 50-1000 V AC or 75-1500 V DC | Safety objectives, Module A, risk analysis | EN IEC 62368-1; EN 61010-1; EN 60335-1 | [P: S10]; limits [R] |
| RED 2014/53/EU | Any intentional radio transmitter or receiver, including an embedded certified module | Art. 3(1)(a) safety with no voltage floor, 3(1)(b) EMC, 3(2) spectrum. Replaces EMC and LVD for that product | EN 300 328, EN 301 893, EN 300 220; EN 301 489 series; EN 62311 / EN 62479; EN IEC 62368-1 | [P: S8, S9]; no-floor rule [R] |
| RED 2022/30 | Internet-connected radio equipment, placed 1 Aug 2025 to 10 Dec 2027 | Art. 3(3)(d), (e), (f) | EN 18031-1, -2, -3:2024, cited Jan 2025 with restrictions (the no-password option removes the presumption) | [P: S7]; [S: S24] |
| RoHS 2011/65/EU | Any electrical or electronic equipment | Ten restricted substances, Module A, CE, 10 years | EN IEC 63000 | [P: S11]; substances and standard [R] |
| REACH 1907/2006 | Any article | Art. 33: tell recipients when a Candidate List substance exceeds 0.1 % w/w; consumers answered within 45 days; SCIP notification. List stood at 253 entries after 4 Feb 2026 | none | [S: S20] |
| WEEE 2012/19/EU | Placing equipment on a national market | Registration in each member state of sale, crossed-out bin mark, reporting and financing | EN 50419 | [R] |
| Machinery 2006/42/EC, then Reg. 2023/1230 | Product is machinery, a safety component, or partly completed machinery | Partly completed machinery: declaration of incorporation and assembly instructions (Reg. Art. 11, 22, Annex XI), no CE under that act | EN ISO 12100, EN ISO 13849-1, EN 61800-5-2, EN 60204-1 | [S: S18] |
| Batteries Reg. 2023/1542 | Product contains or ships with a battery | Applied from 18 Feb 2024; removable by the end user from 18 Feb 2027; due diligence postponed to 18 Aug 2027 | EN 62133-2 | [S: S19] |
| CRA 2024/2847 | Product with digital elements and a data connection | See below | Horizontal and product standards, first deliverables planned Q3 2026 | [P: S12, S13, S15] |

**RoHS exemptions.** Renewed by Delegated Directives 2025/1802, 2025/2363 and 2025/2364. Entry 6(c) reported to expire 30 June 2027 and 7(c)-II on 31 Dec 2027. Sources conflict on 7(a) (31 Dec 2026 or 31 Dec 2027). **Could not confirm** [S: S22].

**Machinery, motion-control boards.** Whether a bare motion-control board is partly completed machinery or a safety component was **not found**. Working assumption [R]: a board without a motor is an electrical component under EMC and LVD; a complete drive system may be partly completed machinery; a board performing a safety function (for example safe torque off) sold separately is a safety component with full CE obligations. A consolidated text cites an amendment by Regulation (EU) 2026/1744; details not found [S: S18].

**Batteries.** The CE-marking date of 18 August 2024 for batteries **could not be confirmed** [S: S19].

**CRA, read from the mirror and the Commission pages.**
- Dates: in force 10 Dec 2024; notified-body chapter from 11 June 2026; Article 14 from 11 Sept 2026; everything else from 11 Dec 2027 [P: S12, S13, S15].
- Annex I Part II asks the manufacturer to identify and document components and vulnerabilities, "including by drawing up a software bill of materials in a commonly used and machine-readable format covering at the very least the top-level dependencies"; fix vulnerabilities without delay; test regularly; disclose fixed vulnerabilities; run a coordinated disclosure policy and a contact address; distribute updates securely and free of charge [P: S15].
- Article 13: documented cybersecurity risk assessment in the technical documentation; due diligence on third-party and open-source components; support period of at least five years unless expected use is shorter, with its end date stated at purchase; each update kept available 10 years; single point of contact; SBOM given to authorities on request, not published [P: S15].
- Guidance was published 27 July 2026 with 67 examples and attention to microenterprises [P: S14]. Classification follows the core function of the whole product, not of an embedded component [S: S14].
- Reporting deadlines (24 h, 72 h, 14 days) and the treatment of products placed before December 2027 were not read today [R].

#### 3. Finished product versus module

- EMC defines apparatus as a finished appliance "intended for the end-user". Components and sub-assemblies count as apparatus only when intended for incorporation **by the end user** [P: S3].
- A board sold only to manufacturers who build it into their own product is therefore generally outside the EMC Directive, and the integrator carries conformity of the final product [S: S25]. A board sold openly (web shop, hobbyists) is apparatus and needs the full procedure [R].
- Apparatus for one specific fixed installation, not otherwise sold, is exempt from the procedure but must ship with documentation naming the installation, its EMC characteristics and the precautions for incorporation [P: S4].
- A radio module is radio equipment in its own right. The integrator becomes manufacturer of the combined product; ETSI EG 203 367 describes when module results can be reused [S: S26].

**What a module seller still owes and hands over.** RoHS and REACH Art. 33 status; a statement of which acts were applied and which were not; the EMC test configuration and results as information; installation conditions (enclosure, cable lengths, filtering, grounding, supply); firmware version and SBOM; safety ratings and insulation limits; a declaration of incorporation if the machinery act applies [R, built on S3, S4].

#### 4. Contents of the technical documentation and the DoC

**Technical documentation (EMC Annex II, LVD Annex III)** [P: S1, S10]:
1. General description.
2. Conceptual design and manufacturing drawings and schemes of components, sub-assemblies, circuits.
3. Descriptions needed to understand them and the operation.
4. List of harmonised standards applied in full or in part; where not applied, the solutions adopted; for partial use, which parts.
5. Results of design calculations and examinations.
6. Test reports.
7. An analysis and assessment of risks.

**RED Annex V adds** [P: S9]: photos of external features, marking and internal layout; the software and firmware versions affecting compliance; user and installation information; a copy of the DoC; the EU-type certificate where used; the statement that the equipment can be operated in at least one member state.

**CRA adds**: the cybersecurity risk assessment, the SBOM, vulnerability-handling processes and support-period reasoning [P: S15 Art. 13; Annex VII itself not read].

**DoC (EMC Annex IV)** [P: S2]:
1. Apparatus model or product (type, batch or serial number).
2. Name and address of the manufacturer or authorised representative.
3. The sole-responsibility statement.
4. Object of the declaration, allowing traceability.
5. Statement of conformity with the named Union legislation.
6. Harmonised standards or other specifications, each with its date.
7. Notified body, intervention and certificate, where applicable.
8. Additional information; signature, place, date, name and function.

RED also requires the DoC, or a simplified one with a web address, to accompany each unit [R].

#### 5. Test path for a one-person company

Technique details in this section are [R] unless marked.

| Bench pre-compliance | Purpose and limit |
|---|---|
| Conducted emissions: LISN plus spectrum analyser or SDR | Close to lab results when the ground plane and layout follow CISPR 16; SDR detectors are indicative only |
| Near-field probes | Locate sources, compare before and after a change; give no field-strength value |
| Radiated emissions: antenna or TEM cell | Relative only; ambient noise and site error are too large for a pass decision |
| ESD gun (EN 61000-4-2) | Realistic on a bench with a coupling plane |
| EFT/burst and surge generators (EN 61000-4-4, -4-5) | Realistic if the generator is calibrated |
| Bulk current injection (toward EN 61000-4-6) | Indicative |
| Safety: clearance and creepage review, earth bond, hi-pot, temperature rise | Review plus simple tests |
| RoHS and REACH | Supplier declarations per BOM line under EN IEC 63000 |

**Needs a lab in practice:** radiated emissions to limits (semi-anechoic chamber or open-area site), radiated immunity (EN 61000-4-3), RF spectrum tests under RED Art. 3(2), RF exposure where required. Accreditation (ISO/IEC 17025) is not required by Module A [P: S1] but is the usual evidence standard [R]. A notified body is required only in the cases in section 1.

**Changes that reopen a test report** [R, anchored on S1 point 4 and S5 Art. 11]: board layout or stack-up; clock, switching frequency or edge rates; power-supply topology or filter parts; firmware that changes clocking, I/O activity, radio parameters or the operating modes tested; enclosure material, seams, apertures or coating; connectors, cable types or lengths; antenna or radio module; substitute parts in the EMC or safety path; contract-manufacturer substitutions; a new edition of a harmonised standard. A change of battery or power adapter reopens safety.

**Proposed handling of the owner's open point.** Bench pre-compliance is an internal gate whose results are recorded as indicative. The lab test is a marked external step with its own task, date and report bound to the sha256 of the tested hardware, firmware and enclosure revisions. Whether it is mandatory for every project is an owner decision. Without it, EMC conformity is reported `not_verified`.

#### 6. UKCA and FCC as future profiles

- **UKCA.** Great Britain accepts either UKCA or CE for EMC, electrical safety, radio, machinery and RoHS; legislation in force since 1 Oct 2024. Northern Ireland requires CE (or CE plus UKNI) [P: S16]. The page gives no end date and does not use the word "indefinite" [P: S16]. A UK-established importer's details and a UK-specific declaration are needed for UKCA [R].
- **FCC Part 15.** No immunity requirement; emissions only, measured to ANSI C63.4 [R]. Unintentional radiators use Supplier's Declaration of Conformity with a responsible party located in the US; most intentional radiators need Certification through a certification body, an FCC ID and an FCC-recognised accredited lab [S: S21]. Rules published 7 Aug 2025 bar labs owned 10 % or more by a "prohibited entity"; 23 labs had lost or been denied recognition by mid-2026, and a further proposal targets labs in countries without a reciprocal agreement [S: S21]. This matters when choosing a lab near the contract manufacturer. Effective date and the effect on SDoC testing: **not found**.

#### (a) CE-profile requirements

Verification methods: R = review of design, A = analysis, I = inspection, T = test.

| ID | Statement | Trigger condition | Method | Evidence document |
|---|---|---|---|---|
| CE-001 | Each applicable and each excluded act is recorded with a reason | always | A | Legislation applicability record |
| CE-002 | The legal manufacturer and the EU Article 4 / GPSR responsible person are named | always | I | Economic-operator record |
| CE-003 | Each standard is listed with edition and date, full or partial use, and OJ citation status | always | A | Standards list |
| CE-004 | The conformity assessment module per act is stated and justified | always | A | Conformity route record |
| CE-005 | A risk analysis covers safety and EMC phenomena | always | A | Risk analysis |
| CE-006 | Emissions meet the selected standard in every representative configuration | EMC or RED | T | Test report; pre-compliance record |
| CE-007 | Immunity meets the selected standard and performance criteria | EMC or RED | T | Test report |
| CE-008 | Electrical safety meets the selected standard | LVD range, or any radio product | R, T | Safety report |
| CE-009 | Radio spectrum and RF exposure requirements are met | radio present | T | Radio test report; module integration assessment |
| CE-010 | Art. 3(3)(d), (e), (f) are met | internet-connected radio, placed before 11 Dec 2027 | A, T | EN 18031 assessment |
| CE-011 | Every BOM line has RoHS evidence and each exemption used has its expiry date | always | A, I | Material declarations |
| CE-012 | Candidate List substances above 0.1 % are identified and communicated | always | A | Art. 33 statement; SCIP reference |
| CE-013 | WEEE registration and marking exist per country of sale | sold to end users | I | Registration record; marking artwork |
| CE-014 | The battery is compliant and removable by the end user | battery present; removability from 18 Feb 2027 | R, I | Battery compliance record |
| CE-015 | Machinery classification is decided; incorporation documents exist | built into machines | A | Classification record; declaration of incorporation |
| CE-016 | A cybersecurity risk assessment and product class exist | digital elements; mandatory from 11 Dec 2027 | A | CRA risk assessment |
| CE-017 | A machine-readable SBOM is bound to the firmware hash | as CE-016 | I | SBOM |
| CE-018 | Vulnerability handling, contact point, update mechanism and support period are defined | as CE-016; reporting since 11 Sept 2026 | R, I | Vulnerability-handling procedure |
| CE-019 | The technical documentation is complete against the annexes | always | I | Documentation index with sha256 per item |
| CE-020 | The DoC contains all required items and all acts | always | I | Signed DoC |
| CE-021 | CE mark, identification, name, address and electronic address are on the product | always | I | Label drawing; photo |
| CE-022 | Instructions and safety information exist in each sales language | always | I | User documentation |
| CE-023 | Every test report names the hardware, firmware and enclosure revision tested | always | I | Report-to-revision binding |
| CE-024 | Any change after testing is assessed for re-test | change after CE-006 to CE-010 | A | Change impact record |
| CE-025 | Integration conditions and limits are handed to the integrator | module profile | I | Integration manual |
| CE-026 | Retention and post-release duties are assigned to a named person | always | I | Obligations register |

#### (b) Deliverables per lifecycle stage

| Stage | CE-profile deliverables |
|---|---|
| Specification | Applicability record; markets and languages; finished product or module decision; economic-operator record; intended use and environment; CRA class; support-period decision |
| Architecture | Standards list; conformity route; risk analysis v1; EMC and safety design constraints as interface requirements between board, firmware and enclosure; radio module choice |
| Design | Design review against constraints; material-declaration collection plan; label and marking design; SBOM v1; cybersecurity risk assessment |
| Prototype | Bench pre-compliance record; safety inspection; test plan with configurations, modes and performance criteria |
| Verification on the bench | Final pre-compliance results; RoHS and REACH file; updated risk analysis; draft technical documentation and DoC |
| External lab (marked external step) | Lab reports bound to revisions; notified-body certificate where required |
| Release (human act) | Signed DoC; frozen documentation index; label and manual; integration manual for a module; obligations register for retention, WEEE, CRA reporting and support |

The process ends at the test bench, but legal duties continue for 10 years or longer. The obligations register is where that hand-over is recorded.

#### (c) Common mistakes

1. Treating the contract manufacturer's or a module's certificate as the product's conformity.
2. Assuming a pre-certified radio module makes the host product compliant without assessment.
3. Signing a DoC that omits an act (RoHS and RED are the usual gaps) or cites standards without dates.
4. Testing one configuration and shipping another: different cable, power supply, firmware or enclosure.
5. Not re-assessing after a part substitution by the contract manufacturer.
6. Applying EMC and LVD to a radio product; RED replaces both.
7. Assuming a product below 50 V has no safety obligation; GPSR or RED Art. 3(1)(a) still applies.
8. Calling a board a "component" to avoid EMC while selling it openly to end users.
9. Missing address, identification or a language version on the product.
10. Treating bench pre-compliance as a pass.
11. Forgetting national WEEE and battery registration, which have no EU-wide one-stop shop.
12. Designing to RED 2022/30 alone when the product will still be sold after 11 December 2027.
13. No SBOM or vulnerability contact although CRA reporting already applies.
14. Standards lists that go stale when a new edition is cited.

#### Owner decisions to record

1. Is the accredited lab test mandatory per project, or selectable with EMC reported `not_verified`?
2. Who is the EU responsible person, and is the owner EU-established?
3. Is a board-only product sold to end users (apparatus) or only to integrators (module)?
4. Which member states and languages?
5. What support period is declared under the CRA, and who handles vulnerability reports?
6. Who holds the 10-year retention and the post-release duties that fall outside the process end point?

#### Sources

- S1 EMC Annex II: https://www.legislation.gov.uk/eudr/2014/30/annex/II
- S2 EMC Annex IV: https://www.legislation.gov.uk/eudr/2014/30/annex/IV
- S3 EMC Art. 3: https://www.legislation.gov.uk/eudr/2014/30/article/3
- S4 EMC Art. 19: https://www.legislation.gov.uk/eudr/2014/30/article/19
- S5 EMC Chapter 2 (Art. 7-12): https://www.legislation.gov.uk/eudr/2014/30/chapter/2
- S6 Reg. 2019/1020 Art. 4: https://www.legislation.gov.uk/eur/2019/1020/article/4
- S7 Commission RED page: https://single-market-economy.ec.europa.eu/sectors/electrical-and-electronic-engineering-industries-eei/radio-equipment-directive-red_en
- S8 RED Art. 17: https://www.legislation.gov.uk/eudr/2014/53/article/17
- S9 RED Annex V: https://www.legislation.gov.uk/eudr/2014/53/annex/V
- S10 LVD Annex III: https://www.legislation.gov.uk/eudr/2014/35/annex/III
- S11 RoHS Art. 7: https://www.legislation.gov.uk/eudr/2011/65/article/7
- S12 Commission CRA page: https://digital-strategy.ec.europa.eu/en/policies/cyber-resilience-act
- S13 CRA implementation timeline: https://digital-strategy.ec.europa.eu/en/factpages/cyber-resilience-act-implementation
- S14 CRA guidance: https://digital-strategy.ec.europa.eu/en/library/commission-publishes-new-guidance-support-timely-cyber-resilience-act-implementation ; summary [S] https://www.orrick.com/fr-FR/Insights/2026/09/EU-Cyber-Resilience-Act-New-Guidance-Clarifies-Scope-Reporting
- S15 CRA text, unofficial mirror: https://www.european-cyber-resilience-act.com/Cyber_Resilience_Act_Article_71.html ; .../Cyber_Resilience_Act_Annex_1.html ; .../Cyber_Resilience_Act_Article_13.html ; .../Cyber_Resilience_Act_Article_32.html
- S16 UK marking by sector (published 31 Mar 2026): https://www.gov.uk/government/publications/product-regulations-by-sector-and-current-approaches-to-product-marking-ukca-and-ce-regimes/product-regulations-by-sector-and-current-approaches-to-product-marking-ukca-and-ce-regimes
- S17 UK guidance on EU GPSR: https://www.gov.uk/government/publications/general-product-safety-regulations-northern-ireland/eu-regulation-2023988-on-general-product-safety-detailed-guidance
- S18 Machinery [S]: https://osha.europa.eu/en/legislation/directive/regulation-20231230eu-machinery ; https://eur-lex.europa.eu/eli/reg/2023/1230/corrigendum/2023-07-04/oj/eng ; https://eur-lex.europa.eu/EN/legal-content/summary/machinery-safety-requirements.html
- S19 Batteries [S]: https://cms.law/en/svk/legal-updates/eu-sustainable-batteries-regulation-where-are-we-now ; https://www.algoodbody.com/insights-publications/batteries-due-diligence-a-two-year-pause-and-reduced-scope
- S20 Candidate List [S]: https://www.sgs.com/en/news/2026/02/safeguards-02126-echa-expands-candidate-list-to-253-svhcs
- S21 FCC [S]: https://www.ecfr.gov/current/title-47/chapter-I/subchapter-A/part-15/subpart-B/section-15.101 ; https://www.federalregister.gov/documents/2025/08/07/2025-14970/promoting-the-integrity-and-security-of-telecommunications-certification-bodies-measurement ; https://broadbandbreakfast.com/fcc-removes-chinese-lab-from-device-testing-program-over-state-owned-stake/
- S22 RoHS exemptions [S]: https://www.sgs.com/en-hk/news/2025/12/exemptions-of-rohs-directive-updated ; https://www.tuvsud.com/en/knowledge-hub/technical-updates/consumer-products-and-retail-essentials/eu-comprehensive-updates-to-lead-exemptions-under-rohs-directive
- S23 Omnibus IV [S]: https://oeil.europarl.europa.eu/oeil/en/document-summary?id=1888119
- S24 RED 2022/30 repeal and EN 18031 [S]: https://eur-lex.europa.eu/eli/reg_del/2026/339/oj/eng ; https://eur-lex.europa.eu/eli/dec_impl/2025/138/oj/eng
- S25 EMC components [S]: https://www.conformance.co.uk/ce-legislation-information/electromagnetic-compatibility-emc-directive
- S26 Radio module integration [S]: https://www.microchip.com/red
- S27 GPSR summary [S]: https://eur-lex.europa.eu/EN/legal-content/summary/general-product-safety-regulation-2023.html

**Warnings**

- EUR-Lex returned empty pages for every request. EU directives were read on legislation.gov.uk (UK government copy, may lack post-Brexit EU amendments) and the Cyber Resilience Act on an unofficial mirror; re-check against the Official Journal before relying on article wording.
- WebFetch returns pages through a summarising model, so every [P] fact is paraphrase with short quotes, not a byte-exact reading.
- RED Delegated Regulation 2022/30 is repealed with effect from 11 December 2027 by Delegated Regulation (EU) 2026/339; a profile built on 2022/30 alone expires on that date. The repeal was confirmed on the Commission RED page, not in the OJ text.
- CRA Article 14 reporting has applied since 11 September 2026. The 24 h / 72 h / 14 day deadlines and the treatment of products placed on the market before 11 December 2027 were not read today.
- Machinery: Directive 2006/42/EC until 19 January 2027, Regulation 2023/1230 from 20 January 2027, known from search snippets only. Whether a bare motion-control board is partly completed machinery or a safety component was not found; the classification in the report is recall.
- An amendment of the Machinery Regulation by Regulation (EU) 2026/1744 appeared in one snippet; its content was not found.
- RoHS exemption 7(a) expiry is reported as both 31 December 2026 and 31 December 2027; could not confirm which.
- Batteries Regulation: the 18 August 2024 CE-marking date could not be confirmed; all battery dates are from law-firm snippets.
- GPSR, REACH, WEEE, the Blue Guide and ETSI EG 203 367 were not opened; GPSR facts come from UK government guidance on the EU text, the rest from snippets or recall.
- All harmonised standard numbers and editions are recall and were not checked against the Official Journal citation lists.
- Omnibus IV (digital declaration of conformity, digital contact) was in trilogue in mid-2026; adoption could not be confirmed.
- The UK page read today says UKCA or CE is accepted in Great Britain but does not state that recognition is indefinite for EMC, electrical, radio, machinery or RoHS.
- FCC pages were unreachable (403 and redirects); FCC content is from snippets. The effective date of the 2025 test-lab rules and their effect on SDoC testing were not found.
- The whole of section 5 (bench techniques and which changes reopen a test report) is engineering recall, not sourced today.
- Module A does not legally require an accredited lab; this refines the owner's open point and should be decided by the owner, not assumed.
- CE duties (10-year retention, CRA support period and reporting, WEEE reporting) continue beyond the process end point at the test bench; the report proposes an obligations register and lists this as an owner decision.
- This is research input, not legal advice.

## Generic manufacturer profile for PCB fabrication and assembly; JLCPCB as first instance (from JLCPCB's own published pages)

**Access:** All pages read on 2026-11-20. Read-only: no files created or edited, nothing run from any checkout.

Labels used: [P] = read-primary (page fetched with WebFetch; note that WebFetch returns a machine-summarised extraction of the page, not raw HTML, so each [P] number is one automated read, not a human check). [S] = search-result snippet only. [R] = recall-unverified.

Pages that could not be read:
- jlcpcb.com/help/article/how-to-remove-order-number-from-your-pcb (both spellings, and the api. mirror): HTTP 404. Snippet only.
- jlcpcb.com/help/article/Certifications: HTTP 429. Replaced by jlcpcb.com/certifications [P].
- aisler.net design-rules help page: 301 redirect to community.aisler.net; Aisler's per-stackup rule values were not read.
- The JLCPCB quote form (cart.jlcpcb.com/quote) is a dynamic page and was not read. Everything that lives only there is unconfirmed: IPC class selector, report add-ons, electrical-test options, via-covering option names, EU shipping methods and prices.
- The sample files Sample-BOM_JLCSMT.xlsx and Sample-CPL_JLCSMT.xlsx were not opened; exact header strings are from the help text, not from the files.
- PCBWay's capability tables and Eurocircuits' class tables were not read; only the pages cited.

### Manufacturer profile research: JLCPCB as first instance

Read date for every source: 2026-11-20. Labels: **[P]** read-primary (automated page read), **[S]** snippet, **[R]** recall-unverified. Short source keys are resolved in the source table at the end.

#### 1. Fabrication capabilities (source: CAP, all [P])

| Item | Published value |
|---|---|
| Layers | 1-32; controlled impedance on 4-32 |
| Materials | FR-4, Rogers/PTFE, aluminium core, copper core; HDI 1/2/3 step |
| Thickness | 0.4-4.5 mm in the table (the same page's FAQ says 0.4-3.2 mm: conflict); standard 0.4/0.6/0.8/1.0/1.2/1.6/2.0 mm; 2.5 mm and above only for 12+ layers |
| Thickness tolerance | +/-10 % at >=1.0 mm; +/-0.1 mm below 1.0 mm |
| Copper | outer 1/2 oz (multilayer), 1/2/2.5/3.5/4.5 oz (2-layer); inner 0.5/1/2 oz, default 0.5 oz |
| Board size | min 3 x 3 mm (10 x 10 mm with castellated/plated edges); max 670 x 600 mm 2-layer (page also says 1020 x 600: conflict), 663 x 593 mm 4-layer, 656 x 586 mm 6+ |
| Outline tolerance | routed +/-0.2 mm regular, +/-0.1 mm precision; V-cut +/-0.4 mm |
| Impedance tolerance | +/-10 % (FAQ on same page: +/-5 % on special request) |
| Track width tolerance | +/-20 % |

**Min track / space**

| Copper | 1-2 layer | Multilayer |
|---|---|---|
| 1 oz | 0.10 / 0.10 mm | 0.09 / 0.09 mm (3 mil in BGA fan-out) |
| 2 oz | 0.16 / 0.16 mm | 0.15 / 0.15 mm |
| 2.5 oz | 0.20 / 0.20 mm | not offered |
| 3.5 oz | 0.25 / 0.25 mm | not offered |
| 4.5 oz | 0.30 / 0.30 mm | not offered |

**Drill, via, ring**

| Item | Value |
|---|---|
| Drill range | 0.15-6.3 mm (2+ layers); 0.3-6.3 mm (1 layer); 0.1 mm only at thickness <=1 mm with ENIG/OSP, higher cost |
| Min via hole / pad | 0.15 / 0.25 mm; preferred min hole 0.2 mm; pad at least 0.1 mm larger than hole (0.15 mm preferred) |
| PTH annular ring | 2-layer 1 oz: 0.25 mm recommended, 0.18 mm absolute; multilayer 1 oz: 0.20 recommended, 0.15 absolute; 2 oz: 0.254 mm |
| NPTH | min hole 0.50 mm; ring around NPTH pad >=0.45 mm |
| Hole tolerance | PTH +0.13/-0.08 mm; press-fit +/-0.05 mm; position +/-0.075 mm |
| Slots | plated min 0.5 mm (2-layer), 0.35 mm (multilayer), length >=2x width; non-plated min 1.0 mm |
| Hole-to-hole | via 0.2 mm; pad holes 0.45 mm |
| Hole-to-copper | via to track 0.2 mm; PTH to track 0.28 mm (0.35 recommended); NPTH to track 0.2 mm; inner layer via 0.2 mm, PTH 0.3 mm |
| Copper to board edge | routed >=0.2 mm; V-cut >=0.4 mm |
| Castellation | hole >=0.5 mm, hole to edge >=1 mm, board >=10 x 10 mm, thickness >=0.6 mm |

**Mask, silkscreen, finish, vias**

| Item | Value |
|---|---|
| Solder-mask bridge | 0.10 mm (1 oz; green/red/yellow/blue/purple), 0.13 mm (black/white), 0.20 mm (2 oz) |
| Mask expansion | 1:1 in data |
| Silkscreen | line >=0.15 mm, text height >=1.0 mm, pad to silk 0.15 mm |
| Finishes | HASL leaded / lead-free, ENIG, OSP. HASL not for <=0.4 mm boards or FR-4 with 6+ layers; ENIG required for 0.2-0.25 mm BGA pads, 0.1 mm vias, plated edges |
| Plugged via (mask) | max hole 0.5 mm |
| Filled and capped via (via-in-pad) | hole 0.15-0.55 mm; stated as default for 6+ layers |
| Backdrill / blind slot | available; 4-32 layers, thickness >=0.8 mm |

**Controlled impedance** (IMP [P]): named stackups in two families, JLC04161H-xxxx (4-layer; e.g. -7628, -3313, -1080, -2116 and lettered variants) and JLC06161H-xxxx (6-layer). 4-layer at 0.8/1.0/1.2/1.6/2.0 mm; 6-layer at 1.2/1.6/2.0 mm. Published Er: 7628 = 4.4, 3313 = 4.1, 1080 = 3.91, 2116 = 4.16, core = 4.6, mask = 3.8. The page says boards "will be strictly produced in accordance with the following stackup". An online impedance calculator exists (microstrip, coplanar, edge-coupled differential, dual coplanar differential [S]). Fee: not stated. Whether an impedance test report or coupon is supplied: could not confirm. For flex, JLCPCB states it offers no impedance testing and about +/-20 % [S].

**Panelisation** (CAP [P]): V-cut panel 70 x 70 to 475 x 475 mm, cut spacing >=2 mm; mouse bites 0.5-0.8 mm holes, board spacing 1.6 or 2 mm; tooling edge >=3 mm, 5 mm for SMT; SMT tooling holes 2 mm; fiducial 1 mm.

#### 2. Assembly (PCBA [P] unless noted)

| Item | Economic | Standard |
|---|---|---|
| Sides | single | single and double |
| Layers | 2, 4, 6 | 1-32 |
| Thickness | 0.8-1.6 mm | no limit |
| Quantity | 2-50 | 2-80000 |
| Board size | 10 x 10 to 470 x 500 mm | 70 x 70 to 460 x 500 mm |
| Panel size | up to 250 x 250 mm | up to 250 x 250 mm |
| Panel type | mouse bites only | mouse bites or V-cut |
| Stackup | standard only | all |
| Castellation / edge plating / gold fingers | no | yes |
| Edge rails and fiducials | not necessary | necessary |
| Min passive | 0402 | 01005 |
| Min IC pitch | 0.4 mm | 0.35 mm |
| Min BGA pitch | 0.5 mm | 0.3 mm |
| SPI | no | yes |
| AOI, visual | yes | yes |
| X-ray | BGA-type parts | BGA-type parts |
| Build time | 1-3 days | >=4 days |

Economic also restricts finish and colour by thickness (table on the page). The reflow figures as extracted (Economic 255 +/-5 C, Standard 240 +/-5 C) look odd; treat as unconfirmed.

**Fees** (PRICE [P]; page warns of exchange-rate drift; the assembly FAQ still shows rounded older figures $8.00 / $1.50 / $3):

| Fee | Economic | Standard |
|---|---|---|
| Setup | $8.18 | $25.56 single / $51.12 double side |
| Stencil | $1.53 | $8.21 / $16.42 |
| SMT joint | $0.0016 | $0.0016, lower above 50000 joints |
| Feeder loading | $3.07 per Extended part; Basic none | $1.53 per part, Basic and Extended |
| Hand-solder labour | $3.58 per order | $3.58 per order |
| Manual joint | $0.0164 | same |
| Confirm parts placement | $0.45 | $0.45 |
| X-ray per component | from $1.64 (1-10 pcs) | same |

- **Part classes** (FAQ [P]): Basic; Extended; Preferred Extended (exempt from the feeder fee under Economic only). Library counts on the FAQ page are inconsistent with each other and not used.
- **Sourcing**: own parts library; pre-order into a private "My Parts Lib" (prepaid, final price confirmed within 48 h, 1 h payment window, parts cannot be picked up) (PRE [P]); global sourcing (FAQ [P]); consigned parts, with overseas consignment fee $70 per 50 part numbers + $15, customer bears all duties, consigned parts not tested, loose parts carry handling fees (CONS [P]). LCSC as a separate catalogue: stated only as a link; relationship details could not be confirmed.
- **Only confirmed parts are placed**; unconfirmed BOM lines are silently left unpopulated; unused attrition parts are discarded; a minimum-quantity charge applies (FAQ2 [P]).
- **JLCPCB assembles only boards it fabricated** (FAQ [P]).
- **Through-hole**: wave soldering, +1 day; hand-solder labour plus per-joint fee (FAQ [P]).
- **Rails / fiducials** (RAIL [P]): rails >=5 mm (capabilities page says >=3 mm, 5 mm for SMT), delivered attached, removal costs extra; fiducial 1 mm copper, 2 mm mask opening, 3-4 pieces, >=3.35 mm from edge (capabilities page says 3.85 mm: conflict). Tooling holes 1.152 mm NPTH [S]; if the customer's rails/holes are missing or wrong, JLCPCB adds or changes them by default [S].
- **Rotation / polarity** (FAQ2 [P]): zero orientation is the tape-and-reel orientation, not the CAD library's; if silkscreen and CPL conflict, placement follows the silkscreen; without usable marks JLCPCB asks by email and the order clock stops. Engineers review rotation against the silkscreen. A paid "Confirm parts placement" step ($0.45) exists (PRICE [P]); its exact workflow could not be confirmed from a help page.
- **Lead time** (LEAD [P]): over 90 % of orders finish SMT within 24-48 h after the PCB is done; an order in "Pending" stops until the customer answers; triggers are unclear polarity, footprint mismatch, clearance risk, extra payment.

#### 3. File formats

| Item | Finding |
|---|---|
| Gerber | KiCad guide (GERB [P]): Protel filename extensions preferred; layers F/B Cu, Paste, Silkscreen, Mask, Edge.Cuts, inner layers; tent vias; subtract mask from silk. RS-274X accepted, Gerber X2 said to be unsupported in one help article and described favourably in a blog [S]: X2 status unconfirmed |
| Drill | Excellon-style from KiCad: millimetres, decimal format, absolute origin, alternate oval-hole mode; drill map recommended (GERB [P]). PTH/NPTH merged or separate: not stated |
| Archive | zip (rar also mentioned on a blog [S]) |
| BOM | .csv/.xls/.xlsx; fields Comment, Designator, Footprint (BOM [P]); part-number column "JLCPCB Part #" / "LCSC Part #", value form Cxxxx [S]. Designators are upper-cased, so case must not distinguish parts |
| CPL | .csv/.xls/.xlsx; Designator, Mid X, Mid Y, Layer (Top/Bottom), Rotation; mm; positive rotation counter-clockwise (CPL [P]). Origin: not specified on the page |
| ODB++ / IPC-2581 | No help article confirms either as an order upload. ODB++ is requested only for a flying-probe-related special service (PERS [P]). Treat both as not accepted |

#### 4. Quality and compliance evidence

- **Certificates listed** (CERT [P]): UL E479892, ISO 9001:2015, IATF 16949:2016, ISO 13485:2016, ISO 14001:2015, REACH SVHC (247 substances) compliance, RoHS Certificate of Conformity and RoHS 2.0 test report, ISO/IEC 27001:2022, 27701:2019, AEO. Scope (which site, which product line) is not stated on the page; the PDFs were not opened.
- **IPC class**: could not confirm. A JLCPCB blog discusses IPC-6012 classes generally [S]; a help-centre customer question asking whether rigid boards follow IPC-6012 Class 2 has no staff answer (IPCQ [P]). No order option for Class 3 was found.
- **Electrical test**: flying probe; free full test for orders up to 50 pcs and no charge under 8000 test points [S]. Not read on a primary page.
- **Impedance report, microsection report, CoC per order**: not found.
- **Board marking** (MARK [P], updated 2026-05-22): no mark is added by default; the order-number mark is "not available since May 2026"; do not add the old JLCJLCJLCJLC placeholder; optional free 2D barcode / serial number with a specified position. An older help article still describes the order number and placeholder [S]. Rule for the profile: the marking choice is an explicit order field, verified on the first article.
- Declarations are manufacturer-level, not product-level: they support, but do not replace, the owner's own RoHS/REACH file for CE.

#### 5. MOQ, lead time, EU shipping

- **MOQ**: PCBA 2 pcs (PCBA [P]). Bare PCB: smallest tier 5 pcs; no stated minimum (TIME [P]).
- **Build time** (TIME [P], updated 2026-11-10; <=100 x 100 mm, FR4 1.6 mm HASL green): 1/2 layer 24 h (5 pcs); 4 layer 2-5 days; 6 layer 6-7 days. 6-32 layer notice from August 2026 [S].
- **EU** (EUFAQ [P], VAT [P] updated 2026-11-16): VAT collected at checkout under IOSS for B2C orders up to $170; since 2026-07-01 a EUR 3 temporary duty per HS code on B2C parcels up to EUR 150; all B2B parcels go through formal customs clearance at normal tariff; from 2026-11-01 a EUR 2 handling fee per declaration line; carrier disbursement fees (Germany examples 2-3 %, min about EUR 15). DDP: JLCPCB pre-collects everything. A B2B buyer must give a VAT number. Carrier transit times and prices: not confirmed.
- For a product that is sold, the owner is the importer of the boards: a business purchase, formal clearance, import VAT. This is an owner/accountant decision, not an agent's.

#### 6. Ordering steps and unavoidable human acts

| Step | Who | Source |
|---|---|---|
| Upload Gerbers, choose options, read quote | human approves the options and price | ORDER [P] |
| Upload BOM + CPL, match parts | human confirms each part; an unconfirmed part is not placed | FAQ2 [P] |
| Review placement preview / pay for placement confirmation | human | PRICE [P], workflow unconfirmed |
| Pre-order or consign missing parts | human pays; price finalised within 48 h | PRE [P] |
| Choose "Review before payment" or "Pay directly" | human; payment is a human act | ORDER [P] |
| Engineering audit; failed audit is cancelled | manufacturer; result by email | ORDER [P] |
| Engineering / production queries; order paused until answered | human answers; an agent may draft, never send | LEAD [P] |
| Shipping method, customs declaration, VAT number | human | EUFAQ [P] |

No published ordering API was confirmed.

#### 7. Open tooling for KiCad (reference only; values in them are not verified against section 1)

| Tool | What it encodes | Label |
|---|---|---|
| Bouni/kicad-jlcpcb-tools (MIT, KiCad 7-10) | Gerber/drill/BOM/CPL export, parts-library search, LCSC number assignment, rotation corrections | [P] |
| bennymeg/Fabrication-Toolkit (Apache-2.0) | Gerber archive, BOM, CPL, IPC netlist; fields "LCSC Part #", "FT Rotation Offset", "FT Position Offset", "FT Origin", "FT Layer Override" | [P] |
| matthewlai/JLCKicadTools | original rotation-correction table | [S] |
| KiBot | position-file rotation database and JLCPCB-style outputs | [S] |
| labtroll/KiCad-DesignRules, Cimos/kicad-druid | JLCPCB .kicad_dru custom rules | [S] |
| JLCPCB/JLCPCB-SMT-Assembly-Components-orientation-fix | vendor's own rotation guidance | [S] |

#### 8. What other manufacturers do differently

| Aspect | JLCPCB | Eurocircuits | PCBWay | Aisler |
|---|---|---|---|---|
| Input | Gerber + Excellon zip | native KiCad/Eagle preferred; Gerber X3/X2, ODB++ (EC [P]) | not confirmed | native .kicad_pcb or "AISLER Push" plugin; Gerber, IPC netlist, BOM, PnP in one push (AIS [P]) |
| Capability model | flat limits per copper weight / layer count | pattern class and drill class derived from the design; class decides pooling and price [S] | not read | fixed per-stackup rule sets with downloadable rule files [S] |
| Part identity | own catalogue number | separate BOM/CPL | not confirmed | exact MPN match from a schematic field (AIS [P]) |
| IPC class / reports | not confirmed | not read | Class 2 or 3 stated; microsection, impedance, thermal-stress reports free on request; REACH at cost (PW [P]) | not read |
| Revisions | none | not read | not read | each push is a server-side revision bound to a project ID written into the file (AIS [P]) |
| Location / customs | China, import | EU [R] | China | EU [R] |

Schema consequences: accepted formats is a list with a preferred entry; capability may be flat limits, classes or per-stackup rule sets; part identity may be a catalogue id or an MPN; evidence items carry availability and cost; the manufacturer may or may not keep its own revision id; origin region drives the customs block.

#### (a) Generic manufacturer-profile schema

```yaml
schema_version: 1
manufacturer: {id: "", name: "", region: "", profile_revision: "", profile_sha256: ""}
sources:                      # every value below points at one of these
  KEY: {source_url: "", read_on: "", confirmed_by: ""}   # confirmed_by: published_page | quote | human name; empty = estimate
value_form: {v: null, unit: "", status: confirmed|estimate|conflict, src: KEY, note: ""}
fabrication:
  capability_model: flat | classes | per_stackup   # how limits are expressed
  services: []                 # named tiers; each may override limits
  layers: {}                   # range
  materials: []
  thickness: {}                # range, standard values, tolerance
  copper_weights: {outer: [], inner: []}
  trace_space: []              # rows keyed by copper weight and layer count
  drill: {}                    # min/max, via hole, via pad, PTH, NPTH, slots, tolerances
  annular_ring: {}             # recommended and absolute, per layer class
  clearances: {}               # hole-hole, hole-copper, copper-edge by outline method
  solder_mask: {}              # bridge per colour and copper, expansion
  silkscreen: {}               # line width, text height, pad clearance
  finishes: []                 # each with restrictions
  via_options: []              # tented, plugged, filled-capped; limits; defaults
  impedance: {named_stackups: [], dielectric: {}, tolerance: {}, calculator_url: "", report: {}}
  board_size: {}
  panel: {}                    # v-cut, mouse bite, rails, tooling holes, fiducials
  outline_tolerance: {}
assembly:
  services: []                 # tier limits: sides, layers, qty, size, min package, pitch, inspection
  part_classes: []             # name, fee rule per tier
  part_identity: catalogue_id | mpn
  sourcing: []                 # catalogue, pre-order, global sourcing, consigned; fees, constraints
  through_hole: {}
  rails_fiducials: {}          # required per tier, who adds, dimensions
  rotation_convention: {}      # zero reference, sign, precedence rule on conflict
  fees: []
  foreign_boards_accepted: null
files:
  fabrication: {accepted: [], preferred: "", drill: {}, archive: "", naming: ""}
  bom: {formats: [], columns: [], rules: []}
  placement: {formats: [], columns: [], units: "", origin: "", layer_values: [], rotation: ""}
evidence:                      # each: available, how ordered, cost, scope
  ipc_class: {}
  electrical_test: {}
  certificates: []
  declarations: []
  reports: []
  board_marking: {}            # default, options, how to control
commercial:
  moq: {}
  lead_times: []               # with the configuration they apply to
  shipping: {}                 # incoterms, VAT scheme, duties, fees, importer role
ordering:
  steps: []                    # name, actor: human|manufacturer|agent_prepares, blocking: bool
  api: null
  manufacturer_revision_id: null
conflicts: []                  # places where the manufacturer's own pages disagree
unconfirmed: []                # named gaps; never silently empty
```

#### (b) JLCPCB instance, confirmed values only

```yaml
manufacturer: {id: jlcpcb, name: JLCPCB, region: CN}
sources:
  CAP:   {source_url: "https://jlcpcb.com/capabilities/pcb-capabilities", read_on: 2026-11-20, confirmed_by: published_page}
  PCBA:  {source_url: "https://jlcpcb.com/capabilities/pcb-assembly-capabilities", read_on: 2026-11-20, confirmed_by: published_page}
  PRICE: {source_url: "https://jlcpcb.com/help/article/pcb-assembly-price", read_on: 2026-11-20, confirmed_by: published_page}
  IMP:   {source_url: "https://jlcpcb.com/impedance", read_on: 2026-11-20, confirmed_by: published_page}
  BOM:   {source_url: "https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly", read_on: 2026-11-20, confirmed_by: published_page}
  CPL:   {source_url: "https://jlcpcb.com/help/article/pick-place-file-for-pcb-assembly", read_on: 2026-11-20, confirmed_by: published_page}
  MARK:  {source_url: "https://jlcpcb.com/help/article/How-to-mark-on-PCB", read_on: 2026-11-20, confirmed_by: published_page}
  TIME:  {source_url: "https://jlcpcb.com/help/article/pcb-fabrication-services-and-production-time", read_on: 2026-11-20, confirmed_by: published_page}
  CERT:  {source_url: "https://jlcpcb.com/certifications", read_on: 2026-11-20, confirmed_by: published_page}
fabrication:
  capability_model: flat
  layers: {v: [1, 32], src: CAP}
  thickness_standard_mm: {v: [0.4, 0.6, 0.8, 1.0, 1.2, 1.6, 2.0], src: CAP}
  thickness_tolerance: {v: "+/-10% at >=1.0 mm; +/-0.1 mm below", src: CAP}
  copper_oz: {outer_multilayer: [1, 2], outer_2layer: [1, 2, 2.5, 3.5, 4.5], inner: [0.5, 1, 2], src: CAP}
  trace_space_mm:
    - {copper_oz: 1, layers: "1-2", v: [0.10, 0.10], src: CAP}
    - {copper_oz: 1, layers: "4+", v: [0.09, 0.09], src: CAP}
    - {copper_oz: 2, layers: "2", v: [0.16, 0.16], src: CAP}
    - {copper_oz: 2, layers: "4+", v: [0.15, 0.15], src: CAP}
  via_mm: {min_hole: 0.15, min_pad: 0.25, preferred_min_hole: 0.2, src: CAP}
  pth_ring_mm: {two_layer_1oz: {rec: 0.25, abs: 0.18}, multilayer_1oz: {rec: 0.20, abs: 0.15}, src: CAP}
  npth_min_hole_mm: {v: 0.50, src: CAP}
  hole_tolerance_mm: {pth: "+0.13/-0.08", position: 0.075, src: CAP}
  clearance_mm: {via_to_track: 0.2, pth_to_track: 0.28, npth_to_track: 0.2, copper_to_routed_edge: 0.2, copper_to_vcut: 0.4, src: CAP}
  mask_bridge_mm: {green_1oz: 0.10, black_white_1oz: 0.13, any_2oz: 0.20, src: CAP}
  silkscreen_mm: {line: 0.15, text_height: 1.0, pad_clearance: 0.15, src: CAP}
  finishes: {v: [HASL_leaded, HASL_lead_free, ENIG, OSP], src: CAP}
  via_filled_capped_hole_mm: {v: [0.15, 0.55], src: CAP}
  outline_tolerance_mm: {routed: 0.2, routed_precision: 0.1, vcut: 0.4, src: CAP}
  impedance: {tolerance_pct: 10, src: CAP, stackup_families: [JLC04161H, JLC06161H], stackup_src: IMP}
  board_min_mm: {v: [3, 3], src: CAP}
assembly:
  part_identity: catalogue_id
  services:
    economic: {sides: 1, layers: [2, 4, 6], thickness_mm: [0.8, 1.6], qty: [2, 50], min_passive: "0402", ic_pitch_mm: 0.4, bga_pitch_mm: 0.5, rails_fiducials_required: false, src: PCBA}
    standard: {sides: 2, layers: [1, 32], qty: [2, 80000], min_board_mm: [70, 70], min_passive: "01005", ic_pitch_mm: 0.35, bga_pitch_mm: 0.3, rails_fiducials_required: true, src: PCBA}
  panel_max_mm: {v: [250, 250], src: PCBA}
  fees_usd: {setup_economic: 8.18, setup_standard_single: 25.56, setup_standard_double: 51.12, feeder_extended_economic: 3.07, feeder_any_standard: 1.53, confirm_placement: 0.45, src: PRICE}
files:
  bom: {formats: [csv, xls, xlsx], fields: [Comment, Designator, Footprint], src: BOM}
  placement: {formats: [csv, xls, xlsx], fields: [Designator, Mid X, Mid Y, Layer, Rotation], units: mm, layer_values: [Top, Bottom], rotation: "degrees, positive counter-clockwise", src: CPL}
evidence:
  certificates: {v: ["UL E479892", "ISO 9001:2015", "IATF 16949:2016", "ISO 13485:2016", "ISO 14001:2015"], src: CERT}
  declarations: {v: ["REACH SVHC 247", "RoHS CoC", "RoHS 2.0 test report"], src: CERT}
  board_marking: {default: none, order_number: "not available since 2026-05", src: MARK}
commercial:
  moq: {pcba: 2, src: PCBA}
  build_time: {two_layer_5pcs: "24 h", four_layer: "2-5 days", six_layer: "6-7 days", config: "<=100x100 mm FR4 1.6 mm HASL", src: TIME}
conflicts: [max_thickness, max_2layer_size, impedance_tolerance, rail_width_3_vs_5, fiducial_edge_3.35_vs_3.85, faq_fees_vs_price_page]
unconfirmed: [ipc_class, electrical_test_terms, impedance_report, cpl_origin, gerber_x2, odb_ipc2581, reflow_profile, lcsc_relationship, eu_carrier_times, ordering_api, placement_confirmation_workflow]
```

#### (c) Common mistakes when designing for this manufacturer

1. Designing to absolute minima (0.09 mm track, 0.15 mm ring) instead of the published recommended values; the page gives both.
2. Choosing a stackup in the CAD tool that is not one of the named JLC04161H / JLC06161H stackups, then expecting impedance to hold.
3. Assuming CAD rotation equals machine rotation: zero is the tape orientation, and the silkscreen overrides the CPL.
4. Missing or ambiguous polarity marks on silkscreen: the order pauses for an email query.
5. Leaving a BOM line unmatched and assuming it will be placed: it is silently skipped.
6. Picking Economic assembly for a board that needs two sides, V-cut, castellation, a non-standard stackup or pitch below 0.4 mm.
7. Standard assembly without 5 mm rails and fiducials, or relying on JLCPCB to add them and getting a changed panel.
8. HASL on fine-pitch BGA or on 6+ layer boards; ENIG is required for 0.2-0.25 mm BGA pads.
9. Using Extended parts where a Basic part exists: a feeder fee per distinct part.
10. Distinguishing designators by letter case.
11. Using the retired JLCJLCJLCJLC placeholder, or assuming an order-number mark.
12. Treating the manufacturer-level RoHS/REACH certificates as product evidence for CE.
13. Costing an EU order without duty, handling and disbursement fees, or with consumer rules for a business import.
14. Copper closer than 0.4 mm to a V-cut line.

#### Owner decisions raised by this research

- Confirmation level a value needs before a gate may rely on it: a published-page read, or a written quote/answer from the manufacturer.
- Whether IPC class and per-order reports (impedance, microsection) are required evidence; JLCPCB does not publish them, so this may decide the manufacturer.
- Who answers engineering queries, and the response-time allowance in the Gantt.
- Import handling for a sold product (DDP versus own clearance).

#### Sources (all read 2026-11-20)

| Key | URL |
|---|---|
| CAP | https://jlcpcb.com/capabilities/pcb-capabilities |
| PCBA | https://jlcpcb.com/capabilities/pcb-assembly-capabilities |
| PRICE | https://jlcpcb.com/help/article/pcb-assembly-price |
| FAQ | https://jlcpcb.com/help/article/pcb-assembly-faqs |
| FAQ2 | https://jlcpcb.com/help/article/pcb-assembly-faqs-part-2 |
| IMP | https://jlcpcb.com/impedance |
| GERB | https://jlcpcb.com/help/article/how-to-generate-gerber-and-drill-files-in-kicad-8 |
| BOM | https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly |
| CPL | https://jlcpcb.com/help/article/pick-place-file-for-pcb-assembly |
| RAIL | https://jlcpcb.com/help/article/how-to-add-edge-rails-fiducials-for-pcb-assembly-order |
| PRE | https://jlcpcb.com/help/article/What-is-JLCPCB-Parts-Pre-order-Service |
| CONS | https://jlcpcb.com/help/article/consignment-part-terms-conditions |
| LEAD | https://jlcpcb.com/help/article/smt-service-lead-time-overview |
| TIME | https://jlcpcb.com/help/article/pcb-fabrication-services-and-production-time |
| ORDER | https://jlcpcb.com/help/article/how-do-i-place-an-order |
| MARK | https://jlcpcb.com/help/article/How-to-mark-on-PCB |
| CERT | https://jlcpcb.com/certifications |
| IPCQ | https://jlcpcb.com/help/answers/detail/694-What-is-Your-IPC-Grade-Standard-for-Rigid-Circuit-Boards |
| PERS | https://jlcpcb.com/help/article/jlcpcb-supported-personalized-services |
| EUFAQ | https://jlcpcb.com/help/article/eu-customs-reform-faq |
| VAT | https://jlcpcb.com/help/article/32-EU-VAT-E-commerce-Rules-&-Adjustments |
| POL | https://jlcpcb.com/help/article/component-polarity-and-orientation-identification-guide |
| EC | https://www.eurocircuits.com/Preferred-data-formats |
| PW | https://www.pcbway.com/oem/quality-control.html |
| AIS | https://community.aisler.net/t/kicad/88 |
| Tools | https://github.com/Bouni/kicad-jlcpcb-tools , https://github.com/bennymeg/Fabrication-Toolkit , https://github.com/matthewlai/JLCKicadTools , https://kibot.readthedocs.io/en/latest/notes_position.html , https://github.com/labtroll/KiCad-DesignRules , https://github.com/Cimos/KiCad-CustomDesignRules , https://github.com/JLCPCB/JLCPCB-SMT-Assembly-Components-orientation-fix |
| Snippet-only | https://jlcpcb.com/help/article/how-to-remove-order-number-from-your-pcb (404 on fetch), https://jlcpcb.com/blog/ipc-6012-standards , https://jlcpcb.com/help/article/fpc-impedance-trace-width-spacing , https://jlcpcb.com/help/article/user-guide-to-the-jlcpcb-impedance-calculator , https://jlcpcb.com/news/multilayer-pcb-lead-time-update-august-2026 , https://www.eurocircuits.com/pcb-classification-drill-class/ |

**Warnings**

- Every [P] value is one automated page read through a summarising fetch tool, not a human check; under the owner's rules these are published-page reads, not confirmations by the manufacturer. Re-check any value before a gate relies on it.
- JLCPCB's own pages contradict each other in at least six places: max board thickness (4.5 vs 3.2 mm), max 2-layer size, impedance tolerance (10 % vs 5 % on request), edge-rail width (3 vs 5 mm), fiducial edge distance (3.35 vs 3.85 mm), and assembly fees (FAQ vs price page). These are listed as conflicts, not resolved.
- IPC class (2 or 3) for JLCPCB could not be confirmed from any JLCPCB page; no order option, impedance report or microsection report was found. This is a real evidence gap for a CE-marked product and is an owner decision.
- Order-number marking: the current article (updated 2026-05-22) says no mark is added by default and the order-number option was withdrawn in May 2026; an older article that still describes the JLCJLCJLCJLC placeholder returned 404 on fetch and is known only from a snippet. Third-party tools and older guides still assume the placeholder.
- Not confirmed and marked as such: CPL coordinate origin, Gerber X2 acceptance, ODB++ / IPC-2581 acceptance, electrical-test terms, reflow profile figures, placement-confirmation workflow, EU carrier transit times and prices, any ordering API, bare-PCB minimum order quantity.
- The quote form itself was not read; anything that exists only as an option on that form is absent from this report.
- Fees are in USD with stated exchange-rate drift, and the EU customs rules changed on 2026-07-01 and 2026-11-01; both are time-sensitive and should carry a short staleness window in the profile.
- Comparison data for Eurocircuits, PCBWay and Aisler is thin: one primary page each. Manufacturing location for Eurocircuits and Aisler is recall-unverified. Aisler's design-rule values and Eurocircuits' class tables were not read.
- The open KiCad tools and rule files in section 7 were not checked against the capability values in section 1; they are references, not sources of truth.
