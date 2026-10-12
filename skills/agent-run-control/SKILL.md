---
name: agent-run-control
description: Steer long agent runs by control file; verify the handover.
---

# Steering long agent runs, and verifying what they hand back

**Trigger:** you have dispatched long-running headless agent runs (Claude Code, Codex, OpenCode), need to change
their instructions mid-flight, or must hand their output to a person.

## 1. Never relaunch to change an instruction — steer through a control file

A headless run re-reads its **entire context** when relaunched. Editing a brief and relaunching a long run is the
single most expensive mistake available: in one CAD session it was repeated a dozen times in an evening, each
cycle re-reading a growing context, and the user noticed the token bill before the agent noticed the pattern.

Instead, put one line in every long brief:

> At every milestone, and before you finish, re-read `<path>/AGENT-CONTROL.md` and follow anything new in it.

Steer by appending directives to that file; the agent picks them up at its next milestone. Keep a reserved
vocabulary so a directive is never ambiguous:

| Directive | Meaning |
|---|---|
| `FINISH` | Wind up: full test list, self-verifying snapshot, handover block, exit. |
| `PRIORITY: <text>` | Do this before anything else outstanding. |
| `STOP: <text>` | Do not do this, whatever the brief said. |
| `UPLOAD` | Build the upload from the newest measured-best state. |

Changing course then costs nothing: no kill, no relaunch, no context re-read.

## 2. Demand a handover block, and define it in the brief

A run is not finished because it exited 0. Require a fixed block:

```
HANDOVER
  revision:                 <what this carries, with its hash>
  archive/library/manifest: <absolute paths, sizes, sha256>
  tests:                    <each check, PASS/FAIL, with the artifact that proves it>
  snapshot:                 <dir + verification.json result>
  contains / missing:       <what is and is not inside, with numbers>
  freshness:                <archive + member hashes vs every previous bundle>
```

Write it into the brief as: *"a run that ends without this block is not finished, even if it succeeded."* And:
*"state what it contains and what it is missing — never imply anything that is not in the artifact."*

## 3. Verify the artifact yourself — a self-report is not evidence

Run an independent check on the produced file before anyone sees it. For an archive/bundle handover the decisive
checks are:

- **the member matches the claim** — the artifact inside the bundle must match the source it claims, *counted*
  (e.g. wires and vias in the embedded board against the claimed board);
- **freshness** — the bundle hash *and* its member hash must differ from **every** previous bundle. An unchanged
  input set produces an unchanged output and a green check;
- **companion files present** (library, manifest), and **the agent's own evidence files present**;
- **the snapshot self-test** (`verification.json`) reports no failures.

A working script to adapt lives at `D:\Projects\_routing-par\verify_handoff.py`. Exit 0 = present it. Any FAIL =
report the failed check, never the file — and never attach "unvalidated" as a caveat to a deliverable.

## 4. The worktree trap — the highest-value operational lesson

**Agents build in isolated worktrees; the repo's tooling reads the main checkout.** Every refresh then succeeds
against a state that never contained the work: pages render, validators pass, `*_hashes_match: true`, and the
artifact is still stale. Every stale artifact in the source session traced to this, including several the user
had to catch.

Before believing any "refreshed" artifact: confirm **the inputs the tool reads carried the new work**, by
timestamp and hash — never by the tool's exit code.

## 5. Report the shape the user asked for

- Only the **latest** state, naming its revision, with the **absolute path, filename, size and hash**.
- For a Fusion/board upload, **both files** — the archive *and* its library — even when the library is
  byte-identical to the last accepted one (say so; never rename it to look newer).
- If the newest state cannot be packaged, say so and say why — never substitute an older artifact.
- Lead with the artifact, then the numbers, then the caveats.

## Pitfalls

- Relaunching "just to fix the brief" — use the control file instead.
- Accepting `exit 0` or a green check as proof that a refresh happened.
- Letting an agent's summary stand in for the artifact — count something inside the file.
- Judging a bundle by its filename: a renamed older archive is indistinguishable from a fresh one. Compare member
  hashes.
- Believing a keyword count inside a container format: a Fusion `.fbrd` is a nested ZIP of binary blobs, so
  searching for `polygonpour` returns zero whatever the board contains. Unwrap it, or use the repo's own reader.
