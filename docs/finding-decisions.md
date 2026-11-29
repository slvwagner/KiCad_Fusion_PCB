# Finding decisions: exclusions across KiCad, Fusion and the review page

Status: **investigation and proposal, parked by the owner (2026-11-29).** Nothing here is
implemented. The open decision at the end is the owner's.

## The question

An owner excludes DRC findings in KiCad ("approved"). Does anything here know, and does the
decision survive a rebuild of the KiCad project from the ground truth, a round trip through
Fusion, and the review page? Today: no, in each of the three places, and each place keeps
its own incompatible form of the same decision.

## What exists today (measured 2026-11-28)

| Where | How a decision is stored | What it is bound to | Survives rebuild / round trip |
|---|---|---|---|
| KiCad | `.kicad_pro` `board.design_settings.drc_exclusions`: a list of `["<rule>\|<x nm>\|<y nm>\|<uuid A>\|<uuid B>", "<comment>"]` (ERC: `erc.erc_exclusions`) | KiCad item UUIDs and absolute board coordinates | No. The ground truth pins the review's project, not the editable copy KiCad saved into; a re-import from Fusion writes new UUIDs; moving the whole board moves the coordinates |
| Fusion | `drawing/board/errors/approved hash="6,1,ed3b…"` in the board document | an opaque hash Fusion computes; this repository can neither compute nor decode it | No. The native export clears the template's `<errors>` (`emit/fusion_board.py`) |
| Review page | a dismissal (`finding_dispositions`, `active`/`ignored` plus a message) in `.tools/review/tasks.sqlite3` | the finding's `stable_key`, a hash of the native DRC row (`review/drc_findings.py`), which changes when anything in the row changes | No. It is not part of the ground truth |
| Fabrication gate | waivers with `reason`, `authorized_by`, `date` (`fab/gate.py` `apply_waivers`) | a gate clause | A waiver only moves `not_verified`; a failing DRC stays failing, by design |

Where an owner's KiCad exclusions actually are: KiCad saves into the editable copy the review
page opens (`.tools/kicad-workspaces/<package sha256>/<project>/`). They reach the review only
through the KiCad read-back (`review.kicad_readback`), and the ground truth only after a new
capture (`python -m kicad_fusion.ir.design_truth --root <playground>`).

### How kicad-cli reports excluded findings

Measured on a board whose project excludes all 13 of its DRC findings:

| Options | Excluded findings in the JSON report | Exit code |
|---|---|---|
| `--severity-all` | all 13, each with `"excluded": true` (and the KiCad `comment`) | `5` |
| `--severity-error --severity-warning` | none | `0` |

Every DRC run in this repository uses `--severity-all`, so an exclusion never hides a finding
here. The review page and the gate do not read the `excluded` flag either: an excluded finding
counts as an ordinary open one. That is safe, but the owner's decision is invisible.

Re-check (any project with saved exclusions, on a scratch copy):

```bash
kicad-cli pcb drc --format json --severity-all --exit-code-violations -o all.json <board>
kicad-cli pcb drc --format json --severity-error --severity-warning --exit-code-violations -o plain.json <board>
# all.json: excluded rows present with "excluded": true, exit 5; plain.json: absent, exit 0
```

## Proposal: one decision record in the ground truth

A tool-neutral file in the design record, for example `decisions/finding-decisions.json`,
captured and pinned with the revision like every other project file. One entry per decision:

- **what**: the rule (normalised, e.g. `copper_edge_clearance`) and the objects in tool-neutral
  terms: part references and pads, net, layer, and the position relative to the board outline
  (not KiCad UUIDs, not absolute coordinates);
- **decision**: `excluded` (accepted as intended) with `reason`, `authorized_by` and `date`, all
  required, as the gate's waivers require;
- **tool identities, as evidence only**: the KiCad exclusion string, the Fusion approval hash
  where one is known, the review finding's key.

Each side connects to the record:

1. **KiCad in.** The read-back turns saved exclusions into decision candidates. One without a
   comment shows as *excluded in KiCad, reason missing*: visible, not accepted.
2. **KiCad out.** Generating the project from the ground truth writes `drc_exclusions` afresh,
   matched against the current DRC by rule, objects and outline-relative position, with the
   reason as KiCad's comment. Exclusions then survive rebuilds and re-imports.
3. **Review page.** Dismissing a finding asks for a reason and writes into the record; a matched
   finding shows *excluded: reason, who, date* and stays listed.
4. **Fusion.** Approval hashes cannot be produced here, so this side cannot be automatic. Two
   parts are possible: the export keeps the design's existing `<approved>` entries when the board
   geometry is unchanged, instead of clearing them; the Fusion read-back records them as
   *approved in Fusion, not matched*. Fusion otherwise shows those findings again, honestly.
5. **Gate.** Unchanged until the owner decides otherwise (below).

Suggested order, smallest first: (a) the review page shows KiCad's `excluded` flag per finding,
read-only; (b) the decision record with the KiCad read-back and the page dismissal; (c) writing
exclusions back into KiCad on generation; (d) Fusion: keep and read approvals.

## Open decision (owner)

Should a fully recorded exclusion (reason, name, date) take that finding out of the gate's DRC
count? Example: copper-to-edge findings at plated mounting holes that are intended. Today the
answer is no: a failing DRC is a fact, and `apply_waivers` cannot change a failing clause.
Changing it changes the gate's rule, which is the owner's decision, not an agent's.
