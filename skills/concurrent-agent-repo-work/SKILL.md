---
name: concurrent-agent-repo-work
description: "Use when other agents share a repo or run in parallel."
version: 1.1.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [multi-agent, shared-repo, concurrency, snapshot, git-hygiene, docs]
    related_skills: [test-harness-hygiene, github-repo-management]
---

# Working in a repository another agent owns

**Trigger:** you are asked to look at, review, or change a repository while another
agent — Claude Code, Codex, OpenCode, a second Hermes session — is actively editing
it. Also use it whenever several agents share one working tree over time.

This user runs several agent CLIs across many repositories, so a repo you are pointed
at may already have a live editor in it. Assume it does until you have checked.

## Read the instruction precisely

"Check it out shortly", "take a snapshot", "have a look" = **observe and report**.
None of those authorise fixing, refactoring, committing, or "improving it while I'm
here". If you think something should change, say what and why, then wait.

"Take a snapshot" also does **not** mean `git checkout` or clone a branch — that is a
state-changing act in someone else's working tree.

## Telling whether they are live

- A file present on one read and absent on the next means they are mid-edit. Re-read
  before quoting anything; a stale snapshot presented as current is worse than none.
- Compare `ls -la` mtimes against `date`. Recently touched files are hot.
- Watch the diffstat across reads: `220 → 353` insertions between two commands is
  proof of a live editor, and means any result you produce is already historical.

## Snapshot-only protocol

Read freely. Report findings as observations, not as a backlog you intend to action.

Running the project's own test suite is usually acceptable — but confirm first that it
writes only into gitignored paths or the OS temp dir. A "read-only" review can still
rewrite caches, fixtures, or generated output.

If you have findings they should act on, offer to write them up **for them to paste**
rather than editing their tree.

## Before writing into their repo

Only after an explicit instruction from the user. Then:

1. `git status --porcelain <files you intend to touch>` — must be **clean**. Anything
   they have modified is off-limits; you would be writing over their work.
2. Prefer what they are demonstrably not touching. In practice **code is hot and docs
   are cold**, but verify that per file rather than assuming the pattern holds. And
   **read the diff, not the status**: a file that reads as "modified by me" does not
   mean it contains *only* my changes. In the session this came from, two doc files were
   clean when first checked and edited by me afterwards — yet their diffs also carried
   the other agent's concurrent additions, documenting code that was still uncommitted.
   Committing them would have attributed their prose to my commit *and* committed
   documentation for code absent from git. Inspect `git diff <file>` before staging
   anything in a shared tree, and never `git add -A`.
3. Keep the edit minimal and match the file's own style — line-wrap width, heading
   depth, punctuation, terminology. Measure the file's longest line before and after,
   so you can prove you introduced no style drift of your own.
4. **Do not commit unless asked.** The branch is theirs. When you *are* asked later, establish what is
   actually committable before promising anything. In this session the agents had been briefed not to
   commit, so the doctrine file they had written sat untracked in **both** worktrees — that was the
   committable artifact (explicit paths, one commit per worktree, native-form `git -C` paths: `git -C
   "D:/Projects/…"` works where the MSYS `/d/Projects/…` form fails outright with *"cannot change to"*).
   Meanwhile the workspace holding the previews, briefs and measurement scripts was **not a git
   repository at all**, so there was nothing to version there and the honest answer said so. Verify
   with `git ls-files <path>` — tracking is the claim, and a commit message is not evidence of it — and
   name which artifacts cannot be committed rather than implying the session was fully captured.
5. Say plainly that your edits are uncommitted, and that their next `git add -A` would
   sweep them into *their* commit. Offer to commit your files alone — that is the clean
   separation, and it is their call.

## Committing only your own hunks

When your edits and theirs are interleaved **in the same file**, `git add <file>` is not
available to you — it stages both. Select your hunks by content and apply them to the
**index only**, leaving the working tree untouched so their text stays uncommitted and unstaged:

```
git diff -- <file>              # split into hunks, keep the ones matching YOUR markers,
                                # drop any hunk carrying theirs, then:
git apply --cached patchfile    # index gets your hunks; the working tree is never written
```

Then assert **both** halves: the staged diff contains **none** of their markers, and the
unstaged diff still contains **all** of them. `scripts/stage_own_hunks.py` does exactly this and
prints every hunk as kept or dropped-with-reason, so the decision is auditable.

Match hunks by **content marker, not by index** — hunk ordering shifts as their edits land, and a
marker documents *why* a hunk was yours. Two pitfalls:

- **Handle `git diff` output as bytes, never `str`.** `subprocess(text=True)` decodes with the
  Windows locale (cp1252), which silently mangles the non-ASCII these documents are full of —
  em-dashes, arrows, accented characters. You write the patch back as UTF-8, the context no
  longer matches the file, and `git apply` fails with a bare **"patch does not apply"** and no
  hint why. Decode only for the marker comparison. This cost two failed attempts before the cause
  was clear.
- **Hunk old-side line numbers survive dropping earlier hunks.** They are relative to the file as
  committed, so selecting a later hunk *without* an earlier one still applies cleanly. If you find
  yourself reaching for `--recount` or `--3way`, suspect the encoding problem above instead.

## Isolating several agents at once

When the task is to **run two or more agents concurrently** rather than coexist with one, give
each its own git worktree **outside** the repos, so no working tree is shared:

```
git worktree add -b <branch> D:/Projects/_par/<name> <start-point>
```

Verified end-to-end for two agents on two repos, with both live trees left byte-identical. The
full pattern — brief files, background launch, log-based monitoring, model choice, resume-via
`--continue`, and the pitfalls that actually bit (a worktree does **not** carry gitignored
toolchains; MSYS paths resolve to the wrong place) — is in
`references/isolated-worktree-launch.md`.

**Sibling checkouts diverge, so verify every path and rule a brief cites.** When two repos are
forks or descendants of one another (a planning branch beside the live one, a prototype beside
the next revision), a file that exists in one may be absent in the other, and operational rules
migrate between them. A brief that names `AGENTS.md` plus three doctrine documents must have each
one confirmed present **in the target repo**. In this session two cited documents were absent
from the repo they were named for and one rule belonged to the *other* repo's `AGENTS.md`; the
agent flagged all three rather than inventing them — correct behaviour, but a wasted cycle.

## Reviewing what a parallel agent produced

**A self-report is not proof.** A finished agent's summary is a *claim* about its work, and the
failure mode is confirming it from its own prose. Check the artifact, in this order:

1. **Does the commit hold what it says it holds?** Re-list it (`git show --stat <sha>`) and assert
   each claimed path is present (`git cat-file -e HEAD:<path>`). Accurate-sounding file lists
   routinely omit that several of the named files are still untracked and would vanish with the
   worktree.
2. **Re-derive the headline numbers from the committed artifacts**, not from the summary — usually
   one count in a board/source file and one in a machine-generated report. Agreement is what makes
   the rest of the report trustworthy. **When the claim is a *delta*, compare the two artifacts item
   by item**: "+4 nets closed, zero regressions" was arithmetic true and substantively false — it was
   **8 newly closed against 4 regressed**, the four having gone from closed to *open*. A net figure is
   exactly where a swap hides, so report `newly closed` and `regressed` separately and send it back
   requiring the regressions as a field in the evidence. Full treatment, plus the field-name trap that
   made my own first re-read report "0 closed": `review-artifact-verification`.
3. **Ask whether the most important claim has a committed evidence artifact at all.** The gap that
   matters is the one a reviewer cannot check from the repository alone. In this session the
   headline result — a connectivity group count going 3 → 2 — existed only as README prose, while
   the *secondary* numbers each had a JSON behind them. Surface that before review, and offer to
   re-run it rather than starting a multi-minute run unprompted.
4. **Separate claims from proofs in your own report.** "Logic is byte-identical to the original" is
   diffable, not established; "these inputs are committed elsewhere" is deliberate and documented,
   not an oversight. Say which is which.
5. **A negative result needs a positive control, not just a careful re-read.** When an agent reports
   that *nothing* works — "no legal via anywhere", "no path at any resolution", "no opening move",
   "the predicate returned zero for every candidate" — those zeros are evidence only if the
   predicates **can return yes**. Ask which instrument produced them and whether it was ever shown
   to fire on a known-good case. In this session an entire "I am blocked" verdict rested on four
   negative predicates that had never been validated, so a bounded follow-up was issued to run a
   positive control through each: a pad where a legal via demonstrably exists, a pad known to
   escape, a move known to be legal, a trivially routable pair through the same router settings.
   **If a predicate can never be true, the zeros are an instrument fault and the conclusion is
   wrong** — and here that would have had the user choosing between expensive layout changes on
   false evidence. A few hundred measured zeros deserve exactly this much suspicion.
6. **When a repaired instrument flips a conclusion, re-verify the NEW claim too.** A fixed
   predicate is not a validated one, and the correction is precisely where the next over-claim
   comes from — so apply at least the same rigour to the good news that replaced the bad. In this
   session the agent found and fixed a genuine bug (a legality gate compared a moved pad against
   pads on the *opposite board face*, so it rejected even a zero-displacement move) and concluded
   that a net it had called blocked was now **closable** by a specific part move. That claim did
   not survive its own artifacts: the only committed re-check of that move returned `illegal`; the
   set of "eight legal moves" it cited existed in no committed file at all; and its sweep's
   free-space figure of **428 mm²** contradicted its own earlier measurement of the same quantity,
   for the same pad, as **2.12 mm²** — a two-hundred-fold disagreement produced by a 0.3 mm nudge,
   where 428 mm² was the area of the entire cell. Two measurements of one quantity must agree; when
   they do not, one instrument is broken and the **favourable** number is the suspect one. Send it
   back to reconcile the two measures and commit the per-item evidence before anyone acts on it. A
   fix that makes a result *good* needs more scrutiny than one that makes it bad, not less.

Then say plainly what review can and cannot settle. A checkpoint that regenerates a verification
copy is not the published artifact; a clean DRC is not electrical qualification; and the next real
gate may be a decision the **user** has not made yet — completing everything else does not unblock
it, so name it rather than implying the item is finished.

**But check that the gate really is the user's to make.** A project document recording an open
"user review" usually means *the user will review the result* — not that the user owes you the work.
Converting the first into the second turns a deliverable into a blocking question. In this session a
recorded "user placement review" was read as the reason to leave 289 components staged off-board,
which is precisely what the user then objected to: *"it is not finished at all because the
components are placed outside the board"*. Their definition of done governed, and the staged state
was unfinished work rather than a pending approval. So when a document names an open review, ask
what the **finished artifact looks like** before deferring on it — and if the deliverable is
"placed on the board", parking the parts beside the board is not a stopping point. Also expect the
reversed error: an agent will hand back a list of decisions *it* cannot make, and some of those are
genuinely yours to relay while others are just work it declined to attempt.

Habits that keep this efficient:

- **An agent that stops to ask a decision is behaving correctly.** Answer its questions and resume
  it with `--continue` in the same directory so it keeps its own analysis, rather than relaunching
  cold. Read what it flagged: a brief citing a document that does not exist in *that* repo is your
  error, and the agent is who will catch it.
- **Front-load the environment facts into the brief** — model pinning, the correct toolchain path,
  which sibling install is the wrong one, required env vars. One instance burned an entire run
  rediscovering a toolchain that one sentence in the brief would have settled.
- **Confirm the brief the run actually received, in the launch's own output.** When the launch
  interpolates the brief (`-p "$(cat BRIEF.md)"`), a failed edit to that file is invisible until the
  agent behaves oddly — and if the edit and the launch were issued **in the same batch**, the run has
  already started on the old text. This session a patch written from memory did not match the file at
  all (the brief had been rewritten earlier in the same session, so the remembered text was stale),
  the failure went unnoticed because the launch in that batch had already fired, and the run had to be
  killed and relaunched. **Read the file, edit it, verify, then launch — never edit-and-launch in one
  batch.** Cheapest guard: echo a marker unique to the new requirement as part of the launch command,
  so the log itself proves which brief the agent got:

  ```bash
  grep -c 'point-in-polygon' BRIEF.md     # must be >= 1, visible in the same output
  ollama launch claude -y --model <m> -- --continue -p "$(cat BRIEF.md)" > run.log 2>&1
  ```

  A launch is cheap to delay by one step and expensive to discover was stale.
- **Relay a rejection as a measurable bar, not as an adjective.** *"Not accepted"*, *"placed all
  over"*, *"nothing I like"* are verdicts; an agent handed only the adjective changes something
  arbitrary and comes back. Measure the property the user is judging and put the number in the brief as
  a target, with the before-values attached so the fix is provable. A rejection this session became
  *"one group, one contiguous region, ≥ 80 % own-share for every group"* plus the current per-group
  values — checkable, and impossible to satisfy by gesture. The second worked example is the same move
  on free space: *"we could move some more components to the left, we still have uncrowded space
  there"* was relayed as a per-half occupancy split — **west 24.5 % occupied / 209 mm² free versus east
  70.2 % / 83 mm²** — with the agent's current median part position attached, so "use the space" became
  a threshold instead of an invitation to guess.
- **A directive that changes the premise kills the run.** When the user rules on the design in a way
  that invalidates what an agent is currently measuring, stop it and re-brief — do not let it finish
  for completeness. In this session an agent was mid-way through proving a single net closable
  against a layout the user had just decided to rearrange; the experiment was aimed at the wrong
  arrangement, and letting it run would have produced a careful, correct answer to a superseded
  question. Kill it (`process(action='kill')`), then relaunch with `--continue` so it keeps its
  analysis — and state in the new brief **which earlier approach is being abandoned and why**, or it
  will simply resume the task it was already doing. **The premise need not be a layout decision**:
  a user rejecting the *arrangement* of what an agent is currently routing invalidates the routing
  too, for the same reason — moving parts afterwards throws the routes away.
- **When the owning agent is mid-run and the user wants the artifact now, build your own copy instead
  of editing theirs.** A live worktree will regenerate over your edit, and a shared write into a tree
  holding their uncommitted work is the hazard this skill exists to prevent. Read the agent's **own
  model file**, render *your* artifact from it beside your other deliverables, and land it on the
  state the user asked to see. It costs one renderer, makes no shared writes, and the agent's next
  run regenerates its own copy unaffected — say which one is yours when you hand it over.
- **If you do add files to their worktree, name them unmistakably and tell the agent they are not
  theirs.** Sometimes the tooling genuinely has to sit beside their fixture. Distinct, self-describing
  names (`my-template.json`, `my-placement.json`, `bank_routing_test.py`) plus one line in the brief —
  *"this directory may contain another session's untracked files; leave anything you did not create
  untouched and unstaged"* — produced exactly the right behaviour: the agent enumerated the four
  foreign files it had found, by name, and committed none of them. Without that line an agent doing
  `git add -A` sweeps your scratch into its commit. Prefer a path outside the worktree when the file
  does not need to be there, and never name a drop-in file the same as theirs.
- **A test that spans a rewrite must name the revision it measured.** A multi-minute run started
  against a fixture the parallel agent then rewrote, so the result was true of whichever bytes were on
  disk when the run *began*. Record the input's mtime or digest **in the result artifact**, not only in
  the terminal scrollback: "tested the spread" stops meaning anything the moment the spread is
  regenerated, and a review page quoting that result cannot say what it measured.
- **Editing the script a loop re-reads splits one table across two revisions.** A three-arrangement
  loop invoked the same script three times; the net-ordering was changed between invocations, so the
  first result came from the old instrument and the rest from the new. One table, two instruments,
  nothing on the page saying so. Kill and re-run the whole set — the instrument is part of what has to
  be frozen, exactly as a live agent's files are.
- **You are the one who sees every artifact the user sees.** A page that lands on its baseline state
  is invisible to the agent that built it (its own check counts elements, which pass on both states)
  and obvious to the user, who reads it as no work done. Open the artifact before you relay it — see
  `review-artifact-verification`.

**When your re-derivation disagrees, suspect your instrument before reporting a lie.** A claim of
"30 failure modes" looked wrong because `grep -c detector` returned **38** — except that count
included the file's own header comment and several entries sharing one detector. Counting the
entries themselves gave exactly **30**. Match the counting method to what was actually claimed
(entries, not occurrences of a field name), and treat a disagreement as *your* measurement being
wrong until proven otherwise. Accusing a correct agent of a discrepancy is worse than not checking
— and it is the same "suspect the instrument" rule these repos state about their own tooling.

## Propagating a lesson between agents

With several agents on one project, **one agent's bug class is another agent's blind spot** — and
you are the only participant who can see every run at once. Two moves pay off:

- **Cross-pollinate deliberately.** An instance building a verification gate found a check that
  demanded several mutually exclusive artifacts at once, so it could never pass while reading like a
  design defect. That same failure class invalidated a *different* instance's negative result, which
  had trusted unvalidated predicates (see item 5 above). Neither agent could have seen the connection
  — the orchestrator can. When one run surfaces a general failure class, ask which other run it
  applies to before accepting that run's conclusions.
- **Write the distilled lesson where future runs will read it**, not into your own notes. Commit it
  into the repos as doctrine — the same file, byte-identical, in each sibling checkout — link it from
  the doctrine index those repos already use, and name it in the next brief. A lesson recorded only
  in the conversation dies with it.

**Doctrine committed after launch does not reach a running agent.** A worktree is pinned to the
commit it was cut from, so a file added to the live repo afterwards is *absent* from every agent's
worktree — and a session already running cannot be messaged from outside. So do both: copy the file
into each worktree and point at it explicitly in that agent's next brief. Verify the copies are
byte-identical, and be honest that until the next brief the running agent has not read it.

## Handing the artifact over

Once a deliverable is verified, the handover is a **path and a filename**, not a report:

- Name the file and give its absolute path first — one code block, nothing above it.
- Add exactly one line of provenance: size plus the hash, or "matches the recorded manifest hash".
- **Hold the caveats.** Scope limits, what the artifact is *not*, and what a rebuild would require
  are each worth stating once — but when the user comes back with *"you just need to give me the
  file path and name"*, that is the signal you buried the deliverable under analysis. They asked
  for a file; the analysis was not the answer.
- When the project records a hash for what you ship, hash the **copy** as well and say it matches.
  Delivery is where byte-identity is cheapest to prove and most expensive to assume.

## Leave no trace

Prove you left nothing behind rather than asserting it:

- `git log --oneline -1` unchanged, and `git status --porcelain` showing only their WIP.
- Whatever your commands created (`__pycache__/`, `build/`, coverage output) is
  gitignored — confirm with `git check-ignore -v <path>` instead of assuming.
- No scratch or verification files left outside the repo either.

## Verifying a change you made in their tree

You cannot let their suite be your evidence, because they are changing it underneath
you. Instead:

- Assert the specific claims your edit makes, programmatically — see
  `references/doc-drift-review.md` for a worked example.
- Record which revision you verified against, and say plainly when the tree has moved
  since. A result here is a snapshot, not a standing fact.

## Reviewing (and correcting) documentation

Docs and code drift apart independently, and drift review is a task you can often do
without touching anything hot. The core distinction — and the reason a careless "fix"
makes things worse:

- **Current-state docs** — a README's "Status"/"Layout", an AGENTS.md pointer. A claim
  here that the tree contradicts **is** drift and should be corrected.
- **Forward-looking plans** — `docs/plan.md` with phases and `← NEW` markers. Naming
  files that do not exist yet is *correct*, not drift. Rewriting a plan into a
  description of today destroys its purpose.

Verify claims against the tree programmatically instead of by eye, and read a module's
own docstring before writing its name down. Method, plus a worked example where the
programmatic check caught a second occurrence a manual pass had missed:
`references/doc-drift-review.md`.

## Pitfalls

- **Never run `git stash`, `git checkout -- <file>`, `git reset`, or `git clean` in a
  repo holding another agent's uncommitted work.** Any of them can destroy it
  irrecoverably, and you will not be able to reconstruct it.
- **Do not quote a file you have not re-read.** Files move under you in this situation.
- **A live tree is not a stable test target.** A long suite re-run against a moving
  checkout verifies a revision that no longer exists when it finishes — report the
  revision you measured, not merely the pass.
- **Their green suite is not evidence for your change.** See the section above.
- **Read their `AGENTS.md` first if it exists.** It may carry rules — commit policy,
  deploy/sync steps, secret handling — that override your defaults in *their* tree.
- **A user reversal about a repo you do not own is final.** If they decline a change,
  stop; do not re-argue it in the next session.

Support files:
- `templates/instance-brief.md` — starter brief for a new instance: scope, what already exists,
  environment facts *including the trap values*, the domain's non-negotiable rule, hard limits,
  and the required report shape. Copy and fill in.
- `references/doc-drift-review.md` — how to check docs against the code as built, the
  plan-vs-README distinction in detail, and the assertion script shape.
- `references/isolated-worktree-launch.md` — running N agents concurrently on isolated
  worktrees: launch shape, monitoring, brief boundaries, reviewing their output, and the
  pitfalls that actually bit.
- `scripts/stage_own_hunks.py` — stage only your own hunks from a file another agent is
  also editing; applies to the index and leaves their text unstaged.
