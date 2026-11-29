# Generalisation review: 0.2.0 candidate

Date: 2026-11-28. Reviewer: Codex. Candidate:
`7252b68f4ce834f8ccccb5d33099f6b3fad899f2`, version `0.2.0`, clean tracked
working tree at inspection. This is a review record, not release authorization.

**Decision: blocked.** The checkout has useful generalisation guards, but the
built distribution and runtime-state boundary have unresolved findings. No tag
or publication was performed. The documentation added by this review is outside
the inspected candidate and must be included in the final release review.

## Findings

### GR-001 — High: nested 3D resources are absent from the wheel

`pyproject.toml` includes `review/assets/*` but not its `viewer3d` subtree.
The wheel omitted all 12 files in that subtree, including the viewer, loaders,
styles, third-party runtime, source record and license. `review/page.py` loads
those files when generating a review containing 3D evidence.

Reproduction: build the wheel, extract/install it in an empty temporary directory,
set `PYTHONPATH` to that installation only, and from outside the checkout run:

```python
from kicad_fusion.review import page
page._load('viewer3d/board3d_style.css')
```

Observed: `FileNotFoundError`. Remedy: package the full required resource tree and
add an installed-artifact regression, including nested resources and licenses.

### GR-002 — Medium: installed capabilities still require checkout resources

`emit/legacy_sch.py:legacy_directory()` defaults to a `vendor/legacy` directory
outside the installed package. `toolchain.py:_record()` defaults to a repository
`toolchain.json` that is absent from the wheel. Both failed in the isolated wheel
experiment. The fabrication CLI also defaults to a checkout `checks/registry.yaml`.

The legacy and toolchain paths have explicit environment overrides, so this is
not a claim that those operations can never run installed. The release contract
must either ship the required resources or document and verify those external
prerequisites. An editable checkout alone does not qualify the wheel. The dynamic
legacy converter import also needs reconciliation with AGENTS.md's current rule
that nothing in `src/` imports from `vendor/`; do not silently weaken that rule.

### GR-003 — Medium: project-local agent state also accumulates tooling

`review/codex_chat.py` places the entire `CODEX_HOME` under the project to preserve
conversation isolation. A sampled project's existing data-only audit returned
findings for downloaded plugin and system-skill code beneath that home. The
sample-specific inventory and hashes belong with the playground evidence.

Remedy: establish and test a supported separation between project-owned
conversation/attachment data and machine-owned provider tooling. Keep credentials
and session identities intact. Existing caches need the verified archival process
before retirement; excluding those paths from the audit would hide the violation.

## Evidence and limits

| Check | Result |
|---|---|
| Default suite | 2,514 tests; OK, 120 skipped; 118.083 seconds |
| Literal, doctrine, test-data and project-audit guards | 15 tests; OK, one skipped |
| Live project-term scan | not_verified: no external terms file supplied |
| Wheel build | Passed; metadata version 0.2.0 |
| Wheel resource comparison | Findings: 12 nested viewer files missing |
| Isolated wheel 3D resource load | Failed with missing asset |
| Isolated legacy/toolchain default lookup | Failed with missing external resources |
| Representative playground data-only audit | Findings; executable/plugin caches present |
| Full installed native KiCad/Fusion round trip | not_verified in this review |
| Cross-platform and two-project end-to-end isolation matrix | not_verified in this review |

Wheel reviewed: `kicad_fusion-0.2.0-py3-none-any.whl`, SHA256
`b3dcb4492624f26cc613ed5e8d6973f9b8794f7bc758c82e7e1a546106ba6717`.
Local logs and wheel are retained under `.tools/generalisation-*`; they are not
tracked release payload. A final release must retain evidence for its own bytes.

Source hashes used for the findings:

| File | SHA256 |
|---|---|
| `pyproject.toml` | `05f9c28fc79eadc43329e7f110f49ff968475f009105ef7afc48bb544308e018` |
| `src/kicad_fusion/emit/legacy_sch.py` | `ccebfa867bede7320d14de097c08fbf3dad3e0fed95a9e0b6a90a2ca25389216` |
| `src/kicad_fusion/toolchain.py` | `d07149342be5785b0c9c2f637461af5d27cb6b3fb51867dd739642d1a27228e8` |
| `src/kicad_fusion/review/codex_chat.py` | `743a708c7e2393bc8851da68c3128962c9e5602e460047a0a58b27182f0f5fbd` |

## Release follow-up

Resolve GR-001 through GR-003, rerun the affected checks against the final clean
candidate and its built artifact, and complete the missing release-scope evidence.
The [generalisation procedure](../generalisation-review.md) is required for this
and subsequent software releases. These findings are not automatically waived by
a passing unit suite or by committing this report.
