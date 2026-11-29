# Generalisation review: 0.2.0 candidate

Date: 2026-11-28. Reviewer: Codex. Candidate:
`7252b68f4ce834f8ccccb5d33099f6b3fad899f2`, version `0.2.0`, clean tracked
working tree at inspection. This is a review record, not release authorization.

**Original decision: blocked.** The checkout has useful generalisation guards, but the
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

## Remediation evidence — 2026-11-29

The three concrete findings above have been addressed in the working tree:

- **GR-001:** wheel package data now includes the full nested viewer resource tree.
  The installed-artifact test compares every asset byte, including source records
  and licenses; it passes.
- **GR-002:** the converter, geometry helper and hierarchy validator are adopted
  into the package with provenance, package-relative imports and neutral defaults.
  Normal conversion imports nothing from the frozen archive. Toolchain and
  fabrication-registry snapshots ship with the wheel; tests require exact byte
  agreement with their canonical repository files. Installed tool caches use a
  machine directory, not the Python installation. An isolated wheel successfully
  converts a neutral schematic without the checkout.
- **GR-003:** native chat data remains in the playground while a separate machine
  runtime owns tooling. The new runtime was signed in through the native CLI;
  existing credentials were not copied. The sampled project's old tooling was
  archived and its copies verified before retirement. Its data-only audit now
  passes, and all native data-directory links resolve into the project. Detailed
  migration evidence and recovery-archive hash are retained with that project.

Validation: full suite **2,521 tests, OK, 120 skipped**; six native KiCad converter
checks passed. Final focused tests (installed artifact, runtime boundary and
literal/doctrine guards): **17 passed**. The installed-artifact test is explicitly
enabled with `KFR_RELEASE_WHEEL`, not silently counted as an optional skip.

Remediated wheel SHA256: `c9abe7c90d5f946308a0f22ebc649688aab45710baef1b014af9ce996a209d02`.
This artifact was built from an uncommitted working tree. It is engineering
evidence, not a tagged release. The final clean candidate must be rebuilt and
reviewed, and the cross-platform/full-provider qualification and live-term scan
listed above remain **not_verified**. Fixing these findings does not authorize
release or turn those missing checks into passes.

## Owner release decision — 2026-11-29

The owner explicitly chose **wait for full qualification**, declining a
Windows-only preview with reduced scope. Release 0.2.0 remains **blocked**; no
release tag or publication is authorized until that qualification is complete.

Outstanding evidence includes:

- A final clean candidate and rebuilt wheel, with its exact hashes and complete
  release notes; the current remediation artifacts came from a working tree.
- Native KiCad/Fusion intake and regeneration checks covering the claimed CAD,
  library and 3D preservation, including documented unsupported cases.
- Cross-platform execution evidence for the declared supported platforms.
- A two-project end-to-end isolation matrix covering native sessions, chat queues,
  attachments, design updates and output publication.
- The external live-project-term scan, which was previously skipped.
- Review and disposition of other known open findings relevant to release scope.

Do not substitute passing synthetic tests, the sampled playground migration or
Windows-only checks for this evidence. The three corrected generalisation
findings do not by themselves establish full release readiness.
