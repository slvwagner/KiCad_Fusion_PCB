# Reasoning recorders — when the recurring job has to think

`change-watchdogs` covers the case where "did something change" is mechanical: `no_agent=True`, a
script *is* the job, stdout is the message, silence means nothing happened.

Some recurring jobs cannot be scripted, because deciding what to keep is a judgement call —
*record my learnings*, *summarise what the agents did*, *flag anything worth promoting*. The pattern
below keeps the watchdog's discipline (change-gated, silent when idle, never lossy) while adding a
reasoning step.

## The split

| Part | Job |
| --- | --- |
| **script** | Emits *what moved*: new commits with subjects, changed paths, the tail of the newest report. Change-gated, so an idle tick prints one line. Always exits 0. |
| **agent** | Reads that context, dedupes against the destination, appends only what is new, flags promotion candidates. |

The script exists so the agent does not burn its turns rediscovering what changed. **Keep the
collection in the script and the judgement in the prompt.**

```python
cronjob(action='create', name='session-learnings', schedule='*/30 * * * *',
        script='record_context.py', no_agent=False, deliver='local', ...)
```

## Pair it with a daily digest

A 30-minute job that pings 48 times a day is a job the reader learns to ignore. So: **record
silently, summarise daily.**

- the recorder runs at `*/30` with `deliver='local'` — the journal is the artifact, nobody is pushed
  anything;
- a second job at `0 18 * * *` reads the journal and delivers a short digest.

Continuous silent capture plus one useful summary beats either extreme. If no home channel is
connected the digest also resolves to local — say "recorded, not pushed" and name what would fix it,
rather than implying a notification exists.

## The journal contract

Write the destination's own rules at the top of it. An entry qualifies when it is:

- a verified fact that cost real work;
- a pitfall that bit, or **a correction of an earlier claim** — say what was wrong and what replaced
  it, because the correction is usually the more valuable half;
- a measurement, with its number and what produced it;
- a rule that decided something.

It does **not** qualify as progress, status, "agent still running", a file count, a task summary, or
anything stale within a week. Without that exclusion the journal becomes a changelog and stops being
read.

**Bind every entry to its evidence** — worktree, commit or file, measured number. An unattributed
lesson cannot be re-checked and therefore cannot be trusted.

## Dedupe is the agent's first job

Every run sees overlapping context. Instruct it explicitly: read the destination first; if the
learning is already recorded, do not repeat it. Without that the journal grows duplicates and the
digest becomes noise.

## The recorder records; it does not promote

Add a clearly-marked **promotion queue** holding the exact text that *would* be inserted into a
skill, a memory entry, or a repo's doctrine, and where it goes. The recorder must not edit those
itself:

- a wrong line in a skill degrades every future session that loads it, silently;
- a repo has a working agreement and possibly another agent committing to it;
- memory is size-limited and needs eviction judgement.

Curated promotion is a human or main-session decision. Saying so beats building an unsupervised
editor.

## Test by perturbing the state, not the world

Never touch what is being watched. Rewrite a recorded head, drop a hash, add an entry for something
gone — and cover: first run records a baseline; an immediate second run is **quiet**; a perturbed
state reports and still exits 0; a restored state is quiet again; and **a run from a foreign working
directory** proves the paths are absolute (cron does not run in your cwd).

Then remove the synthetic log entries the test created and restore the state. Measure the log's
growth across the test to confirm the print-and-log behaviour actually fired.

## Prove the write path

A recorder that has only ever found "nothing new" is untested. Force it: remove one destination entry
that the current context definitely contains, run the job, and check the destination grew. Restore
the placeholder afterwards. This is the difference between a recorder that works and one that looks
like it does.

## Prompt details that matter

- tell it to keep its reply short, and that **the reply is saved, not delivered** — otherwise it
  writes an essay nobody reads;
- forbid recording secrets or dumping environment variables;
- cap what the script sends (report tails, not whole logs) or the run blows its token budget.
