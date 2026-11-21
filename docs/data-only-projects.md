# External projects hold data; this repository owns the tools

Keep CAD, configuration, component models, calibration records, review state and
generated evidence in the test project. Run automation from this checkout, with
`PYTHONPATH=src`. Do not add project-local Python, shell or JavaScript drivers.
Generated review HTML is an artifact produced by the repository, not a tooling
source. The standing boundary is also recorded in [AGENTS.md](../AGENTS.md).

## Audit and retire historical scripts

```powershell
$env:PYTHONPATH = 'src'
python -m kicad_fusion.project_data audit --root <project>
python -m kicad_fusion.project_data archive --root <project> --out <archive-outside-project.zip>
python -m kicad_fusion.project_data retire --root <project> --archive <archive-outside-project.zip> --sha256 <reported-archive-hash>
python -m kicad_fusion.project_data audit --root <project>
```

The audit exits `5` when code remains. Archival stores source and bytecode with
per-file hashes. Retirement verifies the whole archive and live file set before
removing individual matching files. A changed file blocks retirement. No CAD,
review state or other data file is a retirement target; directories are never
recursively deleted. Keep the recovery archive and its SHA256 outside the trial.

## Build a complete linked import from data

`python -m kicad_fusion.emit.linked_import --config <config.json> --out <new-project>`
composes the existing converter, local-footprint writer, path repair, netlist
checks and native DRC/ERC. Config paths resolve relative to the config file:

```json
{
  "board": "routed/design.kicad_pcb",
  "schematic": "source/design.sch",
  "name": "Design",
  "library": "ProjectFootprints",
  "expected_version": "10.0.6",
  "repairs": {
    "dedupe_circles": true,
    "remove_drill_overlays": true
  },
  "models": {
    "source-footprint-name": {
      "path": "models/body.step",
      "offset": [0, 0, 0],
      "rotate": [0, 0, 0],
      "scale": [1, 1, 1]
    }
  }
}
```

Model transforms must come from established calibration. An optional
`repairs.thickness_mm` restores an explicitly specified source thickness; it is
not a fabrication estimate or a tool-selected default. It is refused when the board
carries a detailed stackup that sums to another total; that case, and any thickness
change that needs a record of who decided it, goes through
`python -m kicad_fusion.board_thickness set`. Circular repairs remove
only a top-level Edge.Cuts circle repeated exactly in a footprint, or a
co-centred footprint circle fully contained in an existing round NPTH drill.
Drill sizes, pad geometry, copper and project rules do not change.

The output includes the root schematic **and all subsheets**, symbol and
footprint libraries, models, board/project files, netlists and a repair report.
All source terminals are compared using KiCad XML, which retains schematic-only
annotations that its PCB-oriented s-expression export omits. Physical terminals
are compared separately against the board. Footprints receive complete
root-excluded hierarchical paths. Source names stay global, preserving existing
board/netclass names. Fresh fills and native schematic-parity DRC follow.

Exit `5` means the candidate contains DRC/ERC findings; the project and reports
remain available. A clean candidate still exits `6` because a native editor
update and manufacturing qualification were not performed. The builder never
rewrites the input board or marks an unresolved engineering issue passed.

## Generate review evidence and outputs

`python -m kicad_fusion.review.native_evidence --board <board> --report <repair-report.json>
--prior <previous-findings.json> --groups <groups.json> --out <new-evidence-directory>`
binds the current results to the board. The groups file maps existing finding IDs
to native DRC types plus open/resolved titles. Fresh results determine status;
unknown types and all ERC findings remain visible. This preserves meaningful
finding identities without treating a prior green status as current evidence.

Use [the exchange workflow](exchange.md) to build the portable package and STEP.
`kfr review board3d` also reads model assignments already embedded in a portable
board; it resolves `${KIPRJMOD}`, pins model bytes and reports honest coverage.
Update the project's data-only review source/policy, then run `kfr review refresh`
and `kfr review verify`. Reviewer state stays in the review server's database.

Historical extraction and routing experiments need not be converted into a
second framework merely to retain them. Archive them, retain their resulting
data/evidence, and implement a reusable repository capability when that operation
is needed again. Never fall back to executing the archived local driver.
