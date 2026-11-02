# Layer names: a label on the layer, not the layer

What a custom copper-layer name is in KiCad, how an import loses it, and how to carry names
across from another tool without touching the copper. Board-independent.

Written after an EAGLE-sourced board arrived in KiCad with numeric inner-layer names while the
same design showed functional names in Fusion.

## The name is a label; the layer is the identity

Every copper layer has a fixed identifier and a canonical name — `F.Cu`, `In1.Cu` … `B.Cu`. A
board may also carry an optional **user name**, written as the fourth token in its `layers`
block:

```
(layers
  (0  "F.Cu"  signal "Top")
  (4  "In1.Cu" signal "GND")
  (6  "In2.Cu" signal "Power")
  (10 "In4.Cu" signal "Route15")
  (2  "B.Cu"  signal "Bottom")
)
```

The user name is **display only**. Net classes, clearances, stackup thickness, drill spans, DRC
and every fabrication output key off the layer *identifier*. Renaming a layer changes what the
engineer reads in the selector; it changes no rule and no copper.

`BOARD.GetLayerName()` returns the user name once one is set, which disguises how little has
changed. To see the real identity, look at the identifier (`F_Cu`, `In1_Cu`, …), not the string.

## Setting it, and proving nothing else moved

```python
for layer, name in ((pcbnew.F_Cu, 'Top'), (pcbnew.In1_Cu, 'GND'), (pcbnew.B_Cu, 'Bottom')):
    board.SetLayerName(layer, name)
board.Save(path)
```

A rename is a whole-file save, so it is also an opportunity to lose something. Compare
translation-invariant content before and after, not the layer selector:

- the set of footprint references
- copper length **per net**
- via count **per net**
- the set of `(layer, net, filled)` for every zone
- the engine's unconnected count

If all five match, the rename changed a label. If the selector still shows the old names, the
editor has not reloaded — see below.

## An import that loses names loses a label, not a layer

Tools that name copper by function (`Top`, `GND`, `Power`, …) have no equivalent field to carry
into KiCad, so an import maps the layers correctly and drops the names. The stackup and the
copper are intact; only the label is missing. Restoring it is worth doing — a functional name is
how the next person knows `In1` is the ground plane — but it must never be treated as a stackup
repair.

Derive the mapping from the **source's own layer table**, never from a fixed inner-layer count,
and corroborate each name against the copper it names. In the EAGLE-sourced case the source
listed:

| source layer | source name | KiCad layer | corroboration |
|---|---|---|---|
| 1 | Top | `F.Cu` | outer |
| 2 | GND | `In1.Cu` | carries the ground pour |
| 3 | Power | `In2.Cu` | carries the supply pours |
| 14 | Route14 | `In3.Cu` | signal copper only |
| 15 | Route15 | `In4.Cu` | signal copper only |
| 16 | Bottom | `B.Cu` | outer |

Two rules fall out of it:

- **Inner layers map in ascending source-number order.** The outer layers are fixed; everything
  between them is ordered, and a skipped source number (here 4–13 were unused) does not create a
  gap in KiCad.
- **Check the name against the copper.** A layer named `GND` that carries no ground pour is a
  mapping error, and the corroboration column is what makes the table a check rather than a
  guess. Where the name and the copper disagree, believe the copper.

## The editor owns the file while it is open

Writing the names to disk does not reach a board that is already open. The editor's in-memory
copy still carries the old names, and the next save writes them back over the new file.

- Write the names, then have the editor **reload** (`File → Revert`, or close without saving and
  reopen).
- Never ask whether the editor is still running; ask whether the file on disk has the names.
- If someone saves before reloading, the names are gone. Re-apply rather than argue with the
  file's timestamp.

## A rigid translation is not a content change

A board that comes back from an editor session displaced by a constant vector looks alarming
and is usually harmless. Measured: one board returned shifted by exactly `(-61.781, -36.060) mm`
— every footprint, track and zone moved together — and still had an **identical** footprint
reference set, per-net copper length, per-net via count, zone set and unconnected count.

That comparison is also the diagnostic. A bare load-and-save preserves coordinates (measured),
so a uniform shift came from the session, not from the save. And a *non*-uniform difference that
still reports equal totals is the dangerous case: equal counts with different membership is the
failure a total cannot see.

When the frame matters, restore it from a copy whose frame is known; when only the content
matters, record that it is translated and say so — do not call it unchanged without the
translation-invariant comparison that earns the word.

## Names ride stable IDs across round trips

A Fusion round trip that carries user names must never reassign copper to
different layer IDs: keep Fusion's display names mapped onto the *stable
KiCad layer ids* (Edge/FSilkS/BMask … fixed numbering) and reassign no
objects. If a name survives by relocating the copper, the round trip changed
the design, not the label — the failure mode every import-name rule above
exits toward. Measured in the sibling's `kicad_fusion_layer_names` work
(2026-11-02): names are kept by never touching object layers at all.
