# Knowledge layer — reusable skills for any agent in this repo

Procedures that were learned the hard way on real boards, kept **in the repo** so they travel with it
instead of living in one agent's profile. Another agent opening this workspace can read them the same way.

Mirrored from the Hermes skill store (`~/AppData/Local/hermes/skills/<category>/<name>/`).

**Hermes is the source of truth.** These are copies, refreshed when a skill changes. If you edit one
here, copy the change back upstream or it will be overwritten by the next mirror.

| Skill | Use it when |
|---|---|
| `measuring-annotated-marks` | a reviewer circles a region on a screenshot and you need it in millimetres — includes the calibration traps, the ink-isolation fixes, and the two-panel delivery rule |
| `pcb-route-repair` | a router stalls or refuses nets — widen the envelope and free space *before* relaxing anything |
| `review-artifact-verification` | machine-made work is about to be handed to a human to decide |
| `design-review-page` | building the self-contained page that human reviews |
| `concurrent-agent-repo-work` | another agent shares this repo |
| `git-repo-integrity` | line endings or hashes diverge from HEAD |
| `change-watchdogs` | a recurring job should report only real changes |
| `learnings-recorder` | a session should record its own learnings |

Each directory holds `SKILL.md` plus its `scripts/` and `references/`. The loading mechanism is
agent-specific — Hermes uses `skill_view(name)`, Claude Code uses its own skill convention — the content
is identical.

## Why these and not everything

Only what applies to this repo's work: CAD review and measurement, routing repair, verification
discipline, and agent coordination on a shared worktree. Generic coding skills stay in the agent's own
store.
