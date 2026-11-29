# Software release generalisation review

Every software release requires this review before tagging or publishing. It is
separate from PCB fabrication approval. Passing unit tests is necessary evidence,
not proof that the repository is reusable. The release owner reviews the findings;
commit, tag and publication still require separate authorization.

## Scope and decision

Review the complete release candidate, including Python, browser assets, schemas,
configuration defaults, tools, tests, doctrine and the built distribution. Inspect
the cumulative changes since the previous released tag, then revisit the boundaries
below. For an initial release, inspect the whole tracked tree. Untracked local
worktrees and runtime caches are not release content.

Record the candidate commit, dirty-file hashes if any, software version, wheel
SHA256, tool versions, commands, exit codes and evidence locations. A report about
one candidate does not approve a later candidate: code, dependency or packaging
changes require the affected checks and reviewer decision to be renewed. Build the
final wheel from the approved clean commit and bind approval to that wheel hash.

Use **blocked** when findings remain and **not_verified** when required evidence
is missing. Release readiness requires every in-scope item to pass. Do not change
rules, remove checks, silently exclude failures or treat skipped tests as passes.
Any proposed scope reduction is an owner decision recorded with a reason; it is
not an agent workaround for a failure.

## Boundaries to inspect

| Boundary | Required evidence |
|---|---|
| Repository versus project data | No live project names, component values, notes, revision recipes, CAD, models, conversation history or reports embedded as reusable defaults. Neutral fixtures remain small and synthetic. |
| Machine versus project state | Executables and third-party runtime/plugin caches have explicit machine configuration. Project state contains conversations, attachments and design evidence. Check what agents actually create, not only the configuration file. |
| Input-driven operations | References, nets, layers, dimensions, connector contracts, paths and engineering decisions come from inputs. Exercise renamed references, multiple sheets/layers and different project roots. |
| Provider symmetry | KiCad and Fusion intake either preserve a change, explicitly reconcile it or reject it. Review native provenance, libraries, models, transforms and source rules; counts alone cannot prove parity. |
| Evidence and failures | Reports bind input bytes by hash. Changed inputs refuse reuse. Findings and unverified clauses remain visible; no code path turns them into success. |
| Project isolation | Two separate roots have independent queues, selections, attachments, caches and outputs where those are project state. New and existing projects both work; neither silently selects another project's files. |
| Distribution portability | The built artifact contains every required UI/resource file, including nested assets and licenses. Exercise an installation outside the checkout without editable imports or developer defaults. Declare external prerequisites explicitly. |
| Feature preservation | Verify the applicable UI controls in a browser, including empty states and failure cases. Test data sources and actions, not merely the presence of markup or source-code strings. |

## Repeatable checks

Run from the checkout and retain complete logs in ignored release-evidence storage:

```powershell
$env:PYTHONPATH = 'src;tests'
python -m unittest discover -s tests
python -m unittest tests.test_no_literals tests.test_doctrine_generic tests.test_no_project_data_in_tests tests.test_project_data
python -m kicad_fusion.cli --version
python -m pip --disable-pip-version-check wheel --no-deps --no-build-isolation --wheel-dir .tools/wheels .
```

Supply `KFR_PROJECT_TERMS_FILE` from outside the repository for the live-name
check. Its contents are project data; never commit that list to strengthen a test.
If it was absent, record that check as not verified. Existing token guards have
limited coverage: passing them does not establish semantic generalisation.

For each representative playground, run the existing data-only audit. Store its
full paths and findings with that playground's evidence, not in repository docs:

```powershell
python -m kicad_fusion.project_data audit --root <playground>
```

An exit of `5` is a finding. Do not retire tooling without the existing verified
archive procedure in [data-only projects](data-only-projects.md). Runtime caches
are not automatically exempt from the boundary merely because a provider created
them. Do not relocate authentication or conversation state blindly.

Run the installed-artifact regression explicitly (a normal suite skips it unless
an artifact is supplied):

```powershell
$env:KFR_RELEASE_WHEEL = '<absolute-path-to-built-wheel>'
python -m unittest tests.test_release_installation
```

This compares every packaged asset byte, checks canonical policy snapshots and
converts a neutral schematic from an extracted wheel outside the checkout.
Inspect the wheel with `python -m zipfile -l <wheel>`. Compare the complete resource
file set with the tracked resources, including `review/assets/viewer3d/`; verify
bytes, not just totals. Install the wheel with `python -m pip install --no-deps
--target <clean-package-directory> <wheel>` and run the declared supported commands
from another directory with `PYTHONPATH` pointing only to that installation.
Configure documented external dependencies explicitly. Check version, CLI help,
review rendering with 3D assets, and the CAD workflows claimed for the release.
A checkout-assisted command must be identified as such rather than passed off as
a standalone installed capability.

Run applicable native and browser checks from the repository's existing test
procedures. Use at least two neutral projects with differing identities and
structure for state isolation and input variation. Record which combinations of
OS, CAD engine and provider were actually tested. A Windows checkout run does not
qualify Linux, macOS or a clean installed environment.

## Required review record

Create one review record per release candidate under `docs/releases/`, containing:

- Candidate identity, distribution hash and scope.
- Findings with severity, exact code locations, reproducible trigger and expected behaviour.
- Check results, including skipped and not-verified capabilities.
- Required remedies and the release decision (blocked, not_verified or ready).
- Reviewer and owner approval references, only when actually supplied.

Project-specific CAD, chat or model evidence remains in its playground. The
repository record describes the reusable defect and points to the evidence role,
without copying live project identities or decisions.

See [the initial 0.2.0 review](releases/generalisation-0.2.0-review.md) for the first
application. This procedure is mandatory in [software versioning](versioning.md).
