# Routing a large multi-layer board from bare: the plan

The second playground after the two-layer one (`docs/findings.md`,
2026-11-03 sections): a six-layer industrial I/O controller, stripped of all
copper by `kfr review playground --strip-copper`, to be routed back by this
repository's tools and judged against the designer's own routed revision.

## The problem, measured on the stripped board

| | |
|---|---|
| copper layers | 6: top, inner 1-4, bottom |
| parts / pads / netted pads | 619 / 2075 / 1988 |
| removed by the strip | 11,825 tracks, 1,596 vias, 484 pours (4 keepout areas kept) |
| open connections (engine count) | **1,590** -- the DRC report lists only 499 (its cap) |
| non-silkscreen DRC on the bare board | 322 (baseline: routing must not add to it) |
| netclasses | 3, all 0.125 mm track / 0.125 mm clearance, via 0.6/0.3 |

The designer's stack convention (sibling project): inner 1 = ground plane,
inner 2 = power plane, inner 3/4 = signal layers that also carry ground pours,
top/bottom = components and escapes.

## What the two-layer board taught, applied here

1. **Pour plan before routing.** The 484 pours carry most ground and power
   connections; routing a bare board without them routes copper the planes
   own.  Step 0 restores the pour *outlines* from the source (strip with
   `keep_pours`), refills, and only then counts the real opens.
2. **Choose tools by test and by looking** (`skills/kicad-pcb/references/
   see-the-route.md`).  On the small board, KiCad's push-and-shove router link
   by link produced a designer-like bus; the general router produced a
   tangle.  Here both get a scoped trial on one region before either runs on
   the whole board.
3. **Layer roles are explicit.**  Signals on the inner signal layers and the
   component faces with planned via escapes; no signal on the plane layers
   (`routing-practice.md`: a plane layer is never in a signal search).
4. **Escape first.**  The MCU and the dense connector rows get their escapes
   planned and reserved before any long run (`skills/bga-fanout`).
5. **Measure quality, not just opens.**  Every accepted step is gated (opens
   fall, non-silk DRC <= baseline, no net splits) and scored
   (`verify/route_quality.py`: excess over the 45-degree reference, detours,
   loops, vias), and rendered for a look.
6. **Publish only improvements**, and log time per step (engineering event
   log) so the speed problem is measured, not guessed.

## Steps

| # | Step | Tool | Done when |
|---|---|---|---|
| 0 ✓ | Restore pour outlines, refill, count real opens — **1,129** with the 484 pours refilled (1,590 without) | `strip_copper(keep_pours=True)` + `boards.verify` | opens counted with planes present |
| 1 | Classify nets: plane-owned, power, critical (MCU escapes, differential), ordinary | profile JSON + DRC rows | every open row has a class |
| 2 ✓ | Native router on six layers: no adapter change needed (see Known gaps) | `native/pns` + `autoroute/pns.py` | a scoped trial routes on an inner layer with a via |
| 3 | Scoped trials on one connector bank: native router vs general router (per-layer directions) | `pns-links`, `autoroute` | rendered + measured; pick the tool |
| 4 | MCU / dense-part escapes, reserved | escape planner + native router | every escape reaches a routable corridor |
| 5 | Route by region, outside-in, with the chosen tool | `route-board` (profile per region) | opens per region at 0 or listed |
| 6 | Pour stitching, rip-up for stragglers | `stitch-islands`, `pns-ripup` | opens 0 or each remaining one diagnosed |
| 7 | Quality: loops, detours | `remove-loops`, `pns-shorten` | excess and detours compared with the designer's revision |
| 8 | Compare with the designer's routed revision, rendered and measured | `snapshot`, `route_quality` | a side-by-side review page |

## Known gaps before starting

- ~~The native adapter routes only between the top and bottom layers.~~ Not so,
  measured 2026-11-18: the adapter's layer pair is the through-via span, and a
  layer switch takes any copper layer. The two-layer assumption was on the
  Python side (now read from the board). `python -m kicad_fusion.autoroute.pns
  inner-trial <board> <work> In2.Cu` routed top → In2.Cu → top on this board in
  8 s, with 2 segments on In2.Cu.
- ~~The review header reports the DRC list count (capped at 499).~~ Fixed: it
  reports the engine count and says when the list is capped.
- The general router's per-layer directions are known to matter
  (`docs/findings.md`); for six layers they need setting per signal layer.
- Speed: a two-layer board took hours.  Targets per step are set after step 0
  from the event log, not before.
