# Generated board review

The repository generates the board view, findings queue and downloads from the
project's bound inputs. The playground holds CAD, configuration and generated
evidence; reusable Python, JavaScript and templates remain in this checkout.
No package name, reference designator or project path is required by the fixes.

With KiCad configured as described in the README, rebuild and serve a playground:

```powershell
$env:PYTHONPATH='src'
python -m kicad_fusion.cli review refresh --root <playground>
python -m kicad_fusion.cli review verify --root <playground>
python -m kicad_fusion.cli review serve --root <playground> --port <port>
```

`review refresh` publishes the review artifacts. A successful publication is not
a clean DRC result or manufacturing approval: inspect the gate checks and findings.
Use `--prepare-only` to build a candidate without moving the current-review pointer.

## Display controls and pad geometry

Top/Bottom, X-ray, opposite-face opacity, Fit board and zoom share one toolbar
above the drawing. The Layers & pours panel controls pads, bodies, silkscreen,
drills and copper overlays. X-ray makes bodies translucent on both faces;
otherwise a body outline can obscure covered pads. These are display preferences.

Pad centres use the footprint transform; pad shapes use KiCad's stored absolute
board angle. This applies to every footprint, including rotated back-side parts.
Assembly graphics and click targets appear on their mounted face, while copper
and holes follow their own layers. No CAD geometry or electrical rules change.

## Native findings

Every declared `fresh_drc` check retains its full report and supplies review rows
for violations, unconnected items and schematic-parity findings. The queue offers
native type filters, selection, assignments, Ignore/Restore and evidence download.
An Ignore decision is review state, not an ERC/DRC exclusion or waiver.

Violation counts and affected-item counts are separate. Duplicates and unfamiliar
native types remain represented. Known engine truncation caps are disclosed as
lower bounds. An absent findings report is explicitly unavailable; it does not
mean the board passed. Reports are hashed into the preparation manifest and
bound to the board bytes. Execution timestamps are omitted from normalized DRC
downloads so equal-input reports remain stable; native result records are retained.

Native object UUIDs identify references and layers without relying on translated
description text. Markers locate the engine's reported items. They do not infer
the exact clearance-conflict point. Unsupported coordinate units and zone-island
locations remain unverified and have no invented navigation target. Component
and schematic task queues retain their separate identities.

## Verification

```powershell
$env:PYTHONPATH='src'
python -m unittest tests.test_no_literals tests.test_review_pad_visibility tests.test_review_drc_findings
node tests/browser/probe_pad_visibility.mjs <served-url> <evidence-directory> <reference> [more-references]
node tests/browser/test_review_board_browser.mjs <served-url> --out-dir <evidence-directory>
```

Set `KFR_KICAD_ROOT` to include the native pad-bounds oracle. Browser probes use
an isolated Chrome profile (`CHROME_PATH` can override the executable), actual
mouse clicks for the toolbar, screenshot pixels for pad visibility, and complete
record multisets for DRC evidence. The optional `--task-actions` argument belongs
only on a test server with a disposable `TaskStore`; it changes assignments and
Ignore/Restore state. Read-only probes can use the user's served review.

The diagnoses and measured regressions are recorded in [findings.md](findings.md).
