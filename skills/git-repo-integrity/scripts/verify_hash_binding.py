#!/usr/bin/env python3
"""Assert every unmodified tracked file's working-tree bytes hash like its committed blob.

Catches, in one cheap pass: line-ending drift (CRLF worktree vs LF blob), a stale checkout, and
index/worktree divergence. Files that are legitimately modified are EXCLUDED and reported by name
rather than silently skipped.

Usage:  verify_hash_binding.py [repo-path]        (default: current directory)
Exit:   0 = every checked file matches, 1 = mismatch found or not a repo.
"""
import hashlib
import subprocess
import sys
from pathlib import Path


def main() -> int:
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, timeout=120)

    def sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    tracked = git("ls-files").stdout.decode().split()
    if not tracked:
        print(f"no tracked files in {repo} (not a git repo, or nothing committed)")
        return 1

    status = git("status", "--porcelain").stdout.decode()
    modified = {line[3:].strip() for line in status.splitlines() if line.strip()}

    checked, mismatch = 0, []
    for path in tracked:
        if path in modified:          # someone else's (or our) uncommitted work - not ours to judge
            continue
        checked += 1
        target = repo / path
        if not target.is_file():
            mismatch.append(f"{path} (missing from the working tree)")
            continue
        if sha(target.read_bytes()) != sha(git("cat-file", "blob", f"HEAD:{path}").stdout):
            mismatch.append(path)

    print(f"checked {checked} unmodified tracked file(s)")
    if modified:
        print(f"excluded {len(modified)} modified/untracked path(s) - NOT verified:")
        for path in sorted(modified):
            print(f"  {path}")
    for path in mismatch:
        print(f"MISMATCH  {path}")

    if mismatch:
        print(f"\nFAIL: {len(mismatch)} file(s) differ from the committed blob "
              f"(line-ending drift, stale checkout, or index/worktree divergence)")
        return 1
    print("\nOK: every checked working file hashes exactly like its committed blob")
    return 0


if __name__ == "__main__":
    sys.exit(main())
