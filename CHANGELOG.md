# Changelog

This file records software changes. CAD and project revision history belongs in
each project's playground. Release numbers start at 0.1.0; older Git history is
retained without assigning retrospective release numbers.

## 0.2.0 — unreleased

Release blocked pending full qualification (owner decision 2026-11-29; see
`docs/releases/generalisation-0.2.0-review.md`; candidate `c21c32d` reviewed in
`docs/releases/generalisation-0.2.0-c21c32d.md`). Changes since 0.1.0:

### Fusion to KiCad conversion

- A Fusion design's layer stack table is written into the KiCad board layer for layer
  (copper, cores and prepregs, solder mask, surface finish); the board thickness follows
  from it. A source without a stack table keeps the engine default, as before. A
  fabricator's confirmation of the stack stays `not_verified`.
- Schematic symbol circles keep their size and fill: the converter read the wrong
  attribute and drew every circle as a dot. A width-0 circle (a filled disc) is written
  with KiCad's `outline` fill; KiCad 10 refuses a symbol library holding `solid`.
- A schematic rotation with no measurable instance (for example a pinless mirrored
  symbol) takes the analytic rule instead of stopping the conversion.
- Parts KiCad's importer renames (`UNK9` for symbol `9`) are accepted by board
  revisions, link repair and STEP import; fractional rotations are handled.

### Revisions, read-back and ground truth

- KiCad read-back works on a fresh playground (no earlier revision plan needed).
- `review.source_stack_revision` publishes the source layer stack onto an existing
  review's board, changing only the stack and thickness.
- `review.model_revision` puts the component models of a STEP assembly into the
  review's KiCad project; a published revision carries the models its board names.
- `python -m kicad_fusion.ir.design_truth --root <playground>` captures and binds a
  ground-truth revision for a review without a native export; models inside the
  project are pinned with it.
- The board-revision worker script loads again (a module-level relative import broke
  every worker run); a guard test covers worker scripts.
- Revision verdicts and model hashes are checked more strictly.

### 3D

- The STEP review accepts one rigid frame offset of the whole board, applied and
  reported; any other offset is refused. The STEP board slab is compared with KiCad's
  board body (thickness less outer copper and mask), not its total.
- Per-part 3D model bindings across KiCad and Fusion are reported, with equivalence
  `not_verified`.

### Review page and EPDP

- Copper pours: one list entry per pour (net and layer), drawn in their layer's copper
  colour; keep-out areas are kept apart from pours.
- Footprint rule areas are drawn where KiCad stores them (they were drawn at twice the
  footprint's position, outside the board).
- The review page of an EPDP project carries the agent chat as a sidebar.
- The board size label is rounded; the board review navigation stays below the header.

### Agent chat

- While an agent works, a message can be queued or sent now (the current turn stops
  first); the queue survives reloads and restarts and pauses after Stop.
- `workbench bind` writes a project's chat configuration from the machine template
  `~/.kfr/review-chat.json` (or `KFR_REVIEW_CHAT_TEMPLATE`).
- `kfr review serve` refuses an EPDP review whose chat cannot start and says why
  (missing configuration or executable, Codex not signed in, another server for the
  project); `--allow-no-chat` overrides. The server takes its port exclusively.
- `python -m kicad_fusion.review.codex_chat status|login --root <playground>` reports
  what the chat lacks and signs a project's Codex in.
- Local Ollama models join the page chat as agents (`ollama` block of `review-chat.json`,
  one agent per model): chat only, with no file or command access; the conversation is
  kept in the project and a thinking model shows its progress. `readiness` reports a
  daemon that does not answer and models that are not installed.
- Hermes Agent joins the page chat over ACP (`hermes` block of `review-chat.json`, one
  agent per model), so a local model can read, edit and run commands: Hermes's permission
  requests appear on the page (Allow once / Deny), Stop cancels the turn, the session is
  continued between messages and the mode selector offers Hermes's modes.
  `python -m kicad_fusion.review.hermes_chat probe` lists the models Hermes offers. On
  Windows, Hermes up to at least 0.19.0 needs its Git Bash probe started with
  `stdin=DEVNULL`, or its first file or shell tool hangs under ACP.
- Codex runtime tooling lives on the machine (`~/.kfr/codex-runtime/`); conversation
  data stays in the project.

### Packaging and release process

- The wheel ships the full review resource tree (including the nested 3D viewer) and
  the toolchain and registry snapshots; the schematic converter is adopted into the
  package and no longer imports from `vendor/`.
- Software releases require a generalisation review (`docs/generalisation-review.md`).
- `python -m kicad_fusion.review.live_terms --root <playground> --out <file>` proposes
  the local live-name list from playgrounds (every net name included); the list stays
  outside the repository. The scan matches short terms as whole tokens.

### Migration notes

- New Fusion conversions get the source layer stack and its thickness; boards converted
  earlier keep the engine default until `review.source_stack_revision` is run.
- Schematics converted before this version show symbol circles as dots; convert again.
- An EPDP review needs a working chat to be served: create `~/.kfr/review-chat.json`
  and sign Codex in per project, or serve with `--allow-no-chat`.
- Codex in the page chat signs in again once per project, in its new machine runtime;
  existing credentials are not copied.

## 0.1.0 — initial version (not yet tagged)

- Establish one software version source for the CLI and package metadata.
- Document version bumps, validation and annotated release tags.

Initial version of the existing repository code: CAD generation and exchange,
ground-truth capture, verification tools and the EPDP review interface.

This baseline is under development. A version number does not certify CAD
conversion fidelity, resolve known review findings or approve hardware release.
