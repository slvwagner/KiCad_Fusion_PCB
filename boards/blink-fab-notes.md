# Fabrication notes -- blink

The designer's fabrication intent for the acceptance slice. The gate's F9
clause checks that this file, stated here by hand and named from the spec,
travels with the export set; the pipeline must never write it on its own.

## Stack and finish

- 2 copper layers (F.Cu, B.Cu), 1.6 mm board thickness
- surface finish: lead-free HASL (prototype toy; ENIG not required)
- solder mask: green, both sides
- silkscreen: white, top and bottom

## Rules as designed

- clearance 0.125 mm, track width 0.125 mm -- relax neither to fit a route
- no impedance requirements; LED and supply only

## Assembly

- hand-soldered prototype; no pick-and-place order implied
