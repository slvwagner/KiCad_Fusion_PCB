# EPDP: the product workbench page

**EPDP** (Electronic Product Development Process) is the name the page shows, in
its title and in the link from the review page. The files, the module and the
command keep the name they were built under: `workbench.html`,
`kicad_fusion.review.workbench`, and both `/epdp` and `/workbench` open the page.

It is the page where a product is developed: gates, what waits on the owner,
the specification, the decisions behind it, and the live schematic and board,
in one fixed-height window. This is the **second slice**. It is a second page of
an ordinary review preparation, built by the same build and served by the same
loopback server as `review.html` ([board-review.md](board-review.md),
[schematic-review.md](schematic-review.md)). Requirements for the page:
[product-development-process.md](product-development-process.md) section 11.

## Open it

```bash
# once per project, and again whenever a bound file changes or a new revision is taken
python -m kicad_fusion.review.workbench bind --root <project> \
    --specification <specification.yaml> [--decision-sheet <sheet.md>] \
    [--decisions <decision-record.md>] [--statements <later-statements.md>] \
    [--model-map <model-map.json>] [--model-check <model-fit.json>] \
    [--fiducial-check <fiducials.json>] [--holes-check <holes.json>] [--gate-checks]
python -m kicad_fusion.cli review refresh --root <project>
python -m kicad_fusion.cli review serve   --root <project> --port <port>
# then open  http://127.0.0.1:<port>/epdp      (or /workbench)
```

`bind` (exit `0`, or `2` on a missing, outside-the-root or unreadable file)
declares the named files as inputs in `review-source.json` with their sha256,
sets `page.workbench` and one role key per file in the policy, and re-pins the
policy. Every option is optional; roles that are not named keep their binding,
and a specification must be bound or given. From then on the files are inputs
like the board: a changed file makes `review refresh` fail with exit `2`
(*Source hash mismatch*) until it is bound again, the delivery keeps an
immutable copy, and the page reads only that copy.

**A revision switch is a bind.** Naming a role again, with the same file after
an edit or with another file such as the next revision of the specification,
replaces the binding. The report has one entry per named role: what the file
contains (rows, revision, superseded rows, questions, decisions, statements,
parts and mismatches), `previous` (the record it replaced, or `null`), `changed`,
and for the specification `previous_revision` and `switched_file`.

**A bind writes both of its files or neither.** Each is written in full beside
its target and then moved over it. Measured on a volume with no free space: the
first version wrote in place and left a pinned policy of zero bytes.

A project that did not opt in gets no `workbench.html` and no link. An opted-in
`review.html` differs by one navigation link, *EPDP*, and by the agent chat: the same
panel as on the EPDP page (`agent_chat.html`, `.js`, `.css`), as a sidebar opened from
the *Chat* tab on the right edge. The server only serves pages linked from the entry page.

The schematic pane needs schematic evidence
(`python -m kicad_fusion.review.schematic`, see schematic-review.md). Without
it the pane says so and the board still takes selections.

## What is real

- **Schematic and board panes** are the review page's own modules, data blobs
  and DOM (`page.board_fragment()`, `page.board_blob_lines()`,
  `schematic.render()`), not copies. 2D, 3D, layers, pours, findings and the
  shared component selection behave as on the review page, and the task API
  sees the same review identity.
- **Board pane, sized to the board.** The shape is read from the viewer's own
  fit view (`DATA.fit_view`). A long, thin board (fit view at least 2.5 times
  wider than tall) gets the full width of its pane at the height that fit view
  needs, and the layers panel sits under the stage; any other board keeps the
  panel at the side. Nothing is zoomed by the shell: the stage has the shape of
  the fit view and the viewer's own `Fit board` does the rest, on load and on
  every resize. In 3D the page asks the viewer for its pane fit
  (`window.BOARD3D_OPTIONS={fit:'pane'}`, set by this page only): a view preset
  is placed so the model's bounding box fills the canvas in its limiting
  direction, and a resize frames it again while the camera is still where the
  preset left it. Without the option the viewer's preset distance is unchanged.
- **Schematic pane.** The check badges are in the pane header and the evidence
  sections in an *Evidence* popover there, so the drawing has the height of the
  pane. A sheet opens, the first time it is visited, at the viewer's own *Read
  labels* size (16 px labels), centred on the parts of that sheet; *Whole sheet*
  is one click away, and a sheet that was visited before reopens where it was
  left (the viewer's own per-sheet memory, for the page session). The page only
  sets the viewer's option (`window.SCHEMATIC_REVIEW_OPTIONS={firstView:'read'}`);
  the review page does not set it and still opens at the whole sheet. The badge
  *Wires drawn* is the schematic evidence's own check that every wire and
  junction of each sheet is drawn in the export
  ([schematic-review.md](schematic-review.md)).
- **Board checks** first in the findings area, above the model check:
  *Fiducials for assembly* (`verify/fiducials.py`) and *Holes*
  (`verify/holes.py`), each the bound report of its tool, one line with the
  verdict and the report's summary until it is opened. Per side the fiducial check says `pass`, `finding`,
  `not verified`, `not required` or `waived by owner`, the last always with who
  confirmed the exception and when; a finding selects the part it names in both
  viewers; the holes check lists every hole-like feature with its kind. Without
  a bound report the line says *not checked*. A report made for another board,
  a report whose verdict, exit code or review status contradicts its own
  content, and a report bound in the other check's role are refused with exit
  `2`.

  **Shown is not counted.** A bound report is a panel on this page and nothing
  more: `kfr review status` does not read it. `bind --gate-checks` also
  registers each board check report named in the same command as a review
  check that reuses the report as evidence (`board_fiducial-check`,
  `board_holes-check`, gate `B0` *Board checks*, added when the policy has
  none). From the next refresh the report's own result is a row of the status:
  holes findings and fiducial findings make it exit `5`, an unverified fiducial
  clause exit `6`. An owner's fiducial exception reads `passed` there, because
  the review's check vocabulary has no word for an exception, and its sentence
  starts with the waiver, who and when. The option is separate and explicit
  because it changes what the project's review counts, which is the owner's or
  the lead's decision: the command never does it unasked, reports what it
  added (`checks_registered`, `gate_added`), adds nothing twice and never
  removes a check. A report written before the tools stated a review status
  (`status`, `finding`) is refused with exit `2`: run the check again.
- **Max** on a pane header gives that pane the whole work area; the same button
  restores the layout. Not on the one-view layout.
- **Specification pane**: every requirement of the bound file (id, statement,
  value, status, origin). `O` marks a statement of the owner, `A` a proposal of
  the agent, `D` a derived or recovered row. A row with `source.decided` carries
  the mark *your decision* (`owner`) or *your decision on recommendation*
  (`owner-on-recommendation`); `source.wording: agent` is said in the inspector.
  Filters by origin and status. The headline shows the counts of unverified,
  passed and failed rows. An optional `bind --verification <assessment.json>`
  pins a scoped assessment against the exact board and specification. The JSON
  record has `schema_version: 1`, `board_sha256`, `specification_sha256`,
  and a `rows` object keyed by requirement ID. Each result names its `verdict`
  (`pass`, `fail`, or `not_verified`), `summary`, `evidence_role` and
  `evidence_sha256`. The evidence must be a declared input with that hash and a supported current-board
  report: holes, fiducials or model-fit (with the matching bound model map).
  Specifications, planning documents and raw design inputs cannot verify themselves;
  unsupported report formats are refused. Evidence bytes and report board bindings
  are rechecked, not just the assessment's declaration.
  The requirement inspector shows the result and evidence pin. An assessment
  covers the stated requirement, while the source report keeps its own verdict.
- **Superseded rows** (`status: superseded`) are shown struck through with a
  button to the row in `superseded_by`, the reason and the status they had
  before. They are not open requirements: the headline total leaves them out
  and says how many, and the *superseded rows* filter shows or hides them.
- **Decisions view** (rail entry *Decis.*, a pane beside the specification):
  one card per decision of the bound decision record, with who decided as the
  record says it, expandable to the full text of the file rendered from parsed
  blocks. **Not decided** items of the record are listed apart as *not decided*
  and are never cards. **Your statements** lists the bound later statements
  with what each replaces or adds.
- **Links, both ways.** A requirement whose `source.ref` holds a decision's
  identifier shows that decision as a chip and jumps to it; a decision lists the
  rows that cite it, and selecting it (opening the card, or *Show these rows*)
  filters the specification to them. A statement lists the rows whose
  statement, rationale or supersession reason says `addendum N` or
  `statement N`; that link is a reading of prose and is labelled *named in the
  row's text ... (not an approved trace)*. A row that cites the record or the
  statements file as a whole (through an entry of the specification's
  `references` list whose path ends in the bound file's name) is listed as
  citing the file, not one decision.
- **Live link to the design**: selecting a requirement selects, in both
  viewers, the parts whose reference designator occurs literally in its
  statement or criteria and exists in the design. The inspector labels this
  *named in the requirement text (not an approved allocation)*; a row that
  names nothing says *no design element named*. Selecting a part lists the
  requirements that name it.
- **3D model status** in the inspector, for a selected part: the source the
  model map names, each check of the bound model check result with its status
  (`pass`, `mismatch`, `not checked` with its reason) and measured values, and a
  plain summary. A part without a model says *no model:* and the reason; a
  project without a check result says *not checked*. The mismatches are also
  listed in the findings area as findings of their own kind, with the part
  selectable. **Nothing is checked in the browser or by this page**: every
  status and value is the report's. A result recorded for another board or
  another model map, a summary that does not list the mismatches of its parts,
  and a status outside the three above are refused with exit `2`.
- **Waiting on you**: the first-questions table of the decision sheet (section
  `A.`), one card per question; the inspector shows the question, why it
  matters and what it unblocks. *All* lists every question and, collapsed under
  them, the sheet's *Answered ...* table. Read-only.
- **Status bar**: sha256 of the review, board, schematic, specification and
  decision sheet from the build, and of the page itself from the server
  (`/health` `page_hashes`); on the two widest layouts also of the decision
  record, the statements and the model check. The Decisions pane header shows
  the decision record's hash on every layout.
- **Findings** tab: the review page's findings panel, moved as a node, under the
  model check list.
- **Scope** button in the board pane header: the review page's own *Board view
  scope and limitations* note (`page.scope_note()`).
- **Profiles**: read from the specification; `Profiles N` states the total and
  lists every profile with its full text.
- **Nothing on the rails is cut mid-item.** Gate names give way first; a waiting
  card or profile chip that does not fit is not drawn, and `All N` /
  `Profiles N` state the total and open the rest.

## What is empty, and says so

Plan (*No dates yet. You set them.*), Cost (*No cost workbook yet.*). Chat starts
disabled and connects only when its local server backend is configured; an
unavailable provider is explicitly marked *not connected*. The gate rail is fixed text (PG1 in
work, the rest not started) and is marked as not read from gate records.
Decisions are not recorded: *read-only: decisions are recorded in the next
step*. Without the file: *No decision record is bound.*, *No owner statements
are bound.*, *not checked: no model map and no model check result are bound to
this review*.

## Chat storage and shared implementation

Chat belongs to the **project**, not to the repository checkout, a browser tab,
or a particular frozen review preparation. The storage boundary applies to both
the user-visible transcript and provider-native resumable state:

| Location | Contents |
|---|---|
| Repository `src/kicad_fusion/review/` | Shared server code, provider adapters and UI assets. |
| Repository `tests/` and `docs/` | Reusable verification and setup/behavior documentation. |
| Playground `review-chat.json` | Project-specific launch settings: working repository, installed executable argv, permission mode and relative data locations. |
| Playground `review/chat.sqlite3` | Durable chat messages, current provider session IDs, turn state and failures. |
| Playground `review/chat/codex/` | Codex-native sessions, SQLite state and logs for this project. |
| Machine `~/.kfr/codex-runtime/<project-key>/` | Isolated Codex home for plugins, system skills and other runtime tooling; override its parent with `KFR_CODEX_RUNTIME_HOME`. |
| Machine credential store | Authentication credentials, separate from transferable project data. |
| Machine `~/.kfr/review-chat.json` (or `KFR_REVIEW_CHAT_TEMPLATE`) | The chat template: this machine's executables and repository. `workbench bind` writes a project's `review-chat.json` from it when the project has none, with every `{playground}` replaced by the project folder (Claude's `allow_edits_in`). It names no session (`fork_from` is refused). |

**The chat starts every time, or `serve` says why.** A review with the EPDP page is refused by
`kfr review serve` (exit `2`, with the reason and the fix) when its chat cannot start: no
`review-chat.json`, a provider executable that does not exist, Codex not signed in for the
project, or another server already running for the project. The page's Codex keeps its login in
the OS keyring per isolated machine-side Codex home, so a new project starts signed out: sign it in once with
`python -m kicad_fusion.review.codex_chat login --root <playground>` (`... status --root` reports
what the chat still lacks). `--allow-no-chat` serves it anyway, deliberately. The server takes its port
exclusively: a second server on the same port fails instead of silently sharing it (measured on
Windows, where address reuse let two servers bind one port and the older one, started without
chat, answered every request).

The default paths are data-relative and configurable. `codex_chat.configured`
resolves both transcript and native-state paths beneath the supplied playground
root and refuses paths that escape it, including resolved links. The provider's
working directory is independently configured as the code repository. It passes
a machine-side `CODEX_HOME` and project-local `CODEX_SQLITE_HOME`, `sqlite_home` and `log_dir` to
the child process; it never changes the editor's global environment or implicitly
resumes its current conversation. Credentials use the OS keyring; no login cache
is copied into the playground. A fresh project profile may need a separate login.

One agent selector is intended for the page, with separate conversations per
provider within each project. Switching agents must not transfer session IDs,
drafts or transcript contents between providers. Reloading the page keeps the
last-selected available agent, stored in the playground chat database (shared
across browsers and review revisions for that project). If that agent is no
longer configured, the page selects the first available agent. Switching agents
does not start a turn or copy history. Reloading also keeps the
server-owned turn and stored history; restarting the server marks unfinished
turns interrupted rather than silently repeating a potentially modifying prompt.
New conversation starts a new provider session and retains the earlier visible
messages as history. Chat does not approve requirements or change gate results.

The current Codex prototype uses explicit owned UUIDs with `codex exec --json`
and `exec resume`, never `--last`. Sandbox modes are restricted to `read-only`
and `workspace-write`; approval requests are denied in this headless adapter,
not bypassed. An integration requiring interactive approvals needs to expose
those requests explicitly. Browser POSTs require the existing loopback origin,
review token and current page hash; executable paths and permission mode cannot
be supplied in a browser message. No chat files are public downloads merely
because they exist under the playground.

On Windows, the isolated Codex profile needs a working Windows sandbox. Set
`windows_sandbox` in the project's `review-chat.json` to the implementation
provisioned for that machine (`mxc`, `elevated` or `unelevated`). No sandbox bypass
is available. A missing selection can downgrade the effective session to read-only
and reject shell commands, even if workspace-write was requested. The panel labels
the permission mode **requested**; it is not proof that commands have access.
The adapter puts sandbox/workspace options on `exec`, including when resuming, and
adds the project root alongside the repository for workspace-write sessions.
Verify a real read in both folders after setup; a text-only reply proves neither.
The Windows modes and setup requirements are described in the
[official Windows sandbox guide](https://learn.chatgpt.com/docs/windows/windows-sandbox).
In a native CLI check, selecting the available MXC implementation restored local
reads without bypassing the sandbox; initial and resumed image turns both worked.
This machine's result is not a guarantee that MXC is available on another machine.

Recheck project/provider isolation, persistence, cancellation and HTTP request
boundaries with `PYTHONPATH=src python -m unittest tests.test_codex_chat`.

**Queue and send now.** While an agent works, a message can wait in that agent's queue
(*Queue*, or Ctrl/Cmd+Enter) or go at once (*Send now*: the current turn stops and the
message is sent next, ahead of the queue). Queued messages are sent in order as each turn
ends; each can be removed before it is sent. *Stop* also pauses the queue until *Run queue*
or the next message. The queue is kept in the project's chat database (`queue` table), so it
survives a reload and a server restart; a restarted server holds it paused instead of
sending on its own. API: `send` takes `delivery` `queue` or `now` (without it a busy agent
refuses, as before), `queue-remove` takes the queued `id`, `queue-run` resumes.

**Claude provider** (`review/claude_chat.py`). An optional `claude` block in
`review-chat.json` (`command` argv, `workspace`, `permission_mode` one of
`default` / `acceptEdits` / `plan`, optional `fork_from`, optional `model`) adds Claude
to the same selector. One headless turn per message (`claude -p --output-format
stream-json`), resumed by the owned session id. With `fork_from` the first turn copies
that session (`--resume <id> --fork-session`) and continues under its own id, so an
editor holding the original is never written to. Permissions are asked **on the
page**: each request the CLI raises (`--permission-prompt-tool stdio`) holds the turn and
shows a card with *Allow once*, *Deny* and an
*Always allow in this project* button, which keeps a narrow rule (the CLI's own rule
suggestion, else the file's folder, the exact command or the domain) in
`review/chat/claude-allowed.json` and passes it on every later turn; Stop withdraws open
requests. The **Permissions** selector (Ask, Accept edits, Auto, Plan only) sets the
CLI's permission mode from the next message on and is kept in
`review/chat/claude-mode.json`; bypass modes are not offered. Text is
shown while it is written. Replies are drawn as a small markdown subset (headings,
lists, `code`, **bold**, emphasis, blockquotes, tables and fenced blocks) with text
nodes only, never model-supplied HTML. HTTP(S) Markdown links are clickable.

For both agents: **Attach file** (or dropping files on the conversation) saves each file,
up to 8 MB, into `<project>/inbox/chat/` under a server-chosen name (date, counter,
sanitized name; never overwritten). Screenshots can also be pasted from the clipboard.
PNG, JPEG, GIF and WebP images have removable draft previews and are sent as native
image inputs (Codex `--image`, Claude image content blocks), not merely paths in a
prompt. At most four images accompany a message; their references and hashes remain
in the project transcript. The server checks inbox containment and uploaded hashes
before invoking the provider. Image-only messages are supported. Switching providers
keeps drafts separate, including an upload that finishes after switching. Draft
previews are temporary browser state; only sent attachments persist in chat history.
Other files add their path and sha256 to the message. **Send
selection** adds what is selected on the page (the selection chip, selected components)
as a compact reference. Recheck with `PYTHONPATH=src python -m unittest
tests.test_claude_chat`.
Screenshot reference checks: `python -m unittest tests.test_chat_images tests.test_codex_chat`.
Browser interaction and Markdown safety: `node tests/browser/probe_agent_chat.mjs`.
The browser fixture uses the real UI with a fake backend; native provider image
delivery must also be checked against the installed CLI when changing its protocol.
Real-provider authentication/resume and integration with the concurrently developed
Claude chat host are **not_verified** until exercised against that interface.

## Measured viewer limits

- **Whole-sheet schematic text stays small.** A schematic sheet is drawn at one
  scale; on a sheet about 440 x 330 drawing units with 1.27-unit labels, labels
  are about 3 px at 3440 x 1440 and 2 px at 1920 x 1080 and 1366 x 768 however
  the pane is arranged (the probe prints the viewer's own figure). That is why
  the page opens a sheet at reading size and not at *Whole sheet*: at reading
  size only a part of a large sheet is in the pane, and the overview in the
  corner, the wheel, a drag and *Whole sheet* reach the rest.
- **A fiducial or a hole that is a drawing is drawn as one.** Copper graphics of
  a footprint are in the *Copper pads / vias* layer of their side, their mask
  circles in *Solder-mask edges*, and a circle on the outline layer in *Outline
  cut-outs (not drills)*, which the layer list shows only for a board that has
  one ([board-review.md](board-review.md)). Text drawn on copper is not drawn.
  The viewer's legend sentence (*Dashed ring: cut-out in the outline, not a
  drill (n); it is in no drill file.*) stands at the end of the layer list,
  which is out of sight in this shell, so for a board that has a cut-out the
  board pane's head repeats that sentence in the 2D view (it describes the 2D
  drawing, so not in 3D); it gives way to the pane's buttons on a narrow pane,
  and the layer entry carries it as a tooltip too.
- **3D isometric views** are framed by the model's bounding box, so a long
  board seen diagonally is limited by its near corner and does not span the
  pane; the *Top* and *Bottom* views do.

## Not built

- Net links. The viewers select parts only; a requirement that names a net
  links to nothing.
- An allocation table, verification records, any verdict other than
  `not_verified`.
- Recording a decision or an answer; mapping a question's "unblocks" text to
  requirement rows; linking a decision's own cross-references in the
  specification (`system_context.decisions`) - only `source.ref` is read.
- Parts, Release, Work and Files views (they are links to `review.html`),
  KiCad mode and its *Open KiCad project* shortcut, splitters and per-screen
  layout memory.
- A live *stale* mark. The page is a frozen build: a changed input is caught by
  the next refresh and by the hash in the status bar.

## Known traps

- `kfr review playground` rewrites `review-source.json` and
  `review-policy.json`, which drops every role bound here and the schematic
  role without a message. The page then says *No project specification*; bind
  again.
- A bound file that cannot be read stops the whole review build with exit `2`,
  like any other declared input. That includes a model check result whose
  board or model-map hash is not the bound one: run the check again, then bind
  it again.
- The specification is read by `ir.spec.parse_document(flow=True)`. An entry
  of a flow mapping without `key: value` is a key without a value, as YAML
  defines; the file is valid and each such entry is listed under the rows as a
  reader note. `tests/test_spec_flow_reference.py` compares the reader with a
  strict load of the same data.

## Check it

```bash
PYTHONPATH=src python -m unittest tests.test_review_workbench tests.test_review_workbench_inputs \
    tests.test_spec_flow tests.test_spec_flow_reference tests.test_review_project_spec \
    tests.test_review_spec_revision tests.test_review_decision_sheet tests.test_review_decision_record \
    tests.test_review_model_status tests.test_review_requirement_links tests.test_review_server \
    tests.test_review_board_checks tests.test_review_board_graphics
node tests/browser/probe_workbench.mjs http://127.0.0.1:<port>/epdp <screenshot folder>
```

The probe opens the page at 3440x1440, 2560x1440, 1920x1080 and 1366x768. At
each size it asserts that the document does not scroll and nothing reaches past
the right edge, that no gate, chip or card is cut, that a long board spans its
pane and the schematic stage uses its pane, that the page's own Top and Bottom
buttons show every part of that side and a bottom part can be picked with a
real click, the requirement, decision, statement and superseded-row links, the
answered list, and the 3D model status against the bound report. At the widest
and the smallest size it drives the page's 3D control and the viewer's Top and
Bottom views and checks that every modelled part of that side is in the scene,
in the frame and on that side of the board body. It writes seven screenshots at
those two sizes and four at the others, then checks the review page beside it.
It sends nothing to the task API, and every expected value is taken from the
page's own data, never from a name written in the probe.

The viewers' own selection contract (real clicks on board, schematic and 3D,
the separate schematic tab) is the check exported by
`tests/browser/probe_component_selection.mjs`. `probe_schematic_review.mjs`
reaches it only after theme, notes and workspace assertions that need a
schematic with wires of the default colour, so on a project without them it
stops first. `probe_review_selection.mjs` runs that same unedited check alone:

```bash
node tests/browser/probe_review_selection.mjs <served review.html URL> <folder>
node tests/browser/probe_review_selection.mjs <served workbench.html URL> <folder> --window=2000x1100
```

On the workbench it needs a window that shows schematic and board side by side
(1600 px of page width or more); in a narrower one the page shows one view at a
time, the check's schematic clicks land on the board, and it fails.

`tests/browser/eval_page.mjs <URL> <W>x<H> <ready expression> [expression ...]
[--shot=out.png]` prints values measured on the served page at a window size;
it is the instrument behind the layout statements above.

Chat readiness accepts executable names resolved through the server's `PATH`,
absolute executable paths, and explicit relative paths resolved against the
provider's workspace. With `--allow-no-chat`, a configuration error is reported
as a warning and the server starts with chat disabled; without the flag, startup
refuses the configuration. Workbench binding validates a new chat template before
committing its source and policy changes, so an invalid template leaves those
files unchanged.

## Next

Record the owner's decisions and answers; an allocation table to replace the
text link; verification records behind the verdict; gate states from gate
records; net selection in the viewers; plan and cost inputs.

Queue safety: starting a new conversation requires finishing or removing that
provider's queued messages first; queued instructions cannot cross the session
boundary. If a queued worker cannot start, its message stays queued and the queue
pauses for an explicit retry. Queue removal and transcript insertion are committed
together before the worker can run; a failed startup leaves no phantom running turn
or duplicate user message.

## Migrating older Codex cache layouts

The runtime home links its session, archived-session, SQLite, log and thread-lock
directories inward to project data. The project contains no outward tooling links.
This preserves raw native history as well as the page transcript; a renamed or
relocated project state path produces a distinct machine runtime. Runtime roots
inside the project are refused. Directory links are checked on each launch.

Existing homes are not silently renamed and credentials are never copied. Sign
in to the new home with the command above, then stop the project's review server
only after its turns and queue are idle. Run:

```powershell
python -m kicad_fusion.review.codex_chat migrate-runtime --root <playground> --archive <new-archive-outside-project.zip>
python -m kicad_fusion.project_data audit --root <playground>
```

Migration takes the chat-storage lock, requires native sign-in to succeed, archives
the old executable/plugin files and verifies their machine-side copies before
retiring them. It refuses unrelated tooling in the project or conflicting cached
bytes. Native session files, databases and old credential files remain untouched.
Restart the server after migration. The recovery archive and hash are retained
outside the project; no audit exclusions are introduced.

Codex's home and database controls are described in the
[official configuration reference](https://developers.openai.com/codex/config-reference/).
The directory links are this repository's storage arrangement, not an undocumented
Codex cache-path setting.

Requirement assessments are validated on every bind while retained, including
specification-only and evidence-only changes. A stale assessment refuses the bind
before source or policy changes are written. Supply a matching `--verification`
in the same call, or explicitly use `--clear-verification` to remove the assessment
binding and return its requirements to `not_verified`. The clear operation reports
the prior binding and does not delete the evidence file. It cannot be combined
with `--verification`. Report validation establishes evidence identity and integrity;
a scoped assessment still requires substantive review of what the evidence proves.
