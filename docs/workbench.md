# Product workbench

The page where a product is developed: gates, what waits on the owner, the
specification, and the live schematic and board, in one fixed-height window.
This is the **first slice**. It is a second page of an ordinary review
preparation, built by the same build and served by the same loopback server as
`review.html` ([board-review.md](board-review.md),
[schematic-review.md](schematic-review.md)). Requirements for the page:
[product-development-process.md](product-development-process.md) section 11.

## Open it

```bash
# once per project, and again whenever the specification or the sheet changes
python -m kicad_fusion.review.workbench bind --root <project> \
    --specification <specification.yaml> [--decision-sheet <sheet.md>]
python -m kicad_fusion.cli review refresh --root <project>
python -m kicad_fusion.cli review serve   --root <project> --port <port>
# then open  http://127.0.0.1:<port>/workbench
```

`bind` (exit `0`, or `2` on a missing, outside-the-root or unreadable file)
declares the files as inputs in `review-source.json` with their sha256, sets
`page.workbench`, `page.specification_role` and `page.decision_sheet_role` in
the policy and re-pins the policy. From then on they are inputs like the board:
a changed file makes `review refresh` fail with exit `2` (*Source hash
mismatch*) until it is bound again, the delivery keeps an immutable copy, and
the page reads only that copy.

A project that did not opt in gets no `workbench.html` and an unchanged
`review.html`. An opted-in `review.html` differs by one navigation link to the
workbench; the server only serves pages linked from the entry page.

The schematic pane needs schematic evidence
(`python -m kicad_fusion.review.schematic`, see schematic-review.md). Without
it the pane says so and the board still takes selections.

## What is real

- **Schematic and board panes** are the review page's own modules, data blobs
  and DOM (`page.board_fragment()`, `page.board_blob_lines()`,
  `schematic.render()`), not copies. 2D, 3D, layers, pours, findings and the
  shared component selection behave as on the review page, and the task API
  sees the same review identity.
- **Specification pane**: every requirement of the bound file (id, statement,
  value, status, origin). `O` marks a statement of the owner, `A` a proposal of
  the agent, `D` a derived or recovered row. Filters by origin and status. The
  headline counts the rows that are **not verified**; no verification record is
  bound in this slice, so that is every row.
- **Live link**: selecting a requirement selects, in both viewers, the parts
  whose reference designator occurs literally in its statement or criteria and
  exists in the design. The inspector labels this *named in the requirement
  text (not an approved allocation)*; a row that names nothing says *no design
  element named*. Selecting a part lists the requirements that name it.
- **Waiting on you**: the first-questions table of the decision sheet (section
  `A.`), one card per question; the inspector shows the question, why it
  matters and what it unblocks. Read-only.
- **Status bar**: sha256 of the review, board, schematic, specification and
  decision sheet from the build, and of the page itself from the server
  (`/health` `page_hashes`).
- **Findings** tab: the review page's findings panel, moved as a node.
- **Scope** button in the board pane header: the review page's own *Board view
  scope and limitations* note (`page.scope_note()`), as a popover that closes
  on a click outside and on Escape.
- **Profiles**: read from the specification. The gate rail draws a chip only
  when it fits whole (a chip longer than its maximum ends in an ellipsis); the
  `Profiles N` button is on every layout, states the total and lists every
  profile with its full text in the inspector. Below 2200 px only the button
  is drawn.
- **Nothing on the rails is cut mid-item.** Gate names give way first (they end
  in an ellipsis); a waiting card or profile chip that does not fit is not
  drawn, and `All N` / `Profiles N` state the total and open the rest.

## What is empty, and says so

Plan (*No dates yet. You set them.*), Cost (*No cost workbook yet.*), Chat
(*Chat: not connected in this version.*). The gate rail is fixed text (PG1 in
work, the rest not started) and is marked as not read from gate records.
Decisions are not recorded: *read-only: decisions are recorded in the next
step*.

## Not built

- Net links. The viewers select parts only; a requirement that names a net
  links to nothing.
- An allocation table, verification records, any verdict other than
  `not_verified`.
- Recording a decision; the later-statements addendum; mapping a question's
  "unblocks" text to requirement rows.
- Parts, Release, Work and Files views (they are links to `review.html`),
  KiCad mode and its *Open KiCad project* shortcut (the menu links to the
  review page instead), splitters and per-screen layout memory.
- A live *stale* mark. The page is a frozen build: a changed specification is
  caught by the next refresh and by the hash in the status bar.

## Known traps

- `kfr review playground` rewrites `review-source.json` and
  `review-policy.json`, which drops the specification, decision-sheet and
  schematic roles without a message. The workbench then says *No project
  specification*; bind again.
- A bound specification that cannot be read stops the whole review build with
  exit `2`, like any other declared input.
- The specification is read by `ir.spec.parse_document(flow=True)`. An entry
  of a flow mapping without `key: value` is read as a key without a value, as
  YAML defines, and reported on the page under the list.

## Check it

```bash
PYTHONPATH=src python -m unittest tests.test_review_workbench tests.test_spec_flow \
    tests.test_review_project_spec tests.test_review_decision_sheet \
    tests.test_review_requirement_links tests.test_review_server
node tests/browser/probe_workbench.mjs http://127.0.0.1:<port>/workbench <screenshot folder>
```

The probe opens the page at 3440x1440 and 1366x768, asserts that no gate, chip
or card is cut, that `Profiles N` and Scope work, clicks a requirement and
asserts the named part is selected in the board and schematic viewers, then
checks the review page beside it. It sends nothing to the task API.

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
it is the instrument behind the "nothing is cut" statements above.

## Next

Record the owner's decisions; an allocation table to replace the text link;
verification records behind the verdict; gate states from gate records; net
selection in the viewers; plan and cost inputs.
