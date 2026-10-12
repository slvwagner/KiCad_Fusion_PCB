# Checking documentation against the code as built

Worked reference for a doc-drift review — used when a repo's prose has fallen behind
its contents and you have been asked to correct it. Read-only until the last step, so
it is safe to run even in a repository someone else is actively editing.

## The distinction that decides everything

Two kinds of document, two opposite rules:

| Kind | Rule | Examples |
|---|---|---|
| **Current-state** | A claim the tree contradicts **is drift** — correct it | README "Status" / "Layout", an `AGENTS.md` pointer |
| **Forward-looking plan** | Naming unbuilt files is **correct** — leave it alone | `docs/plan.md` with phases, `← NEW` markers |

A plan that lists directories which do not exist yet is not wrong; that is what a plan
is for. Rewriting it into a description of today destroys its purpose. Conversely, a
README that presents a plan's targets as the current layout *is* wrong.

Getting this backwards produces damaging edits. One plan file referenced `skills/` and
`checks/registry.yaml`; both were absent, but the plan was explicitly phased and
forward-looking, so those were legitimate targets — the real drift was in the README,
which listed `skills/` as if it existed. Correct the README; leave the plan.

## Method: assert the claims, don't read for them

Extract every module and directory name the docs assert and test it against the tree
programmatically. Eyeballing reliably finds the first occurrence and misses the rest.

```python
readme = (REPO / "README.md").read_text()
plan   = (REPO / "docs" / "plan.md").read_text()

# 1. every name the docs now state must exist
for rel in ["ir/fusion.py", "ir/eagle_compat.py", "synth/design.py",
            "synth/connect.py", "emit/legacy_sch.py"]:
    assert (SRC / rel).is_file(), rel

# 2. the stale names must be gone from EVERY section, not just the one you edited
for stale in ["eagle.py", "eagle_sch.py"]:
    assert stale not in plan, stale

# 3. assert the absence claims too: directories described as missing really are,
#    and the doc actually names them as missing
assert not (REPO / "fab").exists() and not (REPO / "skills").exists()
assert "Not yet created" in readme and "`fab/`" in readme and "`skills/`" in readme
```

Step 2 is the one that earns its keep. A manual pass fixed `ir/eagle.py` in the
architecture block and left a second occurrence in the prose twenty lines above; only
the assertion found it. **Assume any stale name appears more than once.**

Do not assert that *every* filename in a plan block exists — that block is a plan, and
its unbuilt entries are intended.

## Before writing a rename down, read the module's own docstring

Two plan names were wrong, and the correct replacements were only obvious from the
modules themselves:

| Plan said | Actually is | Docstring evidence |
|---|---|---|
| `ir/eagle.py` | `ir/eagle_compat.py` | "Normalize a Fusion-written EAGLE document so KiCad's importer will read it" |
| `emit/eagle_sch.py` | `emit/legacy_sch.py` | "Convert an EAGLE/Fusion schematic to a KiCad project" |

Never infer a replacement from the filename pattern alone, and never from what the old
name implies the module did.

## Stale status claims need the repo's own evidence, not your reading

A "Not yet built: …" list can be wrong in its middle. One such list still named
"placement that is pleasant to read" as unbuilt, while the module's docstring recorded
that fix as measured-and-done and the repo's `docs/findings.md` had a whole section on
it. Two internal sources agreeing against the README is the evidence — not your opinion
of the code, and not a hunch about what "pleasant" means.

When you drop such a claim, point the reader at where the work *is* recorded.

## Style: don't introduce drift while fixing drift

- **Match the file's existing wrap width.** Measure the longest line before and after,
  and measure it on `git show HEAD:<file>` too, so you can distinguish pre-existing long
  lines from ones you added:

  ```bash
  awk '{ if (length($0) > m) m = length($0) } END { print m }' docs/plan.md
  git show HEAD:docs/plan.md | awk '{ if (length($0) > m) m = length($0) } END { print m }'
  ```

- A replacement that merges two short lines can leave one very long line. Re-wrap it
  rather than leaving the file inconsistent.
- Prefer minimal, targeted edits over rewriting a block — a reviewer should see exactly
  which claim changed.
- Dropping a stale phase tag (`(phase 3)` on a shipped module) is a fix; dropping the
  whole entry is not. Keep the structure, correct the content.

## Reporting

Report per claim, not per file: what the doc said, what the tree holds, what you
changed. If you are working in a repo another agent owns, see the parent skill
(`concurrent-agent-repo-work`) for the write, no-trace and commit hazards — and run
this check as a throwaway script (`hermes-verify-` prefix in the OS temp dir, deleted
when done; see `test-harness-hygiene` for that discipline).
