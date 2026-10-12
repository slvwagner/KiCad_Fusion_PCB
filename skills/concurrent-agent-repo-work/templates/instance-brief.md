# <instance name> — brief

# Task: <one line, and what "done" means for it>

You are working in an **isolated git worktree**, not the project's live tree:

    worktree: <native path>
    branch:   <branch>      (cut from <start-point> at <sha>)

## Your scope, precisely

<Which variant / board / subsystem this instance owns. Also name what it is NOT — an instance
that confuses two sibling variants does a whole run of wrong work. Quote the repo's own naming
rule if it has one.>

## What already exists — do not redo it

<The state you are continuing from: files, revision, measured numbers, each with the document
that holds it.>

## Start by reading, then state a plan before changing anything

Read, in this order, and quote the specific lines you rely on:

1. `AGENTS.md` — the project's mandatory working rules.
2. <status / work-list document>
3. <doctrine references, by path>
4. <current artifacts that establish where the work stands>

Then post a short plan — what is missing, what you will do, with which tool, and how you will
verify it — **before** changing anything.

## Environment facts, including the trap values

- <correct toolchain, exact path>
- **<the plausible WRONG toolchain> is also on this machine and fails SILENTLY**, because <why>.
  Do not use it.
- <env vars needed for the heavy test tier>
- Default suite: `<command>` — must stay green.

## The rule that governs this work

**<The domain's non-negotiable rule.>** For engineering work this is usually: never relax a rule,
clearance, hole size, board constraint, netclass or severity to make a check pass, and never edit a
check, rule set or registry to change an outcome. If something cannot be closed, report it as open
and say why — that is a correct result, and a pass obtained by weakening a check is a false result,
worse than a failure.

Report `not_verified` as `not_verified`.

## Hard limits — do not cross these

- Work ONLY inside `<your worktree>`.
- The live tree, sibling worktrees and other repositories are **off-limits**. Never switch, stash,
  reset, clean or stage anything outside your own worktree; never `git add -A` outside it.
- Never push, tag or merge. Commit checkpoints only to `<your branch>`.
- No network, no GUI input, no cloud services, no connected devices.
- If you are genuinely blocked, **stop and say so rather than simulating a result.**

## Deliverable

Report: what changed; the exact verification commands and their results; what now works; what
remains open; anything you could not verify. Distinguish what you built from what you planned, and
a measured number from a planned one.
