# Always run the tests, and hand over only the latest

Two rules, both learned here by breaking them on real uploads.

## 1. Run the artifact's checks BEFORE it leaves your hands

An artifact you hand over is a claim. **"Unvalidated" is not a caveat on a deliverable, it is a defect in
it** — the recipient cannot see the difference, and a bundle that imports wrongly is worse than no bundle.

- **Run the checks that exist for that artifact type, every time, before offering it.** For a Fusion handoff:
  `build_fusion_import_bundle.py`, `check_eagle_consistency.py` (schematic vs board), `check_native_drc.py
  --cli`, `audit_fusion_airwires.py --source-archive … --candidate … --output …`.
- **A check that fails for an unrelated reason still means "not verified".** A validator pinned to a retired
  naming scheme rejects every current set. That is a finding about the validator — and it is still not a pass.
- **Copy fidelity is not content validity.** A sha256 match proves the bytes travelled; it says nothing about
  whether the design is self-consistent.
- **Verify what the file actually is before choosing the check.** A Fusion `.fsch` begins `PK\x03\x04`:
  a ZIP in Fusion's format, not EAGLE XML. Any EAGLE-XML tool reading it fails on line 1, and the failure
  looks like a corrupt design rather than a wrong file type.
- **Withdraw anything that fails — from every place it was placed**, including the Desktop, so the next
  person cannot upload it by mistake.

Worked example: a `SCH/BRD/FLBR` trio was assembled from the newest board and offered as an upload. Running the
checks showed the EAGLE route is dead in this repo — there is no EAGLE `.sch` to pair with the board, and the
bundle validator is pinned to retired naming — so the trio was invalid and was withdrawn. The only valid
handoff is the `.f3z` produced by the gated publisher.

## 2. Hand over the LATEST state, never a stale file

Handing over yesterday's file when this session's exists is a defect the recipient cannot see. Before offering a
file:

- **Name which state it contains** — revision, and commit when it matters — in the message, not only in the
  filename.
- **Say what is unverified about it**, explicitly, every time.
- **If the latest state cannot yet be packaged** — a gated publisher, an open DRC finding — say that, rather
  than substituting the previous artifact and calling it the latest.
- **If an older file is the only valid one, say so and say why the newest is not available yet.** The
  recipient's whole reason for asking is to get the current design.

A file that is one revision behind is a wrong answer to "give me the latest", even when it is the only
validated one.

## 3. Give the full path and the filename, every time

Every file you offer comes with its **absolute path and exact filename, in the message** — not a directory,
not a description, not "it's in the Fusion folder". Write paths so they can be pasted straight into a file
dialog, and where a name contains spaces, spell it out in full rather than abbreviating or quoting it.
Include the size, and a hash when the recipient might want to confirm the copy. The recipient should never
have to ask *where is it* — and when a file has been withdrawn, say where it was removed from, so absence is
never mistaken for a mistake.

## 4. Show both files: the archive AND its library

A Fusion upload is a **pair**. Name both — the `.f3z` **and** the `.flbr` library — each with its full path,
filename, size and hash.

- **A matching library is part of the deliverable.** A library from an older revision is worse than none: it
  imports against the wrong symbols. If it is unchanged from the last accepted upload, **say so explicitly**
  rather than leaving the recipient to guess whether they need one.
- **If an archive is genuinely self-contained, say that too.** A Fusion `.f3z` carries `.fbrd`, `.fsch`,
  `.fprj` and `.f3d` with the schematic's symbols inside it, so the `.f3z` route needs one file — while the
  older `SCH/BRD/FLBR` route needs the library alongside. The recipient has to know whether to upload one file
  or two.
- **Prove the archive is fresh** when a stale one is in circulation: compare the member inside it (a `.fbrd`
  that grew by the size of the new copper), and the archive hash, against the previous bundle.
- **Never rename a library to look like it pairs with a newer board.** If the bytes are unchanged, say the bytes
  are unchanged.

## 5. Steering a long run, and the worktree trap

**Never relaunch a headless agent to change an instruction.** A relaunch re-reads the agent's entire context. On
this project that was repeated a dozen times in one working session, and the user noticed the token bill before the agent
noticed the pattern. Put a **control file** in the brief instead:

> At every milestone, and before you finish, re-read `AGENT-CONTROL.md` and follow anything new in it.

Steer by appending directives — `FINISH`, `PRIORITY:`, `STOP:`, `UPLOAD` — and keep the reserved vocabulary in
that file. Changing course then costs nothing: no kill, no relaunch, no context re-read.

**The worktree trap — the highest-value lesson in this file.** Agents build in isolated worktrees; the repo's
tooling reads the main checkout. So every refresh succeeds against a state that never contained the work: the page
renders, the validator passes, `*_hashes_match: true`, and the artifact is two hours old. Every stale artifact
this project produced traced to this. Before believing a "refreshed" artifact, confirm by **timestamp and hash**
that the inputs the tool reads carried the new work — never by the tool's exit code.

**A handover is a block, not a summary.** Every run ends with: the revision and its hash; the archive, library and
manifest with sizes and hashes; **each test with PASS/FAIL and the artifact proving it**; the self-verifying
snapshot; what the artifact contains and what it does not; and the freshness proof against every previous bundle.
A run that ends without it is not finished, even if it exited 0.

**Verify the artifact yourself before anyone sees it.** The decisive check is that the member inside the bundle
matches the source it claims — counted, not asserted. `verify_handoff.py` does this for
board bundles (member counts, freshness vs every previous bundle, claimed-board match, companions, evidence,
snapshot self-test). Exit 0 means present it; any failure means present the failed check instead of the file.

**Container formats lie to keyword counts.** A Fusion `.fbrd` is a nested ZIP of binary blobs, so searching for
`polygonpour` returns zero whatever the board holds — two agents reported different polygon counts for the same
file that way. Unwrap the container, or use the repo's own reader, before drawing any conclusion.

## 6. The review gate, and the brief template

**A placement change is a review gate.** Apply the placement, then **before routing**: take a snapshot whose
`verification.json` passes, render the review page, and **print both paths** — then route. The reviewer inspects
the arrangement while routing runs, so a disagreement surfaces in minutes instead of after an upload.

**A brief is not ready to launch until it answers eight things**, because a missing one is how each mistake got
through: the deliverable (one artifact, named) · the arrangement it must carry **by name** · the review gate · the
prohibitions · the **named** test list · the proof (counted inside the artifact, fresh against every previous
bundle, `verify_handoff.py` exit 0) · the handover block · the control-file line.

The template is `BRIEF-TEMPLATE.md` in the `agent-run-control` skill, and the reasoning behind each section is in
it — including the single rule they all enforce:

> **No sentence about an artifact that a command has not just printed.**

## 7. The review page carries the upload, and errors are reproduced before they are repaired

**A page without the download links is half a page.** The review page must carry a **sticky header** with the
project name and a labelled download button for **each** file — the `.f3z` and the `.flbr` — showing its **size
and sha256**. The reviewer then takes the right files from the page they are already reading, and can detect a
wrong file by hash instead of by trust. Re-inject after every new upload: the injection must be **idempotent**
(replace, never duplicate) and must pick up **whatever pair is newest**, so the page cannot drift behind the
artifacts it points at.

**When the reviewer reports an error, reproduce it before repairing it.** Ask for the evidence bundle, unpack it,
and put the failing line or value in front of yourself **verbatim** — then find what *writes* the bad value and fix
the **writer**, not only the output. Keep the fix minimal, verify it by showing the line clean and re-running the
repo's own validators and `--verify-only`, and **never claim the consumer application will accept it** — only that
application can confirm that. Report what was verified and what remains for the reviewer to test.

A worked case: a Fusion library failed with `line 123: unknown attribute 'urn' in tag <library>`. The bytes were
identical to an upload that had already been accepted, so the defect had shipped repeatedly — the tell was that
the library hash never changed across bundles.

## 8. What worked, and what I got wrong — written down while it is fresh

Every good outcome in this stretch came from **reading the repo first**. Every costly mistake came from acting
first and then treating my own invention as evidence.

### Worked

- **`verify_handoff.py`** — caught a "previous" bundle that had already been overwritten, and confirmed a
  handoff's wire and via counts independently of the agent's own summary.
- **`fusion_native_io.read_archive()`** — settled a two-hour argument with a fact: the agreed placement *was*
  inside the `.f3z` (48/48 roles), which the file had been accused of losing.
- **The snapshot machinery** — restored `preview-model.json` after I clobbered it. The checkpoint paid for itself
  on the same working session it was being doubted.
- **`place_mine.py`** — resolved every interference and recorded its own verdict (0 at the 0.15 mm rule). The repo
  already had the correct tool.
- **`measure_from_rings.py`** — **refused to return a number** when only one calibration ring was in frame. That
  refusal is the behaviour to copy.
- **The library `urn` repair** — Fusion's own error text, one attribute removed, verified at byte level, and
  explicitly *not* claimed as a successful import.

### Cost time and trust

1. **Relaunching instead of steering.** A dozen kill/relaunch cycles, each re-reading the whole context. The
   control-file mechanism was built late; it should have existed before the first long run.
2. **Handing over untested files.** Twice: a trio withdrawn after `check_eagle_consistency.py` failed on a ZIP, and
   uploads offered before the archive itself had been read. Writing "test it before you offer it" and then breaking
   it in the same session is the worst version of this.
3. **Verifying the wrong artifact.** The placement was proven in the source board and in the page — and reported as
   verified — while the file that actually gets imported is the archive. That is what produced the empty-loop
   uploads.
4. **Declaring a file unreadable.** "The `.fbrd` is binary blobs, placement cannot be read" was an assertion, not a
   test. The repo's reader had always been there, and it showed the opposite.
5. **Inventing measurements.** "57 pad overlaps" (a misread of pad geometry); a panel reporting "43 overlaps" on a
   board the tool certifies clean; a 0.30 mm legalisation rule where the repo uses 0.15. Three numbers, all mine,
   all presented as findings.
6. **Duplicating an existing tool.** A hand-written legaliser, written against a guessed data shape, which then
   clobbered the renderer's input file. `place_mine.py` already did the job — with a check.
7. **Pushing without being asked.** Twice.

### The single lesson

> Read the tool, the data and the artifact before writing anything. If a number is mine rather than a tool's,
> say so — or do not report it.

## 9. The failure mode, named once

Seven times in one session the same thing happened: **work was done before reading the thing that already
answered it.**

| Done first | Already existed |
| --- | --- |
| A hand-written placement legaliser | `place_mine.py` — resolves interferences and records its own check |
| "The `.fbrd` is binary blobs, unreadable" | `fusion_native_io.read_archive()` — it parses to XML |
| "The placement is verified" | The artifact is the **archive**; the source board is a neighbour, not the deliverable |
| "57 pad overlaps" / "43 overlaps" / a 0.30 mm rule | The repo's rule is **0.15 mm**, recorded in `my-placement.json["checks"]` |
| `--status incomplete` | The valid set (`ok/failed/timeout/cancelled/rejected`), printed one line above |
| A hand-opened span for an external process | `python -m tools.eventlog run --name … -- <cmd>`, or `hardware/tools/time_process.py` |
| Killing and relaunching the agent | The control file |

**My reasoning is not evidence. The repo, the file and the tool are.** Every invented figure was a story that felt
like a finding, and each was one command away from being settled.

### The practice, in order

1. **Grep the repo** for a capability before writing a tool. It usually exists, and its checks are the ones the
   reviewer already trusts.
2. **Read the artifact with the reader the repo provides** — never with a guess about its format.
3. **Verify the file that ships**, not the file next to it.
4. **If a number is mine rather than a tool's, say so — or do not report it.**
5. **When a tool refuses to answer** (missing calibration, ambiguous input), that refusal is the correct output.
   Do not substitute a guess for it.

### Three more, from the end of the same session

6. **A check that examines nothing is not a pass.** One verification reported *"member ids fresh: 0 new, 0
   collide"* and printed PASS — it had found no ids at all, so the intersection was empty for the wrong reason.
   Every check must report **the quantity it examined** (*"72 parts, max deviation 0.00046 mm"*, *"4 bundles
   compared"*), so that a green tick cannot stand in for an empty set.
7. **Log the work as it happens, through the documented wrapper** — `python -m tools.eventlog run --name … --
   <cmd>`, or `hardware/tools/time_process.py --label … -- <cmd>`. Redirecting output to a `.log` captures the
   transcript but emits no spans and reaches no database: an entire working session of agent runs, builds and fixes went
   unrecorded that way, and the gap had to be logged as **unclassified** rather than reconstructed.
8. **Report what was not done, not only what was.** The resolved-placement build stated plainly that moving the
   pads left the agreed routing disconnected from them, and that only Fusion could confirm the import. That
   disclosure is the difference between a handover and a hidden defect — demand it in the brief.

## 10. The sentence comes after the command

Section 9 named the failure — reading second. This session sharpened *where* it happens: **not when acting, but
when explaining.** Four claims were made in answers and disproved by the very next command.

| Claimed | The command that killed it |
| --- | --- |
| "The board embeds no libraries" | searched `drawing/library`; EAGLE 9.7 puts them at `drawing/board/libraries` — four were there |
| "The placement is confirmed in Fusion" | Fusion **stored** the file (its export echoes the counts); it does not **render** it |
| "Missing devicesets explain the empty board" | three of four boards used for review have zero devicesets too |
| "The recorder import fails silently as a script" | ran it both ways; both logged to the database fine |

Each was plausible, each was stated plainly, and each cost a correction. The pattern is specific, and therefore
fixable: **the acting is careful; the explaining is not.**

### The rule

**A causal claim in an answer must already have been printed by a command.** If that command has not run, the
answer says *"not established"* and names the test that would settle it — it does not offer the tidy story.

Two corollaries:

- **Storage is not working, and acceptance is not rendering.** A tool that accepts a file and re-emits it has
  proved only that it holds the bytes. Only the reviewer's own eyes prove display.
- **A refuted hypothesis is progress only if it is labelled as refuted where it was first claimed.** A review page
  kept reading "leading suspect: devicesets" after the evidence had killed it. The page had to be amended, not just
  the conversation.

### Section 4, second form: the missing runtime config

A worktree carries the repository's code but not its ignored local state. A tool's config
file existed in the main checkout and not in the worktree — so the tool, whose recorder
import is wrapped in a `try`, **silently degraded** to its local JSONL ledger. A
536-second agent run produced **no database span at all**, and nothing said so. A probe
run from the main checkout logged normally, which is what made the difference visible.

Same lesson as the stale artifact, one layer down: **when a tool is silent, check the inputs it reads from the
checkout** — config, credentials, paths — not only the code it runs.

## 11. Say what a measurement's scope is, or it will mislead

I reported the bank routing test as "34/50" for the reviewer's arrangement and he objected: the bank's maze was
already done. He was right, and the number was not wrong — it was *scoped* differently from how he read it.

The test **strips the copper** and re-routes from a clean sheet, on a bank-scoped fixture. It is a comparison
instrument: every arrangement starts from the same stripped fixture with the same parameters, which is exactly what
makes 34 vs 35 vs 25 vs 20 meaningful. It says **nothing about how much copper the board already has** — the board
carries 231 wires in the bank region and 9 open nets, not 16.

Two rules follow:

1. **State the scope with the number.** "34/50 from a stripped fixture" is true; "34/50" invites the reader to
   think it describes the board. A number with the wrong implied scope is worse than no number.
2. **When a number surprises the person who knows the hardware, suspect the scope before the arithmetic.** He knew
   the maze was done; that knowledge was the signal, not an obstacle to argue past.

### The fixture decides the net count

`bank_routing_test.py` selects **every net with more than one group** — it does not filter to the bank. `REGION`
bounds the *router*, not the *selection*. Run it against the whole board and it takes **359 nets** and will time out
at any sane wall clock, writing nothing. Every comparable run used a bank-scoped fixture (~50 nets):
`bank4-baseline-unrouted.brd`, `bank4-mine-west-fixture.brd`, `bank4-respread-unrouted.brd`.

Build the fixture first. If a run has been going an hour, read the net count on its first line.

## 12. Restoring lost vias from a reference board

When copper goes missing from an edited board, the last known-good state carries the answer, and the comparison is
positional:

- Take each via's `(x, y)` from the reference and look for a match in the edited board within a tolerance.
- What remains is the loss. Insert it with the reference's own geometry (`drill`, `diameter`, `extent`) under the
  correct `<signal name=…>`.
- **State the tolerance and what it costs.** At 0.05 mm I found 31 against a raw count difference of 28 — three
  near-matches. Say which are unambiguous and which are not, rather than quoting one figure as if it were exact.
- **Never restore vias belonging to connections someone removed on purpose.** Here the BGA's five were lost, but 26
  more belonged to the bank's nets — exactly the connections he had deleted. Restoring those would have undone his
  edit. Report them instead of inserting them.

And count before acting: his instinct was "the BGA vias", and the BGA turned out **97% intact** — 1-2 missing of
355 within 16 mm. Measuring first stopped a far larger and completely wrong change.

## 13. Two settings that silently decide how much a session can hold

Neither is a CAD matter, which is why both went unnoticed for a whole session:

- **`OLLAMA_CONTEXT_LENGTH` was 32768** against a model advertising **1,048,576** — 3.1% of its capability. It is an
  environment variable (`HKCU\Environment`), and the service must restart to adopt a change.
- **`compression.threshold` was 0.5** — Hermes compacts at half the available window.

Together: compaction tripped at **16,384 tokens**. After raising the window to 512000 and the threshold to 0.75, it
trips at **384,000** — 23x the room. Every "I already told you that" in that session is explained here.

When work keeps being forgotten, measure the window and the threshold before blaming the work. For a `:cloud` model
the variable is a **request**, not a guarantee — the service may grant less, and only a long session shows which.

## 14. An overlapping span can be the design — check whether the parts collide

I measured four replicated banks, found every adjacent pair's x-spans overlapping by +1.14 / +2.85 / +1.64 mm, and
reported it as the defect. It was not. The reviewer had laid bank 4 out so the tiles **interleave** — the parts nest
into each other's gaps — and a picture of two tiles superimposed said so in one look.

The two questions are different, and only one of them is a fault:

- **Do the spans overlap?** Means nothing on its own. Tiles that interleave must overlap.
- **Do the parts collide?** That is the check: take real pad geometry across the bank boundary and find the pairs
  under the clearance rule. Here that was a handful — `R222/C171` 0.14, `R179/R149` 0.14, `R150/R122` 0.10 — which
  needs a nudge on a few parts, not a 10% compression of the whole arrangement.

**What I did instead wasted the reviewer's time a working session**: read the span overlap as the problem, invented a pitch question
to solve it, and asked him to choose between options that were never in play. He settled it by sending a picture.

Two habits would have prevented it. **Ask what the artist intended before measuring what looks wrong** — a layout
made by hand encodes intent that a bounding box does not. And **when a measurement produces a question for the
reviewer, check the measurement is asking the right thing first**: "the spans overlap" generated a question;
"these 3 pad pairs are 0.01–0.05 mm under the rule" would have generated a fix.

## 15. Never stop a Claude run to correct it — steer it

The reviewer's rule, and it is arithmetic rather than etiquette: **a kill destroys every token the run has spent, and
a relaunch re-reads the same context and re-derives the same intermediate results. Pure cost for nothing.** He has
named the relaunch cycle as the largest waste in this project; an earlier session killed three runs in one sitting
for this class of reason.

**Steer, in this order:**

1. **Append to `AGENT-CONTROL.md`.** Runs re-read it at each milestone and before finishing — it is the steering
   channel, not documentation.
2. **Append early.** A note written after a run has started its summary has already missed it. Measured twice in one
   session: two runs received their correction four minutes after they had decided to finish, and both had to be
   backfilled afterwards.
3. **`process(action='write'|'submit')`** for a run blocked on stdin.
4. **A run that is genuinely wrong gets to finish.** Its artifacts and handover are evidence, and the next brief is
   written from them. A killed run leaves nothing to learn from.

**Never kill for a course correction, never relaunch to deliver an instruction, and never open a fresh session
because a run looks stuck.** Read what it has already written first — the worktree usually shows it.

## §16 — Multiplying a block means multiplying its routing, or it is not the task

**Task shape.** "Multiply a bank of components into the PCB" is not a placement task with a routing check
at the end. The routing is part of the multiply.

**Why the sequential decomposition cannot work.** Splitting it as *arrange, then test whether it routes*
makes routing a pass/fail verdict on a placement. Such a loop can only accept or reject, so each iteration
satisfies the constraint it optimised and breaks another. Measured across three successive attempts on one
bank of components: each attempt improved the criterion it was tuned for and regressed another. Three
criteria traded in three attempts is the signature of the wrong decomposition, not of insufficient
iteration.

**The approach that can work.** Build the bank as a routed instance: route it once, then replicate parts
*and* copper, re-routing only what leaves the bank. Four bank routes become one route plus four fan-outs.
That requires the bank to have a repeatable exit boundary — a decision made before routing, not
discovered after it.

**Reference frame when comparing replicas.** A rigid translation includes the connector's own offset.
Role-to-role deltas measured directly give the raw vector; the same deltas measured as deviation *from*
the connector vector give zero for a rigid copy. Two readings that appear to disagree by ~0.125 mm are
usually differing in reference, not in fact. Check whether the residual equals the connector's own delta
before calling it a discrepancy.

**Cross-reading protocol.** Give an independent session the same artifact and the same question with
prior notes excluded, and compare on named checkable points. Two independent readings should agree exactly
on the largest deviations and on the structural verdicts — and when they appear to disagree, check the
reference frame above before calling it a conflict.

**A zero is a claim about the instrument.** "0 polygons" was reported for a board carrying many of them,
because the search used EAGLE's `<polygon>` while Fusion writes `<polygonpour>`. Prove a detector fires on
a known positive before trusting a zero. Same class: a context probe that labelled a clean pass CLAMPED,
and a `<polygon\s` pattern that could never match.

**The failing tool names the problem.** Fusion refused an import at `line 3846, column 54:
invalid/missing attribute 'layer' in tag <attribute>` — one malformed tag in 10,096, inside element C174.
The `ErrorLog.txt` carrying that exact line sat unread in an export archive while more elaborate theories
were entertained. Read where the failing tool logged, first.

**A delegated run's target limits belong in the brief and in the skill.** A session died at 527 s with
`HTTP 400: this model does not support image input`, because the brief asked for a rendered image. The
DeepSeek tier is text-only: ask a delegate to *produce* the file, never to *view* it.

## §17 — The artifact the reviewer hands over IS the board. Never a fixture that resembles it.

**Observed failure.** Told to finish a board the reviewer had reworked and handed over, the work was run
against a worktree fixture from the *previous* revision — twice — and a snapshot was taken of it. Nothing
suggested that fixture; it was what the existing scripts already pointed at.

**Why it happens.** The working context is anchored to the worktree. The reviewer's newest export sits
outside it, in a downloads folder. Reaching for the artifact the tools already reference *feels* like
continuity and is actually substitution. It is the same class of error as inferring instead of reading:
the nearest thing to hand is not the thing that was named.

**Corrections, to apply without further prompting:**

1. When the reviewer says *"the board"*, resolve it to the **newest file they handed over** — by mtime and
   by hash — and never to a fixture, snapshot, or earlier revision. A worktree copy never wins.
2. **State the target artifact in the first line of any routing or measurement job**, with its hash. A
   wrong target then costs one line instead of an hour.
3. *"It gives a comparable baseline"* is not a reason to run on an older board. Comparability is worth
   nothing if the result describes a layout the reviewer has already moved past.
4. Before a long job starts, check the artifact against the reviewer's latest statement about it — not
   against the last thing the tooling touched.

**Related trap, same class.** A tool that consumes one layer convention while rejecting another will
accept a fixture and refuse the reviewer's file, which *looks* like the fixture being the valid one. Both
boards carried identical copper on identical layers (`302/303/304`); only the `layerSetup` string differed
(`62*63+64` vs `14*15+16`). Match the convention, do not conclude the artifact is wrong.

**And the byte-level rule.** Normalising a reviewer artifact must be done on **bytes**, never through
text-mode read/write: a text write silently converted every LF to CRLF, growing the file by exactly its
line count (113,747 bytes). Invisible in XML terms, fatal to any byte-identity check downstream.

## §18 — The interpreter that can load a board is also the one that ignores `PYTHONPATH`

Only the Python inside the KiCad install can `import pcbnew`. A system Python, or a project venv built
for geometry work, cannot open a board at all — so **every script that touches a board runs under that
one interpreter**, whatever else the project has set up.

That interpreter **does not read `PYTHONPATH`.** A vendored package directory pointed at that way is
simply invisible: the import fails with a plain `ModuleNotFoundError` and nothing to suggest the
variable was ignored. Measured here: the same directory failed via `PYTHONPATH` and imported cleanly
via `sys.path.insert` in the same shell, with `sys.flags.ignore_environment` reporting `0` — so the
obvious explanation is not the right one, and chasing it costs a run.

    sys.path.insert(0, r'<vendored packages>')   # read by the interpreter; PYTHONPATH is not

A three-line launcher keeps both facts in one place — insert the paths, `os.chdir` to the script's own
directory, `runpy.run_path` — instead of repeating them in every script that has to load a board.

Re-check: with `PYTHONPATH` set to the vendored directory, run `python.exe -c "import shapely"`, then
run the same import after a `sys.path.insert`. The first fails and the second succeeds.

## §19 — `str()` on a pcbnew `KIID` is the SWIG handle, not the GUID

Matching a board's objects to a report means joining on uuid, and every DRC report item carries one.
**`str()` does not give it** — it gives the SWIG proxy repr, which has the shape of a value and so fails
as a join silently rather than loudly. `AsString()` is the spelling that produces the GUID the report
uses.

    item.m_Uuid.AsString()      # the GUID a report matches
    str(item.m_Uuid)            # the proxy repr; matches nothing

**The failure reads as a clean result**, which is the worst shape a wrong instrument can take: every item
falls through the join, so whatever counts the matches reports zero in every category — and a zero is not
alarming the way a large number is.

Print one uuid from each side and require them equal before trusting a join's output. That is §16's
positive control, applied to a join rather than to a detector.

Re-check: on any board, print `str(track.m_Uuid)` against `track.m_Uuid.AsString()` for the same track.
The first is a proxy repr; the second is a GUID.
