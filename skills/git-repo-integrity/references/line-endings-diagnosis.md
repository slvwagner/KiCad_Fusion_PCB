# Worked case: a CRLF split in a hash-bound repo

Repo: `KiCad_Fusion_routing` — a project whose central claims are byte-identical regeneration and
hash-bound provenance, the latter via a `vendor/PROVENANCE.md` ledger that tells you to re-check a
vendored file with `sha256sum <path>`.

## Symptom

Every `git add` / `git diff` printed:

```
warning: in the working copy of 'README.md', LF will be replaced by CRLF the next time Git touches it
```

`git status` was **clean** for those same files, so the warning reads as cosmetic. It is not.

## Measurement

```
$ git config --show-origin --get core.autocrlf
file:C:/Program Files/Git/etc/gitconfig   true      # system-wide, invisible from inside the repo

$ git ls-files --eol | awk '{print $1, $2}' | sort | uniq -c
     46 i/lf w/lf
     16 i/lf w/crlf                                  # index LF, working tree CRLF
```

Sixteen tracked files had drifted, `vendor/PROVENANCE.md` among them. The **index was already
all-LF**, which is the important reading: no renormalization was needed, only the working tree had
gone wrong.

The property, shown directly rather than argued:

```
$ git cat-file blob HEAD:vendor/PROVENANCE.md | sha256sum
e0b09f34c3025f440e3138f7a99eed32744dd9900f8735592fe31d2858048e3c

$ sha256sum vendor/PROVENANCE.md
4fe3a13225c8cc81493a1d2d44c54ec20b88349c394118ebd75ef059b32af353
```

Two different hashes for one file — so any `sha256sum` re-verification of provenance on this machine
was checking bytes other than what was committed.

## A false start worth remembering

The first `.gitattributes` written had the pattern and the attributes on **separate lines**:

```
*
text=auto eol=lf
```

That sets nothing — the second line parses as a pattern literally named `text=auto`. The failure is
completely silent; `git status` and `git ls-files --eol` look untouched. Caught only by:

```
$ git check-attr text eol -- vendor/PROVENANCE.md
vendor/PROVENANCE.md: text: unspecified
vendor/PROVENANCE.md: eol: unspecified        # <- nothing applied
```

Corrected to a single line, `* text=auto eol=lf`, after which `check-attr` reported
`text: auto` / `eol: lf`. **Always confirm the attribute resolves; never assume.**

## Forcing the working tree over

`git checkout -- <paths>` was a **no-op** — it skipped every file whose stat still matched the
index, so the CRLF survived and the hashes still disagreed. Removing first and then restoring from
the index worked:

```
$ rm <paths> && git checkout -- <paths>
before:  w/lf 46 | w/crlf 16
after:   w/lf 56 | w/crlf  6      # the 6 remaining were another agent's WIP
```

Safe here because all ten rewritten files were unmodified, so their content was fully in the index.
The two hashes above became identical.

## What made it safe

Six of the sixteen CRLF files had **uncommitted modifications owned by another agent working in the
repo concurrently**. The rewrite set was computed, not hand-picked:

```
git ls-files --eol | awk '$2 == "w/crlf" {print $NF}' | sort > crlf.txt
git status --porcelain | awk '$1 == "M" {print $2}'   | sort > modified.txt
comm -23 crlf.txt modified.txt > safe.txt
```

Both sets were printed before acting. Note `$NF` for the path: the `attr/` column contains a space
(`attr/text=auto eol=lf`), so field indices shift and `$4` is *not* the path — an early attempt
using `$4` produced sixteen lines of `eol=lf` and a checkout that refused every pathspec.

## Residual state

- The 6 files left CRLF are the other agent's WIP; they normalize on their next edit or fresh clone.
- `.gitattributes` governs future checkouts; the existing tree needed the explicit rewrite above.
- `git status` showed **no** new modifications after the attribute was added, because git normalizes
  for comparison. Worth asserting explicitly — a naive fix could otherwise appear to create sixteen
  phantom diffs.
- The committed blobs never changed. What was repaired is the ability to *hash-check* files locally.
