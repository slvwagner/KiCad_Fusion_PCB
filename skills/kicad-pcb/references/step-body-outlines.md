<!-- provenance: predecessor — generalized from the 2k-cartridge trial's
     measured one-shot writer (review/body_outlines.py in the trial trail),
     whose instrument lives here as emit/fab_outlines.py.
     provenance: predecessor, 2026-11-02; see vendor/PROVENANCE.md -->

# Body outlines from STEP models

A converted board usually draws nothing: its footprints carry zero Fab body
graphics, and every downstream surface — the review page's body layer, 3D
cross-checks, silkscreen-crowding review — sees empty silhouettes and reports
them honestly, which reads as a missing input. The outlines are already in the
house in the per-family STEP models the 3D chain trusts; the work is deriving
the plan geometry from them without trusting anything else.

## Sections refuse; the plan shadow does not

OCCT plane-sectioning a Fusion-era faceted B-rep fails: on one measured
connector, sections at the natural heights produced 108 degenerate sequences
(9 696 points, longest fragment 0.36 mm over 501), and slab intersection at
seven heights fragmented too. There is no plane at which a clean section
exists. The method that worked for every family: mesh the body
(`BRepMesh_IncrementalMesh`), project every triangle's nodes to x/y, and union
— the union of projected triangles *is* the body's plan silhouette for curved,
faceted or prismatic geometry, with no polygonization step left to fail.

Keep the body rule for choosing which solids are the body (height > 0.5 mm,
min plan dimension > 1.0 mm) and drop islands under ~1 mm² — pin-shroud
shadows are pin markers, not the body. Simplify lightly (~0.02 mm); a drawn
outline is documentation, not a measurement.

## The frame is proven by the pins, not assumed

Map the silhouette from the model file's frame to footprint-local coordinates
through the measured def-frame laws (on these converters: x is identity both
sides, local y is the file's y on the bottom side and its negation on top),
and prove the frame with a **referee** before anything is written:

- the model's small solids (pins, SMD lands) must land **on** the anchor
  footprint's copper pads, within a tight centre tolerance (0.05 mm measured);
- at least **half the pads** must be covered — a symmetric pad row is no
  witness, a mirrored frame half-fits it;
- thin films (≲0.1 mm thick) that land off every pad are foreign swept-in
  plates (fiducials), tolerated *with a count*; pins there are never tolerated
  — one pin off every pad is a frame error and the family is refused.

A refused family reports why and is not installed approximately. Refusing is
the value: the referee is what makes "derived from the same STEP the 3D chain
trusts" a checked claim instead of a hope.

## The one-shot law, and the reference-text trap

One outline per model instance, on that instance's own side (F.Fab / B.Fab).
A footprint that already carries Fab graphics refuses the whole run — never
update twice. Detect existing graphics on **drawn** `fp_poly/fp_line/
fp_circle/fp_rect` nodes: a footprint's reference and value *text* lives on
F.Fab in every real board, so a layer-attribue scan refuses every footprint
and looks like a bug in the writer.

## The evidence, not the shape

Copper is never touched by this pass, and proving that is the caller's job:
diff the copper multiset (objects, nets, geometry) before and after — a count
alone is insufficient. The engine's DRC stays the judge; a body outline is a
drawing on a documentation layer and must change no electrical fact. Where a
board feeds a review page, re-bind the delivery after the edit and re-check
the served DOM contract — a page change is only done working once it is
verified in the serving browser.