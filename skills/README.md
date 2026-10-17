# Knowledge layer — reusable skills for any agent in this repo

Procedures that were learned the hard way on real boards, kept **in the repo** so they travel with it
instead of living in one agent's profile. Another agent opening this workspace can read them the same way.

Two kinds live here, and they have different owners:

- **Repo-native doctrine** — `kicad-pcb`, `kicad-design`, `bga-fanout`, `hardware-release`. Authored here, and this repo is
  their source of truth. They are board-independent by construction: `tests/test_doctrine_generic.py`
  fails the build if one names a board, a product or another checkout.
- **Mirrored from the Hermes skill store** (`~/AppData/Local/hermes/skills/<category>/<name>/`). These are
  copies, refreshed when a skill changes. If you edit one here, copy the change back upstream or it will
  be overwritten by the next mirror.

| Skill | Kind | Use it when |
|---|---|---|
| `kicad-pcb` | native | laying out or reviewing a board — geometry, masks, ground return, clearance classes, repeated placement, escape strategy and route quality |
| `bga-fanout` | native | a dense package's pins have to come out to lands and to probeable test access |
| `kicad-design` | native | a design decision needs a human to *look* at geometry rather than read a netlist |
| `hardware-release` | native | a board is going for quotation, fabrication or assembly — the seven gates, what stays frozen, and what has to be proven before bytes are ordered |
| `measuring-annotated-marks` | mirrored | a reviewer circles a region on a screenshot and you need it in millimetres — includes the calibration traps, the ink-isolation fixes, and the two-panel delivery rule |
| `pcb-route-repair` | mirrored | a router stalls or refuses nets — widen the envelope and free space *before* relaxing anything |
| `review-artifact-verification` | mirrored | machine-made work is about to be handed to a human to decide |
| `design-review-page` | mirrored | building the self-contained page that human reviews |
| `concurrent-agent-repo-work` | mirrored | another agent shares this repo |
| `git-repo-integrity` | mirrored | line endings or hashes diverge from HEAD |
| `change-watchdogs` | mirrored | a recurring job should report only real changes |
| `learnings-recorder` | mirrored | a session should record its own learnings |

Each directory holds `SKILL.md` plus its `scripts/` and `references/`. The loading mechanism is
agent-specific — Hermes uses `skill_view(name)`, Claude Code uses its own skill convention — the content
is identical.

## Why these and not everything

Only what applies to this repo's work: PCB layout doctrine and CAD review, releasing a design to a
fabricator, routing repair, verification discipline, and agent coordination on a shared worktree.
Generic coding skills stay in the agent's own store.
