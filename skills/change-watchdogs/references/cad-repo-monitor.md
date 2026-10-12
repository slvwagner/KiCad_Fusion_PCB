# Worked case: watching two sibling CAD repos

`monitor_cad_repos.py` watches two hardware repositories for material worth folding into a
third project that generalises them. Installed as a daily no_agent job.

## Watch list

Deliberately small — doctrine plus the engine files the new project ports from:

```
hardware/skills/**/*.md                     doctrine (SKILL.md + references)
hardware/tools/cad_io.py                    the reusable engine files
hardware/tools/native_geometry.py
hardware/tools/native_schematic.py
hardware/tools/repeated_placement.py
hardware/tools/native_cad.py
.gitattributes                              encodes the byte-preservation policy
```

Plus, per repo: HEAD, current branch, the last 10 commit subjects, and a count of
uncommitted changes (so a digest can warn that the tree was mid-edit when it measured).

17 files in one repo, 21 in the other. That is small enough to hash every run.

## Delivery resolution — the measured surprise

The job was created from a desktop session with `deliver` omitted. It resolved to:

```
"deliver": "local"
```

with the tool warning that the output **would not be delivered back into the session**.
A watchdog that reports nothing and is told to no one does nothing at all.

Fix applied: `cronjob(action='update', deliver='all')`, which resolves at fire time against
whatever home channels exist. Combined with the log fallback, the digest now survives either
way.

## The lossy-state trap, seen concretely

The script rewrites its state JSON every run. Had the digest only been printed, a run in a
session with no delivery channel would have advanced the state and dropped the finding
permanently — the monitor would have destroyed exactly the information it exists to surface.
Hence the append to `cad-repo-monitor.log` beside the state.

## The perturbation test

The repos were never touched to test the script. Instead the **state file** was rewritten to
simulate each branch:

| Perturbation applied to the state JSON | Branch exercised | Expected |
|---|---|---|
| run with no state file present | first sighting | silence, baseline written |
| run twice unchanged | no-change path | silence, no new log entry |
| `files[rel]["sha"] = "deadbeef…"` | a changed file | reports `changed:` |
| `files.pop(<a known path>)` | a file never seen | reports `new document:` |
| `files["…/__gone__.md"] = {...}` | an entry no longer present | reports `removed:` |
| `head = "0"*40` + stale `recent` | a new commit | reports the new subjects |

Result: 3 log entries after three detections, silent again once the state was restored, and
the log truncated afterwards so no synthetic entry was left behind.

## Invocation check

The cron scheduler does not run in the agent's working directory, so the script was run
explicitly from a throwaway temp directory to prove every path it uses is absolute. It exits
0 and stays silent from a foreign cwd.

## Why this shape

`no_agent=True` means no tokens and no model in the loop for a job whose entire logic is a
state diff — the same reason a plain shell watchdog is preferred over an agent that "thinks
about" whether to alert.
