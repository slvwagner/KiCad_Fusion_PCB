#!/usr/bin/env python3
"""Change-watchdog skeleton for a no_agent cron job.

Silent when nothing changed; prints AND logs a digest only when something did. Always exits
0, so the scheduler never mistakes "no findings" for a failure.

Copy this, then replace TARGETS / WATCH / SUBJECT. Test by running it twice: the first run
records a baseline in silence, the second must also be silent.
"""
import datetime
import hashlib
import json
import subprocess
import sys
from pathlib import Path

# --- configure ---------------------------------------------------------------
HEARTBEAT = Path.home() / "AppData/Local/hermes/state" / "my-watchdog.json"
LOG = HEARTBEAT.with_suffix(".log")            # survives a run whose output is not delivered
TARGETS = {"repo-a": Path(r"D:\path\to\repo-a")}
WATCH = ["docs/**/*.md", "config/*.yml", ".gitattributes"]
SUBJECT = "Watched repos: new material"


def git(repo: Path, *args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=repo, capture_output=True,
                             text=True, timeout=120)
        return out.stdout.strip()
    except Exception:
        return ""


def snapshot(target: Path):
    """Everything the next run compares against. None if the target is not there."""
    if not (target / ".git").exists():
        return None
    snap = {
        "head": git(target, "rev-parse", "HEAD"),
        "branch": git(target, "rev-parse", "--abbrev-ref", "HEAD"),
        "recent": git(target, "log", "--format=%h %s", "-10").splitlines(),
        "files": {},
    }
    for pattern in WATCH:
        for path in target.glob(pattern):          # hashes, never mtimes
            if path.is_file() and "__pycache__" not in path.parts:
                rel = path.relative_to(target).as_posix()
                snap["files"][rel] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return snap


def main() -> int:
    previous = json.loads(HEARTBEAT.read_text()) if HEARTBEAT.exists() else {}
    current, lines = {}, []

    for name, target in sorted(TARGETS.items()):
        snap = snapshot(target)
        if snap is None:
            continue
        current[name] = snap
        old = previous.get(name)
        if old is None:
            continue                  # first sighting: baseline only, stay quiet

        old_files, new_files = old.get("files", {}), snap["files"]
        found = []
        if old.get("head") != snap["head"]:
            fresh = [c for c in snap["recent"] if c not in old.get("recent", [])]
            found.append(f"  {len(fresh)} new commit(s) on {snap['branch']}:")
            found += [f"    - {c}" for c in reversed(fresh)]
        for rel in sorted(set(new_files) - set(old_files)):
            found.append(f"  new: {rel}")
        for rel in sorted(set(old_files) - set(new_files)):
            found.append(f"  gone: {rel}")
        for rel in sorted(set(old_files) & set(new_files)):
            if old_files[rel] != new_files[rel]:
                found.append(f"  changed: {rel}")

        if found:
            lines.append(f"{name}  ({snap['branch']} @ {snap['head'][:8]})")
            lines += found + [""]

    # The state MUST advance each run, or the next one re-reports the same diff forever.
    HEARTBEAT.parent.mkdir(parents=True, exist_ok=True)
    HEARTBEAT.write_text(json.dumps(current, indent=1))

    if lines:
        message = f"{SUBJECT}\n\n" + "\n".join(lines).rstrip()
        print(message)                # delivered only if a channel exists
        try:                          # and never lost if one does not
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            with LOG.open("a", encoding="utf-8") as handle:
                handle.write(f"\n=== {stamp} ===\n{message}\n")
        except OSError:
            pass
    return 0                          # empty stdout == the scheduler stays silent


if __name__ == "__main__":
    sys.exit(main())
