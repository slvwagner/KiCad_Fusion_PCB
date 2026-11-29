# Generalisation review: 0.2.0 candidate `c21c32d`

Date: 2026-11-29. Reviewer: Claude (agent), at the owner's request to prepare the
release. Follows [the first 0.2.0 review](generalisation-0.2.0-review.md), whose
findings GR-001 to GR-003 were remediated before this candidate. This is a review
record, not release authorization: no tag or publication was performed, and each
needs the owner's separate authorization.

## Candidate

| Item | Value |
|---|---|
| Code commit | `c21c32d683bf635844bd19c639cec66f4d829902` (clean tracked working tree) |
| Version | `0.2.0` (`kfr --version` → `kfr 0.2.0`) |
| Wheel | `kicad_fusion-0.2.0-py3-none-any.whl`, SHA256 `d6d002ef8f60d8283922bc3387af82bd76d7dff8f1b657418e8a0fb94d2106f1` |
| Wheel content digest | `cb607693d3a0805396af5efbc4561d1e8e20c856e2c3940035bd9540b950ee24` |
| Platform tested | Windows 11 Pro 10.0.26300, Python 3.11.15, pip 24.0, KiCad 10.0.6 |

The wheel build is not byte-reproducible: two builds of the same commit hold the same
292 members with identical bytes but different zip timestamps, so the file hash
differs per build. The **content digest** is therefore recorded as well: sha256 over
the sorted lines `<member> <sha256 of member bytes>` for every member except
`RECORD`. A rebuilt wheel is the reviewed artifact when its content digest matches;
the file hash above binds the one wheel this review inspected.

The commit adding this record changes documentation only, none of which is in the
wheel; a wheel built from it must reproduce the content digest above.

## Check results

Logs are kept in the ignored `.tools/release-0.2.0-c21c32d/`, not in the release payload.

| Check | Command (from the checkout, `PYTHONPATH=src;tests`) | Result |
|---|---|---|
| Default suite | `python -m unittest discover -s tests` | exit 0; 2,541 tests, OK, 122 skipped |
| Suite with native KiCad | same, `KFR_KICAD_ROOT` set to KiCad 10.0.6 | exit 0; 2,541 tests, OK, 41 skipped |
| Literal, doctrine, test-data, project-data guards | `python -m unittest tests.test_no_literals tests.test_doctrine_generic tests.test_no_project_data_in_tests tests.test_project_data` | exit 0; 15 tests OK |
| Live project-term scan | the same guard with `KFR_PROJECT_TERMS_FILE` from outside the repository (two owner-held lists: the reviewed list and a fresh list from two playgrounds) | exit 0 for both lists |
| Wheel build | `python -m pip wheel --no-deps --no-build-isolation` | exit 0 |
| Installed-artifact regression | `KFR_RELEASE_WHEEL=<wheel> python -m unittest tests.test_release_installation` | exit 0; 3 tests OK (asset bytes, policy snapshots, neutral schematic conversion outside the checkout) |
| Installation outside the checkout | `pip install --no-deps --target <dir> <wheel>`; from another directory with only that directory on `PYTHONPATH`: `kfr --version`, `kfr --help` | `kfr 0.2.0`; help lists every subcommand; package imported from the installation |
| Playground data-only audit | `python -m kicad_fusion.project_data audit --root <playground>`, two playgrounds | exit 0 for both |
| Browser tests (node 24.16.0 + Chrome) | `KFR_BROWSER_TESTS=1 python -m unittest tests.test_page_tools tests.test_review_board_browser tests.test_review_browser tests.test_review_gate_pages_browser` | exit 0; 58 tests OK, none skipped |
| Real Fusion archive read | `KFR_REAL_ARCHIVE=<a playground's .f3z> python -m unittest tests.test_fusion.RealArchiveTest` | exit 0 |

Since the first review the live-name check has become runnable and has passed. The
candidate removes the last live project names from `src/` and `tests/`. The candidate
collector `kicad_fusion.review.live_terms` keeps every net name. The scan matches terms
shorter than four characters as whole tokens only, so short net names are caught
without false hits inside longer words. Matching for longer terms is unchanged.

The two-project isolation test (`tests/test_two_project_isolation.py`) passes in the
suite. It uses synthetic projects and a fake agent, so it does not count as the native
end-to-end matrix below.

## Findings

No new findings in the checks above. GR-001 to GR-003 stay remediated: the
installed-artifact test, the outside installation and the two audits all pass.

## Not verified

The owner decided on 2026-11-29 to wait for full qualification. The following release
evidence is still missing, so it is **not_verified** rather than passed:

- **Platforms.** Only Windows 11 was exercised. The supported platforms have not been
  declared; that decision is the owner's.
- **Native Fusion round trip.** Neither Fusion intake nor regeneration was run against
  this candidate; it needs the owner's Fusion session.
- **Native two-project end-to-end matrix.** Native KiCad sessions, real agent turns,
  attachments, design updates and publication across two projects have not been run.
- **Browser feature check beyond the automated tests.** The 58 browser tests ran and
  passed. A hands-on pass through every review and EPDP control has not been done for
  this candidate, including empty and failure states.
- **Tests skipped in the KiCad-enabled run.** That run skipped 41 tests (reasons in
  `suite-kicad-v.log`). 32 browser tests, the installed-artifact test, the real-archive
  test and the live-name check were then run on their own (rows above). Six remain
  unrun, and none of them counts as a pass:
  - five parity-corpus tests, which need `KFR_PARITY_CORPUS` (no neutral netlist corpus
    is available);
  - one fabrication-outline STEP test, which needs `KFR_FABOUT_TEST_STEP`.

## Decision

**not_verified.** No finding blocks this candidate. Release still needs the
missing evidence listed above, unless the owner records a narrower release scope
with a reason. Until then the owner's decision stands, and tagging and publication
are not authorized.
