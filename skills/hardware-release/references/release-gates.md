# Release gates

Seven gates, G0–G6. A gate is not a step in a script; it is a claim about particular bytes with
the evidence to support it. Board-independent.

## How the gates relate

The component and assembly reviews (G1) are not merely early — they must **complete before** the
final human review (G3) and before production data is exported (G4). An open G1 does not leave the
later gates provisional; it blocks them. The other gates may be worked in parallel while they are
open, and everything downstream of an open gate stays provisional.

Specific later changes reopen specific earlier gates; the matrix is at the end.

## G0 — Source and identity

**Gates:** that the archive and the design are the same thing, and that both have an identity you
can point at.

**Evidence:** the intake originals preserved in the repository — the download folder is an intake
location, never the archive of record; the exact design and library pair; the source revision it
came from; an intake receipt recording what actually arrived; merge or equivalence evidence where
a return was rebased onto later work; and one allocated revision identity bound simultaneously to
the printed mark, the machine-readable mark, the document names and the library name.

**Does not pass:** a design-only intake with the mechanical or library side still missing. That is
provisional, and saying so is part of the gate rather than a failure of it.

## G1 — Components and sourcing

**Gates:** that every fitted part is right for its circuit, and that the *design* carries the
choice. Completing this gate is a precondition for G3 and G4.

**Evidence, per reference, fitted and deliberately unfitted alike:** circuit tolerance and thermal
drift; power and temperature derating; voltage and bias behaviour; ripple and equivalent series
resistance; for capacitors also dielectric behaviour, effective capacitance under bias, temperature
and ageing, lifetime, and the converter's start-up and stability; for integrated circuits also
pinout, gain-setting, package variant, the recommended layout and the support components the
datasheet asks for. Then the exact manufacturer part and package, dated availability **and price**,
substitutions considered, and consolidation of the part list — followed by applying the accepted
selections **to the actual CAD**, not only to a spreadsheet. Backed by a component contract and a
selection review record.

**Limits on consolidation and matching**, all of which have been got wrong:

- Equal value or equal appearance never establishes interchangeable voltage, tolerance, power,
  thermal coefficient, dielectric, series resistance, bias behaviour, pin mapping or body
  dimensions.
- A tighter-tolerance part may replace a looser one where the application and the cost support it,
  but precision, high-power and constrained-package exceptions are preserved rather than
  consolidated away.
- An example of a cheaper alternative is not authorization to weaken a specification.
- The engineer owns the technical assessment; a material commercial trade-off is the user's to
  make, and the two are recorded separately.
- A supplier's list of unmatched parts defines a useful work queue. It is not the complete review
  coverage, and it is not evidence that the matched ones were reviewed.
- Historical matching is not a fresh availability check.

**Does not pass:** green review cards over open items. A changed part list is not an implemented CAD
change, and a spreadsheet that has moved on without the design is the commonest way this gate is
reported as done when it is not.

## G2 — CAD and assembly

**Gates:** the geometry itself.

**Evidence:** board, schematic and library schematically matched; the electrical rules check clean;
physical contacts and grid correct; a **full, uncapped** geometry rules run from an independently
installed tool after a copper refill, with every finding dispositioned; all endpoints terminating at
a pad or via centre or an exact track junction; the full configured copper-layer count with actual
via drill sizes, diameters and mask behaviour; connected zones; bodies, heights and models on both
faces; and the assembly features below. Both the editor's own rule checks **and** the independent
run belong in the evidence; neither replaces the other.

**Orientation marks — the whole rule, not the phrase.** Every polarized or indexed component needs
a visible printed orientation mark: electrolytics, diodes and light-emitting diodes, integrated
circuits and the processor, relays and transistors, and connectors. Polarity is derived from the
**actual symbol-to-pad mapping**, never from an assumed pin numbering. Coverage is verified on both
faces, including physical index corners, whether the mark survives assembly, and whether mask or
board edge clips it. Marks already present in existing footprints are reviewed alongside new ones.

This has teeth: a board was superseded over missing orientation marks. **A clean copper rules run
does not establish orientation coverage**, and a plan flag or a screenshot cannot pass this — the
check derives coverage from the current schematic and board pins, inspects the actual printed
geometry, and uses the matching mask and both legends to reject a mark that is missing or clipped.

**Fiducials.** Inspect three non-collinear fiducials on **each assembled face** — target size, a
clear solder-mask aperture, the absence of paste over them, optical clearance for the machine, and
acceptance of the supplier's panel and edge-rail arrangement. Treat them as bare board features in
the purchasing data, not as parts.

**Mounting hardware.** Reusable mounting components, each with one real non-plated hole at its
centre. Reject a plain hole overlaid on a feature and reject a cutout drawn on a documentation
layer in place of a real hole. Preserve the user's mounting coordinates and the specified hole
clearance. A keep-out for mounting hardware applies on **every** physical copper layer, and its
*live* rule must be enabled — an outline drawn in the design is not enforcement. Count coverage by
mount, by object type and by layer, not as a single error total.

**Bare and mechanical features, and unfitted parts.** Tooling holes, fiducials and test pads are
bare board features: exclude them from purchased quantities and from the placement upload. Respect
do-not-populate attributes. The exclusion list is produced and reviewed as an artefact of its own,
both new bare features are present in the project library, and **a raw placement or part-list
export is retained beside any filtered or repaired copy** — a filtered copy never replaces the file
it was derived from.

**Does not pass:** a capped report presented as exhaustive. A tool that stops at its limit says
nothing about what is past the limit, so absence of a finding is not evidence of absence until the
reporting limits have been shown. Do not weaken a rule, and do not suppress a finding you have not
explained.

## G3 — Final human review in the editor

**Gates:** that a person looked at the exact final pair.

**Evidence:** the *user* — not an agent — opens the exact design and library pair, refreshes the 3D
view, refills copper, runs the electrical rule check and the geometry check, and inspects assembly
and mechanical fit; the evidence is a completed review-protocol record binding the native CAD
**and** the design/library pair, with hashes.

**Does not pass:** import success, or a placement checklist. Code can validate that a protocol has
a purpose, a checklist, an identity and matching hashes; it cannot review a board. This is the gate
that agents most often report as passed on someone else's behalf.

## G4 — Production data

**Gates:** the files that will actually be sent.

**Evidence:** the full set of manufacturing outputs from **the same saved version** — every copper
layer, both masks and paste, both legends, the board profile, actual holes, slots and plating, and
the fabrication stack specification; plus the detailed part list and the complete placement list;
plus reconciliation of the population against the design; plus checks of the machine-readable mark,
the orientation, the keep-outs and the fiducials as they appear in the real output.

**Limits that must stay attached:**

- The automated checks cover **specified subsets only**. Full electrical equivalence of the
  artwork, the semantics of drills, slots and plating, the supplier's own acceptance, stock and
  orientation, physical fit, and the electrical and thermal judgement all still need named human
  evidence.
- An archive inspector is not a general artwork rule checker, a artwork renderer, a placement-machine
  setup tool or a plating validator.
- A machine-readable mark that decodes correctly in the file is not a mark that scans when printed;
  physical print and scan need their own validation.
- A source-index digest is not the build digest and must not be substituted for it. (See the
  artifacts reference for that rule; it is repeated here because exporters get it wrong.)

**Does not pass:** a drill-tool inventory offered as proof of the drilling. Review the actual hole
locations, not only the smallest diameter present. A part list and placement list that agree with
each other establish nothing about the copper; agreement is not equivalence.

## G5 — The complete, usable package

**Gates:** that what is delivered is complete and usable.

**Evidence:** the design pair, the native CAD, a **portable archive of the linked layout project**, a
schematic PDF, the original exports, the review and its evidence, both purchasing workbooks, the
fabricator's own part-list and placement spreadsheets, the firmware or software binding, the test
plan, and a checksummed, byte-reproducible archive with a manifest.

**The portable project archive must contain** one matching project, schematic and board set, all
hierarchical sheets, the local libraries, tables and rules, and every required model asset. A model
coverage record states the real envelopes and names anything still unresolved. Code can check the
archive's structure; the review evidence must show that it opens, links and matches the final source.

**Does not pass:** an archive whose index names files that are not inside it. A recorded source path
and hash is not a packaged file; inspect the final member list. And a structural check of an archive
is not a review that the project inside it opens and links — those are two different checks, and
the second one is the one that matters to the person receiving it.

**The review page itself** has required content: the product, the hardware release and revision, the
software version, the quotation issue, the matching downloads, the available artwork preview and the
steps that must be completed — with pending findings and evidence links retained. Artwork comes
first, the fabricator's card is minimal, other downloads follow below. Where no preview exists, say
so; never invent a drawing. Its packaged links must work after the release is extracted and moved,
and the main review must not point at a page that omits uploads that are available.

**The software binding is not a qualification.** The package does not select or flash an image and
does not create a version tag, and its presence certifies nothing about protocol compatibility or
physical operation. Peripheral and boot compatibility, physical input and output, the selection
mechanism, commissioning and hardware timing stay explicitly unqualified.

## G6 — Fabricate, then qualify

**Gates:** the order, and separately, the thing built.

**Evidence:** the supplier's manufacturability review and a placement and polarity preview;
accepted substitutions, panelisation and shipping rails; the exact order hashes; and explicit
approval from the user. Approval to fabricate a prototype additionally requires reviewed
manufacturing outputs, the supplier's review, and every CAD finding either resolved or explicitly
dispositioned against the exact order package.

**Does not pass:** anything automatic. Scripts never grant approval, and a prototype approval does
not claim production qualification. Qualification is a later, distinct milestone that adds measured
behaviour — start-up and protection, thermal and current, input/output response, real-time limits —
and it is a measurement on hardware, not a document.

## Quotation

A quotation is priced against bytes, and the link between the two is evidence rather than
assumption:

- Ask the supplier to cite the release identity **and** the output archive's hash **in the
  quotation**. Without that, a quote cannot be tied to what it priced.
- Preserve the supplier's original document and its checksum alongside the quote register, and keep
  supplier quotations separate from our own historical researched cost estimates — they are not the
  same class of number.
- Obtain written confirmation of price and scope, or a revised quotation, before ordering a changed
  package. **A quotation never follows a moving branch head automatically.**
- A quotation release authorizes pricing of specified files. It is not approval to build, and the
  state names should be kept distinct.

## The reopen matrix

| What changed | What reopens |
|---|---|
| A part, package or population choice | G1 through G5 |
| Copper, placement or the library | G2 through G5 |
| New production bytes for the same design | G4 and G5 |
| A supplier substitution | whichever component and layout checks it touches |

Whenever a gate reopens, preserve the previous decisions, sources and reports rather than
overwriting them: the superseded evidence is what makes the new evidence interpretable. Every CAD
correction needs the next revision **and** a fresh human review. A changed source byte needs either
a fresh review or an explicit, written equivalence assessment; a full build **requires** the exact
bytes that were reviewed.

## The evidence ledger

G0 through G5 are spanned by a machine-readable ledger: a pinned record, by path and hash, naming
a fixed set of required checks, each carrying a recorded technical disposition, concrete findings
and a non-empty list of evidence files with their hashes. Its states distinguish *pending* and
*blocked* — either of which refuses a build — from *passed*, which means a named reviewer recorded
evidence, and from a quotation-only state, which requires every unresolved finding to be
dispositioned explicitly and forces order-readiness to false.

Two properties of such a ledger are worth stating plainly, because both are easy to overclaim:

- **It validates records; it does not run tools and it does not authenticate a signature.** A
  ledger entry saying *passed* is a person's assertion, not a measurement.
- **A pending template must refuse to overwrite**, approvals must never be filled in
  automatically, and a frozen record must not be edited. A ledger that can be regenerated to say
  something new is not evidence of anything.
