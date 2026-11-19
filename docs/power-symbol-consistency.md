# Power-symbol consistency

User correction, 2026-11-19: the same power net must use the same graphical
symbol throughout the schematic. An imported +5 V bar and newly added +5 V
arrows are inconsistent even when their electrical netlists agree.

The earlier cleanup promoted imported annotations electrically but retained
their old artwork. A successful netlist comparison therefore did not establish
visual consistency. The fix uses the selected canonical symbol for existing
annotations and new connections alike, preserving each original terminal's
identity and physical wire anchor. Net names, visible voltage text, and ground
glyphs follow one convention. Redundant glyphs and crowded labels need checking
in the rendered sheet as well.

`review.schematic_revision.audit_power_symbols` rejects multiple graphical
variants for a configured power net, duplicate anchors, and remaining plain
labels. It compares artwork rather than library names or component counts;
library wrappers may differ solely to preserve original pin numbers. Electrical
terminal-multiset verification remains a separate requirement.

Recheck the regression with:

```powershell
$env:PYTHONPATH='src'
python -m unittest tests.test_schematic_revision
```

The regression deliberately combines a bar and an arrow on the same net and
requires refusal, then checks identical artwork and duplicate-anchor detection.
The revision report records the per-net audit. This is a recorded correction
with executable evidence, not a claim that netlist checks validate presentation
or that every unrelated schematic style has been audited.
