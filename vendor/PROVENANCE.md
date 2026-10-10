# Provenance

Where the code and knowledge in this repository came from.

Everything listed here originates in `D:\Projects\MotionController_teensy_4.1`
(the "source project"). Recorded against:

    commit  7eec3d5613295ff6317772a0f9c9436221224a6e
    date    2026-10-10T17:57:56+02:00

Hashes are the first 16 hex characters of the sha256 of each source file at that
commit. Re-check before trusting a row:

    sha256sum <path>

## Why this file exists

The source project's 190 commits contain both the best and the worst of what we
have. The best is a proof discipline and ~2,900 lines of field manual; the worst
is ~290 one-off scripts (`apply_*`, `diagnose_*`, `finish_*`, `_2026*`) with
module-level constants that encode one board's topology and cannot be reused.
Separating those two is the whole point of this repository, and a claim of
separation is worthless without a record. This is that record.

## Adopted into `src/` (behaviour copied, adapted for this package)

| Source | Here | Source sha256 | Notes |
|---|---|---|---|
| `hardware/tools/cad_io.py` | `src/kicad_fusion/io.py` | `7554a37c29836ce8` | Logic unchanged: temp file + `replace`, no-op on identical bytes, concurrent-edit assertion, Windows `EACCES`/`EINVAL`/`EBUSY` retry. Added typing, chunked hashing neighbours, and `write_json`. |

The source file has no coupling to any board, so it is adopted rather than
vendored behind an adapter — an adapter for 38 lines would be ceremony.

## To be extracted (planned, not yet copied)

Listed so the intent is on record and a reader can check progress. All paths are
relative to the source project root.

| Source | Source sha256 | Target | Phase |
|---|---|---|---|
| `hardware/tools/kicad_schematic_export.py` | `1b99cf95bce3b38a` | split into `emit/kicad_sch.py` (the reverse-engineered sheet grammar), `ir/eagle.py`, `verify/parity.py` | 2 |
| `hardware/tools/native_geometry.py` | `9d21cc722223b60c` | `ir/eagle.py` + `verify/geometry.py` | 1 |
| `hardware/tools/filled_connectivity.py` | `b51931c12c2c311d` | `verify/connectivity.py` | 1 |
| `hardware/tools/connectivity_regressions.py` | `72e65fed66f208a6` | `verify/regressions.py` | 1 |
| `hardware/tools/run_kicad_headless.py` | `94b69fd7f8faf900` | `kicad_run.py` (config paths must stop being repo-root-relative) | 1 |
| `hardware/tools/check_native_drc.py` | `8960aa586e523419` | `verify/drc.py` | 1 |
| `hardware/tools/native_schematic.py` | `a547d7387d3f2f5f` | `synth/wire.py` (the A\* router: turn cost 2, foreign-net crossing 12) | 3 |
| `hardware/tools/pcb_cpsat_backend.py` | `8ddbb0200424d6db` | `synth/placer_cpsat.py` (optional backend) | 6 |
| `hardware/skills/kicad-pcb/SKILL.md` | `69727c3e2b48ec90` | `skills/kicad-pcb/` | 0 |

## Deliberately not carried over

- **The ~290 campaign scripts.** `route_*_2026*`, `apply_*`, `diagnose_*`,
  `finish_*`, `repack_*`. They encode one board's nets and millimetre
  coordinates. The *patterns* transfer; the code does not.
- **`return_kicad_board_to_eagle.py`.** Not reusable as-is and not to be
  described as working: it is tested only against synthetic fixtures, has never
  been run on the real board, and its output is a legacy EAGLE stem that is not
  bridged to the native `.f3z` the Fusion upload path requires. Revisit in
  Phase 5 behind exit code 6.
- **`build_native_drc_copy.py` and `link_kicad_project.py`.** Version-locked to
  KiCad 9.0.7 and EAGLE-shaped. The two ideas worth keeping — content-fingerprinted
  footprint cataloging, and a post-hoc "geometry did not change" assertion — are
  reimplemented rather than copied.

## Note on the netlist fixtures

`tests/fixtures/root-netlist-{9,10,resaved}.xml` are copies of real output from
the source project at the commit above:

    hardware/KiCad/wagniusMotion_RT1062_20261010/verification/

504 nets, 2071 nodes, 564 components. They are kept because the oracle needs a
real, full-scale input to be worth anything, and because they carry evidence no
synthetic fixture can: the same design netlisted by KiCad 9.0.7, KiCad 10.0.6,
and a KiCad-10 resave, which our `parity` command proves identical.
