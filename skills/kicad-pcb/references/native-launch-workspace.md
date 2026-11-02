<!-- provenance: predecessor — generalized from a sibling tool's measured
     KiCad review-mode implementation, ported as review/kicad_review.py +
     review/kicad_package.py; board-neutral text, 2026-11-02;
     the source-by-hash record lives in vendor/PROVENANCE.md -->
# Native launch from a review page

Opening the real CAD tool from a served review page — the measured laws,
each of which was observed failing when skipped.

## The opening is a click, never a side effect

A page-load that launches a CAD application is an unusable page. The launch
button's availability is a served fact (an API row naming the executable's
presence and the package it would open), fetched on demand; nothing starts a
window without the reviewer's click. On a file:// page the same button
degrades to download-the-ZIP instructions — the honest surface for a static
copy.

## Only a verified package can open

The page's package binding carries the archive's sha256; the launch endpoint
refuses when the request names a different one ("superseded; reload"). The
archive self-verifies: no path traversal, no symlinks, no duplicate entries,
a size cap, exactly one manifest inside its own prefix directory, member
hashes matching the manifest, and the file set equal to it. An archive that
binds the design in only one place (the page but not the manifest, or vice
versa) is refused — the two must agree.

**A derived schematic is recorded, never guessed.** When the package embeds
a schematic that is not byte-identical to the review's declared source
truth, the derivation is explicit (`derived_from_…` hash in BOTH the link
and the manifest); an underived mismatch is a refusal. The page must never
hand its reviewer a document the review never pinned.

## The identity audit travels in the package

Before promising schematic→PCB update (F8), measure it: every board
footprint's `(path "/sheet/symbol")` token must resolve to a symbol uuid in
the project schematics, with counts per side. The audit result rides the
package, and a **False** result never blocks the LAUNCH — viewing is safe —
but the page states the limit ("do not run F8; it may import duplicate
footprints"). The source project measured exactly that duplication from a
mistakenly-prepended root uuid; shipping the button without an audit ships
the disaster quietly.

## The workspace is the reviewer's, by law

An editable COPY is extracted under the review root, keyed by the archive's
sha256, with a marker recording where it came from:

- reopening reuses the workspace; it is never silently rebuilt (the reviewer's
  edits are its reason to exist);
- a moved, deleted or tampered workspace is a **refusal** with an
  inspectable sentence, never a reset that would destroy edits;
- KiCad runs with isolated config and document homes under the review root —
  no user profile touched, no other application controlled;
- the immutable release is never what opens: only the verified archive's
  copy.

## What the panel may promise

Findings stay open; the copy is not a manufacturing release; the workspace
edits are never automatically merged back into the review or the design. If
the package carries unverified generations (update proofs, round-trip
projections), the unverified clause is REPORTED in the panel —
`not_verified` as an honest state, never a pass by omission.