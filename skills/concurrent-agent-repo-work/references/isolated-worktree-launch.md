# Launching several agents in parallel on isolated worktrees

**Trigger:** the user asks for N agents to work concurrently — "run two Claude instances",
"one agent per variant", "do both at once". Use with the parent skill, which covers the
coexist-with-one-agent case; this is the *run-several* case.

## Why worktrees, not two agents in one tree

Two agents in one working tree fight over every file, `git status`, and the index. One git
worktree per agent gives each an independent directory and branch, so their edits and commits
cannot collide — while still sharing repository history, which is what makes the results
adoptable as checkpoints.

Put the worktrees **outside** both repos (`D:\Projects\_par\<name>`), not in
`<repo>/.claude/worktrees/`. A worktree inside the repo appears in the host tree as untracked
directories, which someone else's `git add -A` can sweep.

```
git worktree add -b <branch> D:/Projects/_par/<name> <start-point>
```

Verified: three agents, three repos, three branches, every live tree left byte-identical.

**For the second and later agents, check the host tree first.** If another agent has been
editing it, confirm the working tree is **clean** and cut the new worktree from that point — a
worktree from HEAD does *not* include anyone's uncommitted work, so an agent started on a dirty
tree silently works from an older snapshot. A clean tree also makes the scoping decision easy:
pick the phase or directory the live agent is demonstrably **not** touching (in this session, a
sibling agent owned the schematic half, so the new one took the absent fabrication-gate phase).

## The launch shape that works

1. **Probe before committing to a long run.** One trivial print-mode call proves the launcher,
   auth and model tag work:
   `ollama launch claude -y --model <tag> -- -p "Reply with exactly: PROBE_OK" --max-turns 1`
   A benign `[claude-code:unrecognized_model]` warning on a custom endpoint is not an error.
2. **Pick a model that can reason.** A `flash`-tier tag is a poor fit for CAD/routing work even
   when it validates. Probe the stronger tag directly against the endpoint (`POST /api/chat`,
   `stream:false`) rather than trusting `/api/tags`, which omits cloud tags until first use.
3. **Write the brief to a FILE, not into the command.** A multi-paragraph brief in a `-p`
   argument invites quoting bugs and approaches the command-line length limit. Pass
   `-p "$(cat /path/BRIEF.md)"` — command-substitution output is not re-expanded, so backticks
   and quotes inside the brief are safe.
4. **Launch as background processes**, each redirecting to its own log, with completion
   notification. Two `terminal(background=true, notify_on_complete=true)` calls run genuinely in
   parallel.
5. **Resume instead of restarting.** When an agent stops to ask a question, answer it with
   `--continue -p "$(cat FOLLOWUP.md)"` from the same directory: it keeps its own analysis
   rather than re-reading everything.

## Monitoring

**Print mode buffers output until the agent finishes**, so a quiet log is normal and is NOT
evidence of a stall — never kill it for silence. A log stuck at just the model warning while the
worktree fills with artifacts is a healthy agent.

Watch the worktree for progress:

```
git status --porcelain          # files it is creating
git log --oneline <base>..HEAD  # checkpoints it has committed
```

**Get liveness from the process manager, not from a process count.** `ps -W | grep -c node`
reported **1** while three agents were running normally — the count is unreliable on Windows and
will talk you into believing agents have died. Use `process(action='list')` / `process(action='poll')`,
which reports the real status and uptime per session.

**Do not use "files modified in the last N minutes" as a liveness signal.** Immediately after
`git worktree add` every file carries a fresh mtime, so the count equals the whole tree and
tells you nothing.

## Pitfalls that actually bit

- **A worktree does not carry gitignored files.** This stopped an agent cold: the documented
  toolchain lived in a gitignored venv/tool directory, so the fresh worktree had no `shapely`
  and the entire pipeline was unusable. The agent correctly refused to fake progress and
  reported it. **Before launching, check what the task's tooling needs and whether it is
  tracked** (`git ls-files --error-unmatch <path>`); then copy the untracked toolchain into the
  worktree, or point the agent at an interpreter that already has it. One agent solved this
  itself — do not assume every one will.
- **Prefer the offline fix over a network install.** Search the machine for the missing package
  before asking the user to authorise `pip install`. The toolchain usually already exists
  somewhere on the box, and these repos' isolation rules typically forbid network operations.
  Record the exact interpreter + `PYTHONPATH` that imports cleanly, and verify it.
- **MSYS paths resolve wrong for native git.** `git worktree add /d/Projects/_par/x` created
  `D:\d\Projects\_par\x` — an extra `d`. Pass a native-style path (`D:/Projects/_par/x`) and
  confirm with `git worktree list` before launching anything. To correct one already created:
  `git worktree remove --force <bad path>`, `git worktree prune`, then re-add on the same branch.
- **Some launchers need a TTY unless `--model` is given**, so a bare interactive launch in a
  non-interactive shell fails with a confusing message. Always pass `--model` for scripted runs.
- **Every repo rule and doc named in a brief must be verified to exist in THAT repo.** Sibling
  checkouts diverge, and a rule can belong to the *other* repo's `AGENTS.md` entirely. One brief
  imported an engineering-event rule from the wrong repo and named two documents absent from the
  target; the agent flagged all three rather than inventing them — the right behaviour, but a
  wasted cycle.

## Boundaries to put in every brief

State explicitly: work only inside your own worktree; other worktrees and the live trees are
off-limits; never switch/stash/reset/clean/stage outside your tree; never `git add -A` outside
it; no push, tag or merge; commit checkpoints to your own branch only; do not touch shared
outward-facing resources (cloud documents, upload destinations, local web-server deployments,
bridges, connected devices); no network operations; never relax a rule or check severity to make
a check pass; and if genuinely blocked, stop and say so rather than fabricating a result.

Add whatever the repo's own `AGENTS.md` mandates — verification commands, event logging, commit
policy — and be clear about which rules belong to the *other* repo, since an agent will follow
what you write.

**Front-load the environment facts.** Model pinning, the correct toolchain path, which sibling
install is the *wrong* one, required environment variables. One instance burned a whole run
rediscovering a toolchain that a sentence in the brief would have settled. Where a wrong install
fails *silently* (two KiCad versions shipping identical library counts), say so explicitly.

## Reviewing the output before you call it reviewable

Do this rather than relaying the agent's own summary — see the parent skill's section of the
same name for the full protocol. The shape:

1. `git show --stat <sha>` and assert every claimed path is committed
   (`git cat-file -e HEAD:<path>`). In this session all seven claimed files were present — but
   a further nine artifacts sat **untracked**, so they would have vanished with the worktree.
2. Re-derive the headline numbers from artifacts. Two counts confirmed a claimed "+4 tracks"
   (1617 → 1621 wires) and "0 violations added" (412 → 412).

   **Check first whether the artifact you are counting can move at all.** A capped report is not a
   progress metric. This board's native unconnected-items report is capped *and reorders whenever
   any connection changes*, so it read **499 before and 499 after** a routing change that really
   did connect two nets — unchanged, and worthless as a delta. The measure that tracked the claim
   was an independent connectivity grouping (a termination pad joining its receiver: 3 groups → 2).
   When a headline number refuses to move on a change that certainly did something, the number is
   the wrong instrument — find the measure that tracks the property being claimed, and say which
   one you used.
3. Name the claim with **no** committed evidence. Here the most important result — a
   connectivity group count going 3 → 2 — existed only as README prose, while the *secondary*
   numbers each had a JSON behind them. That is the gap a reviewer cannot close from the repo.

Then state what review cannot settle, and whether the next gate is a **user decision** rather
than more agent work. In this session one agent completed every non-blocked item and the
remaining work was still gated on a placement review the user had not done.

**An agent that stops to ask is behaving correctly** — answer and `--continue`, don't relaunch.
Read what it flagged: a brief citing a nonexistent document is *your* error, and the agent is
who will catch it.

## Verify, then leave nothing behind

After launching, confirm the live trees are still clean and at the same HEAD. To undo
everything: `git worktree remove --force <path>` per worktree and `git branch -D` the
`routing/*` branches — the agents' work is confined to paths you created.
