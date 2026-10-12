---
name: git-repo-integrity
description: "Use when git line endings or hashes diverge from HEAD."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [git, line-endings, crlf, gitattributes, hashing, provenance, windows]
    related_skills: [motioncontroller-verification, github-repo-management]
---

# Git repository integrity

Use this when the working tree and what git actually committed disagree in ways `git status` hides:
`warning: LF will be replaced by CRLF`, a recorded sha256 that will not verify, a determinism or
"byte-identical output" claim, or a repo whose evidence is hash-bound (`vendor/PROVENANCE.md`-style
ledgers, snapshot manifests, provenance tables).

## The failure this exists for

`core.autocrlf=true` — often set **system-wide**, invisible from inside the repo — hands out CRLF
working copies while the committed blobs stay LF. `git status` still reports **clean**, because git
normalizes both sides for comparison. So the repo looks healthy while every working-tree file
hashes differently from what is committed, and anything that re-hashes a file to check it
(provenance re-verification, snapshot binding, reproducibility gates) is quietly checking the wrong
bytes.

## Diagnose

```bash
git config --show-origin --get core.autocrlf     # which config file sets it
git ls-files --eol                               # i/<eol>  w/<eol>  attr/<attrs>  <path>
```

`git ls-files --eol` is the instrument: `i/` is the index, `w/` the working tree. Many files at
`i/lf w/crlf` is the split. **An all-LF index means no renormalization is needed** — only the
working tree has drifted.

Confirm the property directly; this is the check that matters:

```bash
echo -n "blob:     "; git cat-file blob HEAD:<path> | sha256sum
echo -n "worktree: "; sha256sum <path>          # differing hashes = the split is real
```

## Fix

1. Add `.gitattributes` at the repo root, pattern and attributes on **one** line each.

   ```
   * text=auto            # base: detect text vs binary, force nothing
   *.py    text eol=lf    # source: normalise, and pin the working tree
   *.md    text eol=lf
   vendor/**   -text      # hash-bound evidence: never rewrite a byte
   *.kicad_sch -text
   *.f3z       binary
   ```

   **Split the rules by role — a single blanket line is the wrong shape.** `eol=lf` rather than
   `text=auto` alone for *source*, so the working tree is *specified* and not left to each machine's
   gitconfig. `text=auto` still detects and skips binaries.

   **`eol=lf` on *evidence* is the trap.** It rewrites line endings on checkout, and on a file whose
   sha256 a ledger or manifest records that changes the very bytes under test — so the hash-binding
   breaks *because of* the rule meant to protect deterministic files. Mark anything hash-bound
   `-text` (preserved exactly, still diffable) or `binary` (the macro `-diff -merge -text`).

   Two further attributes, from repos that hash what they ship:

   - `whitespace=cr-at-eol` — accept a *native* CRLF exporter output instead of reporting it as a
     whitespace error, while still preserving those bytes.
   - `whitespace=-trailing-space` — supplied CAD XML often carries intentional trailing spaces that
     must survive a checkout.

   A blanket `* text=auto eol=lf` looks right on a source-only repo and is **wrong** on a repo that
   binds evidence by hash. Decide per path by asking whether the file's bytes are *checked*. Mature
   examples enumerate paths (224 and 316 lines respectively in the two repos this came from), each
   with a comment saying which manifest hashes it.

2. Bring the existing working tree into line — this is not one command; see the pitfalls.

3. Verify: `git check-attr text eol -- <path>` must report `text: auto` and `eol: lf`, and
   `git status` must show **no new modifications**. Once the attribute is in place git normalizes
   for comparison, so files still CRLF on disk correctly do *not* appear modified.

## Pitfalls

- **A `.gitattributes` line with no attributes does nothing, silently.** A bare `*` on one line and
  `text=auto eol=lf` on the next sets *nothing* — the second line parses as a pattern named
  `text=auto`. Pattern and attributes must share one line. The failure is invisible; only
  `git check-attr` catches it. Never assume the file took effect.
- **`git checkout -- <paths>` does not rewrite a file whose stat still matches the index.** It
  no-ops and the CRLF survives. Force the rewrite with `rm <paths> && git checkout -- <paths>`.
  Safe for unmodified files (their content is in the index); **never** for a file with uncommitted
  work.
- **`git ls-files --eol`'s attr column contains a space** (`attr/text=auto eol=lf`), so awk field
  indices shift and `$4` is not the path. Use `$NF`.
- **`git add --renormalize .` is a whole-tree rewrite.** It touches every path, including other
  people's uncommitted work. If the index is already LF you do not need it.
- **Fixing the working tree is cosmetic unless the blobs change.** The committed content is
  unaffected by any of this; what you are repairing is the ability to *hash-check* files locally.
- **`git check-attr` shows the pattern that *set* an attribute, not which one wins.** Mark a path
  `-text` and it may still print `eol: lf`, inherited from an earlier `*.py text eol=lf` line,
  because unsetting `text` does not unset `eol` — so it looks as though your evidence rule never
  took effect. In practice `-text` **does** win (a `-text` file keeps CRLF in its blob while a
  source file is normalised to LF), but `check-attr` will not tell you that, and reasoning from the
  docs is not evidence. Settle it in a **throwaway repo** — `git init`, set `core.autocrlf true`,
  copy in the same attribute lines, add one CRLF file per class, `git add`, then read the blobs:
  `git cat-file blob :<path> | od -c`. Two minutes, definitive, and it beats arguing precedence.
  Do this whenever attribute *ordering* decides whether recorded hashes survive a checkout.

## Don't disturb a working tree someone else owns

Another agent, a colleague, or a background job may be editing the repo **right now**. Then:

- **Read, do not write.** Take a snapshot and report it. If a change is wanted anyway, write only
  what is asked, and say that you are writing into a live tree.
- **Compute the exclusion set programmatically** — never hand-pick paths. The pattern that works
  is the set from `git ls-files` minus the set from `git status --porcelain`; print both sets so the
  decision is auditable.
- **Leave your changes uncommitted and say so**, and flag the hazard that their next `git add -A`
  will sweep your files into their commit. Offer to commit your paths separately so histories stay
  clean.
- **Expect the tree to move under you.** In the session this skill came from, a file was renamed
  mid-review. Re-read state before reporting it, and label a result a snapshot rather than current.

## When reviewing docs for drift

Separate **drift** from **plan targets**: a forward-looking plan document may legitimately name
things that do not exist yet, so verify against which file you are reading. A README presenting
"current layout" must match the tree; a `plan.md` organised in phases need not. Extract the names
the docs assert (module names, directories) and check them programmatically rather than by eye — the
check will find occurrences you missed; a single `grep` missed a second one in practice.

## Using an integrity sweep as evidence

- **Prefer one sweeping assertion over sampling.** For every tracked file whose working copy is
  unmodified, assert `sha256(worktree) == sha256(git cat-file blob HEAD:<path>)`. Cheap, and it
  catches line-ending drift, a stale checkout and index/worktree divergence together. Exclude
  legitimately-modified files and **name them in the output** rather than skipping them silently.
  `scripts/verify_hash_binding.py` does exactly this.
- **Control the environment before you claim a result.** Shell state persists across calls in an
  agent session, so a check you believe is cheap can silently run an expensive path — measured:
  a re-run believed to be a 0.6 s fast tier took 208 s because an exported variable from an earlier
  command was still live and enabled a heavier tier. Set or clear env explicitly around any command
  used as evidence, and report the tier you *actually* ran, not the one you intended.
- **Do not re-run a long suite on bytes that have not moved** since it last passed. Say so, and run
  the cheap invariants instead.
- **Uncommitted changes re-trigger an agent's verification review indefinitely.** Verification
  cannot clear it — the ledger is keyed on changed-but-uncommitted paths. If the changes are meant
  to stay, commit them or state plainly why not; otherwise each cycle costs a turn and yields
  nothing new.
- **For a path outside version control the loop is unfixable, and the right move is to say so.** A
  script in a non-repo directory (a Hermes `scripts/` folder, a loose config, a temp path) can never
  have its entry retired, because no commit can ever contain it. Diagnose it in one command —
  `git rev-parse --show-toplevel` from the file's directory — then stop. Report that the flag cannot
  clear itself, separate paths that are committed-and-driftless from those outside any repo, and
  re-run only the cheap invariants. Repeating a long check on bytes that have not moved, in order to
  satisfy a ledger that cannot be satisfied, is the failure mode rather than the remedy.
- **A residue/self-check must exclude the script doing the checking.** A sweep that globs its own
  scratch prefix (`hermes-verify-*`) to prove it left nothing behind will match **itself** and emit a
  false FAIL. Filter with `p.resolve() != Path(__file__).resolve()`. This was hit twice in one
  session; it is cheap to prevent and looks like a real defect when it fires.

## Support files

- `references/line-endings-diagnosis.md` — a worked case: measured numbers, exact commands, the
  `.gitattributes` rationale, and the provenance-ledger consequence.
- `scripts/verify_hash_binding.py` — re-runnable sweep asserting every unmodified tracked file's
  working hash equals its committed blob, reporting which paths it excluded.
