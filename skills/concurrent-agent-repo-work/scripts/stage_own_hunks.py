#!/usr/bin/env python3
"""Stage only YOUR hunks from files another agent is also editing.

When another agent's work and yours are interleaved in the same file, `git add <file>` is not
available to you: it stages both. This selects your hunks by CONTENT marker, applies them to the
INDEX only, and leaves the working tree untouched so their text stays uncommitted and unstaged.

BYTES, NOT STR. git's output is handled as bytes throughout. subprocess(text=True) decodes with
the Windows locale (cp1252), which silently mangles the non-ASCII these documents are full of
(em-dashes, arrows, accented characters). The rebuilt patch then no longer matches the file and
`git apply` fails with a bare "patch does not apply" and no hint why. Decode only for the marker
comparison.

You do not need --recount or --3way: hunk old-side line numbers are relative to the file as
committed, so selecting a later hunk without an earlier one still applies cleanly. Reaching for
those flags means suspect the encoding problem instead.

Usage:
    stage_own_hunks.py --repo D:/Projects/thing \
        --mine "Not yet built" --mine "Not yet created" \
        --theirs rt1062 --theirs "make_spec" -- README.md docs/plan.md

Exit: 0 = staged cleanly and asserted; 2 = a "theirs" marker reached the index, or apply failed.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path


def split_hunks(diff: bytes):
    """-> (file header bytes, [hunk bytes]). Every line keeps its own newline."""
    parts = diff.split(b"\n")
    lines = [p + b"\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    i = 0
    while i < len(lines) and not lines[i].startswith(b"@@"):
        i += 1
    head, hunks, current = b"".join(lines[:i]), [], None
    for line in lines[i:]:
        if line.startswith(b"@@"):
            if current:
                hunks.append(current)
            current = [line]
        elif current is not None:
            current.append(line)
    if current:
        hunks.append(current)
    return head, hunks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--mine", action="append", required=True,
                    help="content marker identifying YOUR hunks (repeatable)")
    ap.add_argument("--theirs", action="append", default=[],
                    help="marker identifying the other agent's hunks never to stage (repeatable)")
    ap.add_argument("files", nargs="+")
    args = ap.parse_args()

    repo = Path(args.repo)

    def raw(*a):
        return subprocess.run(["git", *a], cwd=repo, capture_output=True).stdout

    def shown(*a):
        return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True).stdout

    patch_parts, kept, dropped = [], [], []
    for rel in args.files:
        diff = raw("diff", "--", rel)
        if not diff.strip():
            dropped.append((rel, "-", "no diff"))
            continue
        head, hunks = split_hunks(diff)
        chosen = []
        for hunk in hunks:
            body = b"".join(hunk).decode("utf-8", "replace")
            is_mine = any(m in body for m in args.mine)
            is_theirs = any(t in body for t in args.theirs)
            where = hunk[0].decode("utf-8", "replace").strip()
            if is_mine and not is_theirs:
                chosen.append(hunk)
                kept.append((rel, where))
            else:
                dropped.append((rel, where, "theirs" if is_theirs else "no marker"))
        if chosen:
            patch_parts.append(head + b"".join(b"".join(h) for h in chosen))

    if not patch_parts:
        print("nothing to stage")
        return 1

    patch_file = Path(tempfile.gettempdir()) / "own-hunks.patch"
    patch_file.write_bytes(b"".join(patch_parts))

    print("=== hunks KEPT (mine) ===")
    for rel, where in kept:
        print(f"  {rel}  {where}")
    print("=== hunks DROPPED (left uncommitted) ===")
    for rel, where, why in dropped:
        print(f"  {rel}  {where}  [{why}]")

    apply = subprocess.run(["git", "apply", "--cached", "--whitespace=nowarn", str(patch_file)],
                           cwd=repo, capture_output=True, text=True)
    print(f"\n=== git apply --cached -> exit {apply.returncode} ===")
    if apply.stderr.strip():
        print(apply.stderr.strip())

    staged = shown("diff", "--cached")
    leaked = [t for t in args.theirs if t in staged]
    unstaged = shown("diff")
    print("\n=== staged ===")
    print(shown("diff", "--cached", "--stat").strip() or "  (nothing staged)")
    print(f"  their markers in staged diff: {leaked or 'none'}")
    print("=== still unstaged (their prose must remain here) ===")
    print(f"  their markers still unstaged: {[t for t in args.theirs if t in unstaged]}")

    patch_file.unlink(missing_ok=True)
    return 0 if (not leaked and apply.returncode == 0) else 2


if __name__ == "__main__":
    sys.exit(main())
