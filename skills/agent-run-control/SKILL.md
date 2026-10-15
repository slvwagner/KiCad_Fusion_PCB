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

The contract in full, and what each field is for: `references/agent-handover-contract.md`.

## 3. Verify the artifact yourself — a self-report is not evidence

Run an independent check on the produced file before anyone sees it. For an archive/bundle handover the decisive
checks are:

- **the member matches the claim** — the artifact inside the bundle must match the source it claims, *counted*
  (e.g. wires and vias in the embedded board against the claimed board);
- **freshness** — the bundle hash *and* its member hash must differ from **every** previous bundle. An unchanged
  input set produces an unchanged output and a green check;
- **companion files present** (library, manifest), and **the agent's own evidence files present**;
- **the snapshot self-test** (`verification.json`) reports no failures.

A working script to adapt is `verify_handoff.py` — checks 1–4 for a `.f3z` board bundle. Exit 0 = present it. Any FAIL =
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
- **Guessing a container's format instead of finding its reader.** A Fusion `.fbrd` looks like an opaque nested ZIP
  and a keyword search inside it returns nothing useful — but the repo's own `fusion_native_io.read_archive()`
  parses it into real XML. The `.f3z` was declared "binary blobs, unreadable" on that basis, and the declaration was
  wrong: the agreed placement was inside the file the whole time. **Grep the repo for a reader before concluding a
  file cannot be read.**

## 6. Read before you write — the rule that would have prevented most of this

Seven times in one session, work was done before reading what already answered it: a hand-written placement
legaliser beside an existing `place_mine.py`; a "cannot be read" claim beside an existing reader; an invented
status value beside the printed list of valid ones; a hand-opened span beside the documented `run` and
`time_process.py` wrappers; two invented measurements beside the repo's own recorded rule.

1. **Grep the repo for the capability before writing a tool.** It usually exists, and its checks are the ones the
   reviewer already trusts.
2. **Verify the file that ships, not the file beside it.** A placement was "verified" on the source board while the
   deliverable was the archive — which is exactly how uploads the reviewer rejected were produced.
3. **If a number is yours rather than a tool's, say so — or do not report it.** An invented figure is a story that
   feels like a finding.
4. **A tool's refusal is an answer.** When a measurer declines for want of calibration, that is the correct output;
   never substitute a guess for it.
5. **Time external processes the documented way** — `python -m tools.eventlog run --name … -- <cmd>`, or
   `hardware/tools/time_process.py` — rather than hand-opening a span.

## 7. Log every run to the engineering event service — not to a text file

A `.log` from `> file 2>&1` captures the transcript but emits **no spans and reaches no database**: an evening of
agent runs, archive builds and fixes went unrecorded that way, and the gap could only be logged as **unclassified**
rather than reconstructed.

- **Time an external process** with the documented wrapper, which keeps the ledger *and* emits spans:
  `python -m tools.eventlog run --name '<what>' --timeout N -- <cmd>`, or
  `hardware/tools/time_process.py --label '<what>' --timeout N -- <cmd>`.
- **One session per board**, with the board in the attributes so logs are attributable:
  `begin '<task>' --actor ai --attributes '{"board_variant":"<board-variant>","worktree":"…","repo":"…"}'`, then
  `emit session.board_variant --attributes '{"board_variant":"…"}'`.
- **Do not add a table or a column for this.** The schema stores a JSON-validated `payload`, and attributes are
  already filterable: `summary --where '{"attributes.board_variant":"<board-variant>"}'`,
  `--group-by name,attributes.board_variant`, and `export --format jsonl`. Change the schema only if a filter is
  needed that the JSON genuinely cannot serve.
- **Say what was not logged.** Unrecorded time is unclassified, never zero.

Verified on 2026-10-12 against the live service: `session.board_variant` written and read back straight from MySQL
(`JSON_EXTRACT(payload,'$.attributes.board_variant')` → `<board-variant>`), and
`summary --run-id … --name session.board_variant --group-by name,attributes.board_variant` returned
`selected_events: 1` of 7 with the session scope. **Known gap:** `--all-sessions` combined with a `--name`-filtered
grouping returned `groups: null` — per-run filtering and grouping worked. The service is a background process, not
a Windows service: **after a reboot it is not running and the page is simply dead** — `status` returns `null`;
run `python -m tools.eventlog start` and it answers on `http://127.0.0.1:8768`.

## 8. A causal claim in the report must be preceded by its test

Four times in one session a tidy explanation was given in an answer and disproved by the next command: *"the board
embeds no libraries"* (wrong XML path — EAGLE 9.7 nests them under `drawing/board/libraries`), *"the placement is
confirmed in Fusion"* (that proved storage, not rendering), *"missing devicesets explain the empty board"* (three of
four review boards have none either), *"the recorder import fails silently when run as a script"* (both invocations
logged fine).

The acting was careful; the explaining was not. Before a cause goes into a report, a handover or a page:

1. **Run the command that decides it, and quote its output.** If it has not run, write **"not established"** and
   name the test that would settle it — never the plausible story.
2. **Storage is not working, and acceptance is not rendering.** A tool that accepts a file and re-emits it has
   proved it holds the bytes, nothing more.
3. **When evidence kills a claim already on a page or in a skill, amend the page.** A refuted suspect left standing
   is worse than no suspect.

## 9. Never stop a run to correct it — steer it

**A kill destroys every token the run has spent; a relaunch re-reads the same context and re-derives the same
intermediate results. Pure cost for nothing.** The reviewer named the relaunch cycle as the largest waste in this
project; an earlier session killed three runs in one sitting for this class of reason.

Steer, in this order:

1. **Append to `AGENT-CONTROL.md`** — the steering channel, not documentation. Runs re-read it at each milestone and
   before finishing.
2. **Append EARLY.** A note written after a run starts its summary has already missed it. Measured twice in one
   session: two runs received their correction four minutes after deciding to finish, and both needed backfilling.
3. **`process(action='write'|'submit')`** for a run blocked on stdin.
4. **A genuinely wrong run still gets to finish.** Its artifacts and handover are evidence, and the next brief is
   written from them. A killed run leaves nothing to learn from.

**Never** kill for a course correction, relaunch to deliver an instruction, or open a fresh session because a run
looks stuck. Read what it has written first — `find <workdir> -newermt '<launch time>'` usually shows the progress.

## 10. Before blaming the work, measure the window

A session that keeps forgetting things written down an hour earlier is not only a discipline problem — it is a budget
problem, and two settings decide the budget. Neither is obvious:

- **The window as the runtime actually serves it.** `ollama show <model>` advertises capability;
  `OLLAMA_CONTEXT_LENGTH` decides what you get. Seen at **32768 against a 1,048,576 model — 3.1% of it.** It lives
  in `HKCU\Environment` on Windows and **needs a service restart** to take effect.
- **The client's compaction threshold.** Hermes compresses at `compression.threshold` × window —
  `hermes config get compression.threshold`. At **0.5 of a 32k window that is 16k of working room**, and the fix is
  `hermes config set compression.threshold 0.75`.

Measure both before concluding the work is too large to hold. For a `:cloud` model the variable is a **request**, not
a guarantee — only a long session shows what the service grants.

### Pass native paths to native interpreters

`/d/Projects/x` becomes `D:\d\Projects\x` when a native `python.exe` receives it as an argument. Pass
**`C:/work/x`** to interpreter arguments, `PYTHONPATH` and `MOTION_EVENT_HOME`. This cost four runs in one night;
when a path error looks impossible, check this before checking the file.

## 11. Say what a measurement's scope is

I reported a bank routing test as "34/50" for the reviewer's arrangement; he objected that the bank's maze was already
done. The number was right and the **scope** was unstated: the test strips copper and re-routes from a clean sheet on
a bank-scoped fixture, so it compares arrangements and says nothing about the board's existing copper.

- **State the scope with the number** — "34/50 from a stripped fixture", never bare "34/50".
- **When a number surprises the person who knows the hardware, suspect the scope before the arithmetic.** Their
  objection is the signal, not an obstacle to argue past.

## 12. Editing the operation summary page

`tools/eventlog.html` renders the operations table from `/api/summary`, which `tools/eventlog.py` builds. Editing a
column means touching both:

- **Add the field to the server group and expose it.** A `Latest` column needed `'times':[]` on the group dict,
  `item['times'].append(end['at'])` when a span ends, and `latest: max(g['times'])` in the exposed row.
- **Summarised means one row per group, so a time column shows an extreme.** `max()` is the "latest"; with two
  same-named operations it correctly reported `06:36:02` over `06:35:56` — test that path, because a summary view
  is mostly `n=1` rows and a wrong aggregate hides behind them.
- **Format timestamps as ISO** — `YYYY-MM-DD HH:MM:SSZ`. **Never `toLocaleString()`**: it emits locale order
  (`09/10/2026`) and sorts as text in the wrong order. ISO zero-pads, so text sort equals chronological sort.
- **Restart the service after a server-side change**; the page alone needs only a reload.

### A silent failure mode to check first

`time_process.py` wraps its recorder import in a `try`, so **a worktree without `.tools/engineering-events/mysql.json`
silently degrades to its local JSONL ledger** — the run happens, the time is never recorded, and nothing warns.
A 536-second agent run produced no database span that way. Before trusting "nothing was logged", confirm the
config exists in the checkout you are running from, not just in the main one.
