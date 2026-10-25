# Release artifacts and identity

What a release keeps, what is frozen and what moves, how a release is identified, and what
invalidates a binding once it is made. Board-independent.

## The record set

A release is not a folder of files; it is a small set of records with distinct jobs. Five do the
work, and confusing any two of them is how a release comes to look current when it is not.

| Record | Job |
|---|---|
| *prepared candidate* | The authoritative statement of exactly what was handed to the reviewer, and what is still expected back. Frozen. |
| *current pointer* | Selects which candidate is active, and which upload pair belongs with it. Mutable. |
| *predecessor lineage* | Names the revision this candidate was built on, with that predecessor's hashes and its own records. This is the merge base. |
| *review context* | The machine-readable checklist: the identity, the artifact list with hashes, and the ordered steps — bound together by a checksum over the whole thing. Immutable per candidate. |
| *review protocol* | The reviewer's returned record: identity, the exact artifact hashes, per-step results, the reviewer, notes, a timezone-qualified time, and a completeness flag. Produced by a human, never rewritten by the machine. |

Alongside them: **intake receipts**, one per batch, recording repository-relative paths, sizes,
source hashes and a scoped structure result, always with the status *imported, pending review*;
and a **register** — a human-readable ledger of which release exists, which production export goes
with it and what state it is in, explicitly not a second purchasing workflow.

Two rules about where those records live:

- A receipt is written **outside** the immutable version folders. It is evidence *about* a version,
  not part of it.
- A **failed import leaves any already-copied originals recoverable, but creates no success
  receipt.** Half an import that reports success is worse than one that reports nothing.

An assessment written about a returned item lives *outside* the frozen candidate and is referenced
by the current pointer. Nothing is ever written back into a frozen candidate to record what
happened to it afterwards.

## Frozen, and moving

**Frozen forever, for every prepared version — not only approved or issued ones:** the version
folder and everything in it — names, printed and machine-readable marks, CAD, library, production
files, workbooks, the delivered review page, and every upload. Earlier versions are kept
byte-unchanged, because their correspondence with what the reviewer actually opened is the whole
point of keeping them.

**May advance:** the current pointer and its fields, the register, external status and history
records, newly written assessment directories, and which instance the review server is showing.

**Preserved separately until deliberately reincorporated:** returned inputs and later evidence.
They are never folded back into the frozen artifact.

## What a preparation is allowed to touch

Freezing a version says what may not be edited *afterwards*. It does not say what preparing a
candidate is permitted to change, and that needs saying separately, because a preparation that
quietly rewrote the design would be frozen into permanence.

Only a **declared, narrow** set may change when a candidate is prepared: the release artwork
including the configured orientation marks, the document and library names, and the editor's grid
setting. Everything else is subject to preservation checks and must survive unchanged —
electrical geometry, routing, placements, filled zones, the mounting restrictions, the design
rules, the library definitions and the 3D model payloads.

## Forbidden, with the reason

- **Editing in place — including a naming or numbering correction.** Any correction allocates the
  next revision. A "same-number correction" command is a bug, not a convenience: the reviewer
  reviewed a number, and changing what that number points at silently invalidates their review.
- **Rewriting what a pointer previously selected**, or replacing an earlier version's page.
  Publish a new companion under a content address instead.
- **Reusing a previous production export, output set or approval** for a new revision.
- **Rewriting a returned protocol**, or carrying its approval over data that has since changed.
- **Turning a prepared-candidate record into a build configuration** by copying old production
  hashes into it.
- **Advancing state because a script, a page generation or an import succeeded.**

## Identity

One identity per release, **allocated from an integer**, formatted to a fixed width, and used
unchanged for the folder, the file stems, the library name, the printed board mark and the
machine-readable mark beside it. It identifies a *design revision*, not a physical board serial
number. It is reserved before the reviewed CAD is uploaded and before any output is exported, and
the allocator refuses an existing directory, a reused number, a malformed or overflowing number, a
source mismatch, or a concurrent change to the pointer.

**Identity is enforced through a record, not a filename.** Renaming an outer archive or a preview
image proves nothing; what must be verified is the serialized mark actually printed on the board,
every document path and its display name, the references inside the project graph, and the exact
source CAD. Where a cloud asset or an opaque native container holds an identity of its own, keep it
intact across a rename — and remember that a retained 3D asset or thumbnail may still show the old
artwork, so the 3D view has to be refreshed rather than trusted.

**Three identifiers, never collapsed into one:**

- the **hardware revision** — the board;
- the **quotation issue** — the commercial offer, which can change for quantity, supplier or
  delivery with no change to the board;
- the **software version** — the firmware or application bound to that hardware.

Changed copper, footprints, population or manufacturing specification requires a **new package
identity** *and* a supplier price-impact review. A quantity or supplier change requires a new
quotation issue and nothing else. Treating one of these as the other is how a board gets ordered
against an offer that no longer describes it.

## What is hashed, and when

| Point | What is bound |
|---|---|
| Intake | Every downloaded file, with size; every archive member inventoried and hashed, with the archive's own integrity checked. |
| Preparation | The identity record; each outgoing design and library file; the native board and schematic; the returned source; the retained library. |
| Review context | Every artifact hash, plus one checksum over the checklist and the artifacts together. |
| Protocol | The identity, the exact artifact hashes, per-step results, the reviewer and the time. |
| Build | Every configuration record pinned by path and hash. All input and evidence hashes rechecked immediately before writing output, and again at the publish boundary. |
| Package | A manifest and checksums over every member; the archive must be byte-reproducible, with normalised timestamps and no temporary path leaking into a member or a label. |
| After the build | The archive's own hash recorded in an acceptance record kept **outside** the frozen package — deliberately, so that checksumming the package cannot depend on a file inside it. |

The packaged mechanism (`kfr review`) realizes this table as: per-review immutable
`deliveries/<id>-<fingerprint>/` and `preparations/<id>-PREP-<fingerprint>/` folders with
`manifest.json` over every member, `review-context.json` and `gate-status.json` as the
preparation record, `release-workflow.json` as the protocol, and the policy-named pointer
as the single mutable selector, replaced only byte-for-byte at the publish boundary.

**A digest over a source index is not the digest of the build.** They are computed over different
things at different moments, and substituting one for the other is a mistake that reads as a
verification.

## What invalidates a binding

- **Any changed source byte** — needs a fresh source-bound review or an explicit equivalence
  assessment. A full build **requires** the exact bytes that were reviewed.
- **Serialization or cloud-metadata changes that alter a hash without altering the design** — may be
  permitted equivalence, but only if the difference is explained in writing. A wrong reference, a
  changed placement or a changed footprint cannot hide behind that normalisation.
- **A geometric difference made to disappear with a broad tolerance** — never accepted. Where a
  difference is representation-only it is stated as such, exactly and narrowly, with the reason
  recorded; a tolerance widened until the difference vanishes is the failure this rule exists to
  prevent.
- **Editing a historical protocol to give it a purpose**, **reusing old output or old
  metadata-repair hashes** to make a new build pass, or **copying a prepared-candidate record** into
  a build configuration.
- **Any change to a checked source or version** — the build fails rather than warns.
