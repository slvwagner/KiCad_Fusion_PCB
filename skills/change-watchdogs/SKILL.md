---
name: change-watchdogs
description: "Use when a recurring job should report only real changes."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [cron, watchdog, monitoring, change-detection, scheduling, silence]
    related_skills: [concurrent-agent-repo-work, git-repo-integrity, blogwatcher]
---

# Change watchdogs

Use when the user says "keep an eye on X", "keep monitoring", "tell me if anything
changes", or whenever a recurring job should normally say nothing. The deliverable is a
scheduled job that is **silent unless something meaningful changed** — a watchdog, not a
digest.

The opposite default (a summary that always fires) trains the reader to ignore it. Silence
has to mean "nothing changed", and the job has to be trustworthy enough that they believe
it.

## The shape

```
cronjob(action='create', no_agent=True, script='<name>.py', schedule='0 9 * * *')
```

`no_agent=True` is the point: no LLM, no tokens, no reasoning step that can go wrong. The
script *is* the job, and its stdout is the message:

- **non-empty stdout** → delivered verbatim
- **empty stdout** → nothing is sent, and nothing should be
- **non-zero exit / timeout** → an error alert, so a broken watchdog cannot fail silently

So the script must **always exit 0** on a normal run, *including* a run that found nothing.
Never signal "no findings" with a non-zero status.

## The trap that makes this lossy

A watchdog compares against its own previous state — usually a small JSON of the thing it
watches (HEAD shas, content hashes, counts). That state must be written every run, or the
next run re-reports the same difference forever.

But the run that advances the state is also the run whose message may not be deliverable.
**If the output goes nowhere, advancing the state destroys the finding.** Measured: a job
created from a desktop session resolved to `deliver: local`, meaning the scheduler saves the
output and delivers it to no one.

The pattern is therefore: **print it AND append it to a log.**

```python
print(message)                                   # delivered if a channel exists
with LOG.open("a", encoding="utf-8") as handle:  # never lost if one does not
    handle.write(f"\n=== {stamp} ===\n{message}\n")
```

Nothing is destroyed either way, and the log answers "what did the monitor see while I
wasn't looking?"

## Check the delivery channel before promising a notification

`deliver` resolution is not obvious — read it off the job the tool returns:

- `deliver: local` → **no delivery**. The job runs, the output is saved, the user is never
  told. Say this plainly instead of implying they will be notified.
- Omitting `deliver` auto-detects the origin channel, which may itself resolve to local.
- `deliver: 'all'` resolves at fire time against every connected home channel, so it is the
  forward-compatible choice: it starts working the moment a platform is wired up.

A watchdog that is silent-by-design **and** undeliverable does nothing at all. Report that
honestly, name what would fix it, and make the log the fallback.

## Test it by moving the state, not the world

Do not perturb the repos or systems being watched — that corrupts real data to prove a
script works. Perturb the **state file** instead: rewrite one recorded hash, drop a file
entry, add an entry for something that no longer exists, change the recorded HEAD. Each
exercises one detection branch with zero effect on the watched thing.

Cover at least:

- first run → records a baseline, says nothing
- no change → says nothing, writes no new log entry
- change → reports it, exits 0
- state restored → quiet again
- **run from a foreign working directory** — cron does not run in your cwd, so prove the
  paths are absolute rather than relative

Restore the state and clear any synthetic log entries when the test finishes.

## What to watch

Prefer a small, deliberate list over "everything":

- **Commits** — HEAD, plus recent subject lines so a digest can say *what* moved.
- **Content hashes** of the few files whose change is the signal: doctrine, specs, config,
  the shared engine files. Hash, not mtime — a touch is not a change.
- **Policy that encodes convention** (`AGENTS.md`, `.gitattributes`) — cheap to watch, and a
  change there means the rules you are working under moved.

Skip anything generated, vendored or noisy. A watchdog that fires on churn gets muted.

## Pitfalls

- **Never let the state advance on a run whose output was dropped.** Log it — see above.
- **Non-zero exit sends an error alert**, so exit status must not mean "no findings".
- **First-run silence is correct.** A baseline message on install is noise; the job exists
  for changes.
- **Watch hashes, not timestamps.** Checkouts, builds and editors all touch files.
- **Gate the report on the watched value's hash, not on "the output is non-empty".** A job that prints
  its status whenever there is any status to print has output on *every* run, so the quiet branch can
  never fire and the watchdog degenerates into a ping. Measured while building a sibling recorder: the
  working-tree block was gated on `if status:` and the job could never go silent.
- **Prefer the newest source that has content.** When the watched thing includes a log or report that a
  live process is rewriting, the newest file is often the run that just *started* and is nearly empty —
  so the digest reads nothing and stays quiet for the wrong reason, which looks identical to "nothing
  changed". Pick the newest above a size floor and fall back only if none qualifies.

When the recurring job has to *reason* about what it finds rather than just diff it — recording
learnings, summarising a report — see `learnings-recorder`: the same state/log/delivery rules apply,
but the judgement moves into the prompt and the journal becomes the artifact.
- **A watchdog that cannot be delivered is a log, not a notification.** Be explicit about
  which one you built.

Support files:
- `templates/watchdog.py` — a correct skeleton: state diff, detection branches, log
  fallback, always exits 0.
- `references/reasoning-recorder.md` — the hybrid for a recurring job that must *reason* rather
  than just diff: a script collects, an agent judges; a silent recorder paired with a daily digest,
  and how to prove its write path instead of assuming it.
- `references/cad-repo-monitor.md` — the worked case this came from: the real delivery
  resolution, the watch list, and the perturbation test.
