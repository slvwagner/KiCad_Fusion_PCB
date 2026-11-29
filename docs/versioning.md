# Software versioning

The initial software version is **0.1.0**. The sole source of its value is
`__version__` in `src/kicad_fusion/__init__.py`. Setuptools reads this value for
package metadata; the existing `kfr --version` command reads the same value.
Do not add a second version literal to `pyproject.toml` or generated UI code.

## Choosing the next version

Use `MAJOR.MINOR.PATCH`:

- Patch: compatible bug fixes and maintenance, for example 0.1.0 → 0.1.1.
- Minor: new functionality, for example 0.1.1 → 0.2.0. During 0.x development,
  incompatible changes also require a minor bump and an explicit migration note.
- Major: incompatible changes once a stable 1.0 API has been declared.

A commit is an exact code revision, not automatically a new software version.
Group changes under the version's `unreleased` heading in `CHANGELOG.md` until a release is prepared.
Describe observable behavior, fixes and any migration requirements.

## Preparing and releasing

1. Update `__version__` to the selected version (keep 0.1.0 for the first release).
2. Move the relevant unreleased notes into the version's changelog section. When
   releasing 0.1.0, replace “not yet tagged” with the actual release date.
3. Run the default suite from this checkout. In PowerShell:

   ```powershell
   $env:PYTHONPATH = 'src'
   python -m unittest discover -s tests
   python -m kicad_fusion.cli --version
   python -m pip wheel --no-deps --no-build-isolation --wheel-dir .tools/wheels .
   ```

   Check that the wheel's version agrees with the CLI. Record failures and
   skipped optional checks honestly; run the applicable optional checks for the
   change. Do not call a failed or unverified check a pass.
4. Complete the mandatory [generalisation review](generalisation-review.md) for
   the candidate and built distribution. Record findings, skipped checks and
   evidence under `docs/releases/`. Resolve blockers and obtain the release
   owner's review before tagging; a passing unit suite is not a substitute.
5. Review the diff and commit the release preparation when explicitly authorized.
6. With a clean tracked working tree and explicit authorization to tag, create an
   annotated tag on that release commit. For the first release:

   ```powershell
   git tag -a v0.1.0 -m "Release 0.1.0"
   ```

7. Push the commit and tag only when explicitly authorized. Never move an existing
   release tag; corrections receive a new version.

For an editable checkout, record `git rev-parse HEAD` and `git status --short`
alongside `kfr --version` when reporting a problem. Uncommitted changes mean the
version and commit alone do not identify the running bytes. An installed wheel
does not require Git to report its version.

Software versions are separate from CAD format versions, JSON schema versions,
ground-truth revisions and hardware revisions. Do not bump those merely because
the software version changes. Generated project artifacts and their history stay
in the playground; reusable versioning configuration and documentation live here.
