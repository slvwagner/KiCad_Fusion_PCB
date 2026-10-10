# KiCad_Fusion_routing

KiCad and Fusion 360 workflow for PCB routing.

## Overview

_Describe the board(s) in this repo, the target process, and how the KiCad
schematic/layout and the Fusion 360 mechanical model relate to each other._

## Requirements

- [KiCad](https://www.kicad.org/download/) — version: _e.g. 9.x_
- [Autodesk Fusion 360](https://www.autodesk.com/products/fusion-360/)
- Fusion 360 KiCad integration — if using ECAD/MCAD round-trip sync

## Layout

```
.
├── *.kicad_pro        # KiCad project file
├── *.kicad_sch        # Schematic
├── *.kicad_pcb        # PCB layout
├── *.kicad_sym        # Local symbol library (if any)
├── *.pretty/          # Local footprint library (if any)
└── fusion/            # Fusion 360 exports / 3D models (if any)
```

## Workflow

1. Open the project in KiCad.
2. _Routing / ECAD-MCAD sync steps._
3. _Export and verification steps._

## Notes

- KiCad autosaves, backups, and `fp-info-cache` are gitignored — see `.gitignore`.
- Commit the `.kicad_pro`, `.kicad_sch`, and `.kicad_pcb` files: they are the
  project source of truth and are plain text, so they diff cleanly.
