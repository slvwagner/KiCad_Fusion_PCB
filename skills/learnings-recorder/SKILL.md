---
name: learnings-recorder
description: "Use when a session should record its own learnings."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [cron, learnings, journal, multi-agent, knowledge-capture, dedupe]
    related_skills: [change-watchdogs, concurrent-agent-repo-work, research-reporting]
---

# Learnings recorder

Use when the user says "record your learnings automatically", "so I don't have to tell you again",
or when a session runs long enough that its lessons would die with the context window — especially
long autonomous or multi-agent sessions, where most of what is learned is never in one place.

The deliverable is **a scheduled job that appends durable learnings to a journal**, plus a periodic
digest. Not a status feed.

## The split: a script collects, an agent reasons

A change-watchdog is `no_agent=True` (see `change-watchdogs`) because "did something change" is
mechanical. "Is this a learning" is not mechanical, so this pattern is a hybrid:

| Part | Job |
| --- | --- |
| **script** | Emits *what moved*: new commits with subjects, changed paths, the tail of the newest agent report. Gated on change, so an idle tick prints one line. Always exits 0. |
| **agent** | Reads that context, dedupes against the journal, appends only what is new, flags promotion candidates. |

The script exists so the agent does not burn its turns rediscovering what changed. Keep the
collection in the script and the judgement in the prompt.

## The journal contract

One append-only markdown file, **outside every repo** (a repo journal invites unsupervised commits
into someone else's branch; a state directory is honest about what it is).

State plainly in the journal's own header what belongs there. An entry qualifies when it is:

- a **verified fact that cost real work** to establish;
- a **pitfall that bit**, or a **correction of an earlier claim** — say what was wrong and what
  replaced it, because the correction is usually the more valuable half;
- a **measurement**, with its number and what produced it;
- a **rule that decided** something.

It does **not** qualify when it is progress, status, "agent still running", a file count, a task
summary, or anything that will be stale within a week. Without that exclusion the journal becomes a
changelog and stops being read.

**Bind every entry to its evidence** — the worktree, the commit or file, the measured number. An
unattributed lesson cannot be re-checked, and therefore cannot be trusted.

## Dedupe is the agent's first job

The prompt must instruct: read the journal first, and if the learning is already recorded, do not
repeat it. Every run sees overlapping context, so without dedupe the journal grows duplicates and
the digest becomes noise.

## The promotion queue — and why the recorder must not promote

The recorder records; it does not curate. Add a clearly-marked **promotion queue** section holding
the exact text that *would* be inserted into a skill, a memory entry, or a repo's doctrine, and
where it goes. The recorder must not edit skills, memory, or any repository itself:

- a wrong line in a skill degrades every future session that loads it, silently;
- a repo has a working agreement and possibly another agent committing to it;
- memory is size-limited and needs judgement about what to evict.

Curated promotion is a human or main-session decision. Saying so beats building an unsupervised
editor.

## Delivery: decide which of the two things you built

Check the `deliver` value the tool returns, and say it plainly:

- `deliver: local` → **a log, not a notification.** The recording still works and the journal is the
  artifact; nobody is pushed anything. This is the right choice for a 30-minute recorder, because a
  summary that fires 48 times a day trains the reader to ignore it.
- a connected channel → the digest reaches the user.

If no home channel is connected, a daily digest resolves to local too, and the honest statement is
"recorded, not pushed". Name what would fix it rather than implying a notification exists.

**Pair a silent recorder with a daily digest job** reading the same journal. Continuous silent
capture plus one useful summary beats either extreme.

## Test by perturbing the state, not the world

Never touch the watched repos to prove the script works. Rewrite a recorded head, drop a hash, add
an entry for something gone — and cover:

1. first run → records a baseline;
2. immediate second run → **quiet**, because the change-gate works;
3. perturbed state → reports, exit 0;
4. state restored → quiet again;
5. **run from a foreign working directory** — cron does not run in your cwd, so prove the paths are
   absolute.

Then **remove the synthetic log entries the test created** and restore the state. Also confirm the
print-and-log behaviour actually fires: measure the log's growth across the test.

## Pitfalls

- **A non-zero exit means "failure" to the scheduler.** A run that found nothing must still exit 0.
- **Print *and* log.** The state advances on every run, so a run whose output is dropped would
  otherwise destroy the finding it had just made.
- **Gate the working-tree status on its hash.** Printing it whenever it is non-empty means there is
  always output, so the "nothing changed" branch can never fire and the recorder degenerates into a
  status ping. This bit immediately on the first build.
- **Hash, never mtime.** Checkouts and editors touch files without changing them.
- **Tell the agent to keep its reply short**, and that the reply is saved rather than delivered —
  otherwise it writes an essay nobody reads.
- **Never record secrets**, and never dump environment variables into the context or the journal. A
  journal is a file that gets read and quoted.
- **A recorder whose context script grows unbounded** (full logs, whole diffs) will blow the run's
  token budget. Send tails, capped.

Support files:
- `templates/record_context.py` — the collector: git log/status per workstream, newest report tail,
  hash-gated output, print-and-log, always exits 0.
