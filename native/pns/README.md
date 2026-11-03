# Native KiCad push-and-shove adapter

`pns_route_probe.cpp` drives KiCad 10.0.6's own C++ router (`pnsrouter`):
one same-net pad pair per process, in `shove` or `walkaround` mode, shoving
only the nets the request names as movable. It also exposes KiCad's native
`PNS::OPTIMIZER` on one existing track chain (`"operation": "optimize_chain"`).
The algorithms are upstream and unmodified; this file is the adapter only.

Provenance and licence: ported verbatim from the sibling project's adapter
(see `vendor/PROVENANCE.md`); GPL-3.0-or-later, because its item conversion
follows KiCad's `pcbnew/router/pns_kicad_iface.cpp`.

Build (WSL Ubuntu 24.04, KiCad build dependencies installed) and run are
driven from the repository: `python -m kicad_fusion.autoroute.pns build` and
`kicad_fusion.autoroute.pns.route`. The source archive is pinned in
`toolchain.json`; binaries never enter Git.
