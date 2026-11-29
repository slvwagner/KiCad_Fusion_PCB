# KiCad_Fusion_routing

The current development version is **0.2.0**. Run `kfr --version` to identify the installed
version. See the [changelog](CHANGELOG.md) and [versioning procedure](docs/versioning.md)
for release history and how to create the next version. Every release requires a
[generalisation review](docs/generalisation-review.md) of the code and built distribution.

**A reusable engineering workspace where a human owner and AI agents develop an electronic product
from requirements to a tested physical unit.** That is the vision of this repository and its
**EPDP**, the Electronic Product Development Process.

1. **Start with what the product must do.** A written specification defines functions, interfaces,
   constraints and acceptance tests. Design decisions should trace back to those requirements.
2. **Maintain one authoritative design—the ground truth.** KiCad and Fusion are editing tools connected
   to that design. The owner can edit in either, but accepted changes become a new ground-truth revision.
   Both CAD projects, libraries, 3D views and manufacturing outputs should then represent that same
   revision. Unsupported changes must be reported, never silently discarded.
3. **Let agents do engineering work, while the owner retains authority.** Agents can propose, generate,
   place, route, repair and verify. The owner decides requirements, trade-offs, exceptions, release and
   ordering. Fully autonomous spec-to-board generation is a capability, rather than the centre of the product.
4. **Use the EPDP page as the working interface.** It brings together specifications, schematics, PCB
   and 3D views, findings, decisions, agent chat, costs and planning. Decisions and unresolved findings
   should survive new revisions and computer restarts.
5. **Require evidence for progress.** KiCad provides native electrical and fabrication checks. Reports
   identify the exact files checked by hash. `not_verified` remains visible, and rules must never be
   weakened to obtain a passing result.
6. **Continue beyond CAD.** The intended process covers manufacturing preparation through manufacturer
   profiles (JLCPCB first), procurement, receiving the build, bring-up and testing against the specification.
   Its endpoint is a **bench-tested unit**, not automatically production readiness or certification.

**The repository contains the reusable machinery; each playground contains one project's requirements,
design, libraries/models, decisions, history and evidence.** Project-specific facts are inputs to the
tools, never assumptions embedded in their code.

**This is the intended product, not a claim that the complete cycle is implemented.** Substantial pieces
exist, but safe bidirectional ground truth, library reconciliation and equivalent 3D assemblies remain
incomplete. The capability summary below distinguishes available mechanisms from unfinished workflows;
consult the feature guides and verified evidence before relying on a capability. The [product specification](docs/product-spec.md),
[roadmap](docs/plan.md) and [EPDP process draft](docs/product-development-process.md) give the detail.
The process draft remains a proposal pending owner acceptance.

## How the project works

The owner and agents work through the **EPDP page**, backed by the `kfr` command-line tools.
KiCad and Fusion are the first CAD providers. KiCad is the working representation and reference
engine for netlists, ERC, DRC and fabrication output; using it internally does not make an edit
from Fusion less authoritative once that edit has been reviewed and accepted.

The intended design cycle is:

```mermaid
flowchart LR
    E[Saved KiCad or Fusion edits] --> I[Intake against the exact parent revision]
    I --> C[Classify changes and resolve conflicts]
    C --> T[Candidate ground-truth revision]
    T --> K[Generate KiCad project]
    T --> F[Generate Fusion design and libraries]
    K --> V[Verify outputs and review findings]
    F --> V
    V --> A[Accept and publish the new revision]
    A --> E
```

This diagram is the **target contract**, not a claim that every arrow handles every CAD feature.
An incoming change must be preserved, explicitly reconciled or rejected. An older return must
not silently overwrite newer work. A successful conversion of connectivity alone does not prove
that drawings, rules, libraries or 3D geometry survived.

The current ground truth is an immutable KiCad project snapshot with a library catalogue and
retained Fusion inputs. Complete provider-independent change reconciliation, self-contained
regeneration and equivalent 3D assemblies remain unfinished. See the
[exchange guide](docs/exchange.md) and [common-source workflow](docs/common-source-workflow.md).

The broader product lifecycle continues from concept and specification through architecture,
design review, manufacturing preparation, bring-up, verification and validation. Its proposed
PG0–PG6 gates, owner decisions and test records are defined in the
[EPDP process draft](docs/product-development-process.md).

## Repository and project data

| Location | Responsibility |
|---|---|
| This repository | Reusable code, schemas, validators, exporters, UI assets, neutral tests and generic documentation |
| A project's playground | Requirements, decisions, revision recipes, CAD, libraries, models, configuration, chat history, attachments and generated evidence |
| Machine configuration | Installed CAD/agent tools and authentication credentials |

A playground is a data project, not another automation checkout. Run tools from this repository
and pass project data as inputs. Generated HTML is an output artifact; edit its producer here.
Different component values, net names, manufacturers and model choices must not require a new
project-specific script. The [data-only project guide](docs/data-only-projects.md) describes the
boundary and how to archive and retire historical local scripts.

## Current capabilities and limits

Availability is not qualification for every design. Consult each command's report and the
[verified findings](docs/findings.md), including the scope of the measurements behind it.

| Area | Available mechanisms | Important limits |
|---|---|---|
| Review workspace | Schematic sheets, PCB and 3D views, linked component selection, findings, downloads and review state | Requires matching, bound evidence; the browser is not a CAD verification engine |
| EPDP page | Bound specifications, decisions and statements alongside the design; links to component and check evidence | Full planning, cost tracking and process-gate decision capture are not complete |
| Agent chat | Optional Claude/Codex selector, project chat history, screenshots, Markdown and saved agent selection | Requires provider setup; permission behavior differs by provider. It does not implicitly inherit an editor conversation |
| KiCad/Fusion exchange | Import, saved-edit capture, scoped readback, native Fusion export and reusable library generation | Supported changes vary by path; unrestricted two-way synchronization is not complete |
| Ground truth | Hashed immutable snapshots, local library materialization and export evidence | Complete dependency capture, library reconciliation and regeneration proof still have gaps |
| 3D | Portable model assignments, STEP inspection/export, derived review GLB and managed Fusion package references | Retaining a model or a cloud reference does not prove the same assembly exists in both providers |
| Routing | Gated general-router and KiCad-router passes, link closure, pour-island stitching, differential pairs, tuning and escape tools | Demonstrated cases are not universal completion guarantees; check stack, netclass and geometry support |
| Spec-to-design | Part resolution, schematic synthesis and a two-layer board synthesis slice | The synthesis slice is limited; it is distinct from routing an existing placed board |
| Verification and release | Native checks, evidence hashes, rule comparisons, fabrication clauses and procurement-package builders | Unverified engineering, supplier acceptance, bench testing and owner approval remain separate |

The detailed [product specification and feature ledger](docs/product-spec.md) describe the intended
product. The [roadmap](docs/plan.md) explains sequencing and architectural choices. Dated status
counts and historical test results in those documents are not a current release certificate.

## Setup

Run commands from the repository root. Placeholder paths below must be replaced with your own.

- **Python 3.11 or newer** for the package and CLI.
- **KiCad 10** for native CAD operations. Existing qualification includes 10.0.6; workflows can
  require an exact engine version. Check the project's recorded version before changing engines.
- **Node.js and Chrome** for browser probes.
- Optional geometry and routing dependencies are managed through `toolchain.json`; fetch only
  what the intended workflow needs. Some pinned binaries are platform/interpreter-specific.

PowerShell:

```powershell
$env:PYTHONPATH = 'src'
$env:KFR_KICAD_ROOT = '<KiCad installation root>'
function kfr { python -m kicad_fusion.cli @args }
kfr env
kfr --help
```

Bash:

```bash
export PYTHONPATH=src
export KFR_KICAD_ROOT='<KiCad installation root>'
kfr() { python -m kicad_fusion.cli "$@"; }
kfr env
kfr --help
```

These shell helpers run directly from the checkout. Alternatively, `python -m pip install -e .`
installs the `kfr` entry point declared in `pyproject.toml`. It does not install KiCad or the
optional native toolchain. `python -m kicad_fusion.cli` works without the helper.

Optional overrides are `KFR_KICAD_CLI`, `KFR_KICAD_PYTHON`, `KFR_KICAD_SYMBOLS` and
`KFR_KICAD_FOOTPRINTS`; see [environment discovery](src/kicad_fusion/env.py).

For STEP geometry support or placed-board routing, as needed:

```text
python -m kicad_fusion.toolchain fetch ocp_bindings
python -m kicad_fusion.toolchain fetch
python -m kicad_fusion.toolchain verify
```

The broader `fetch` command obtains the unscoped owned tools. Native KiCad router/fill builds
are separate optional steps; their source versions and hashes are recorded in
[toolchain.json](toolchain.json). See [native routing](src/kicad_fusion/autoroute/TOOLS.md).
Windows builds need the C++ toolchain and substantial disk space; `KFR_NATIVE_ROOT` selects the
build location and `KFR_PNS_BACKEND` selects the configured routing backend.

## Open a project for review

Create a **new or empty** playground from an existing KiCad project directory:

```text
kfr review playground --root <new-playground> --project <KiCad-project-directory>
kfr review verify --root <new-playground>
kfr review serve --root <new-playground> --port 8770
```

Open `http://127.0.0.1:8770/`. Keep the server running while using the page. A Fusion archive
can instead be supplied with `--fusion <design.f3z>`. Use `--no-3d` when deliberately building
without a 3D export; this does not establish model completeness. Other options are listed by
`kfr review playground --help`.

To enable the EPDP page, first place a supported project specification inside the playground,
then bind it as an input. The specification path is relative to the playground:

```text
python -m kicad_fusion.review.workbench bind --root <playground> --specification spec/specification.yaml
kfr review refresh --root <playground>
kfr review serve --root <playground> --port 8770
```

Use the second `serve` command only if no server is already running on that port. Open
`http://127.0.0.1:8770/epdp`. The [workbench guide](docs/workbench.md) explains specification
format, optional decision/model evidence, chat configuration and the page's remaining limits.

For an existing playground:

- `review refresh` rebuilds from its declared inputs and publishes the resulting review.
- `review verify` checks the selected delivery's hashes.
- `review status` reports the gate state; findings and unverified work have distinct exit codes.
- `review serve` serves the current review; it does not import unsaved editor changes.

Saved CAD changes must enter the appropriate intake workflow. Do not edit frozen deliveries or
update hashes merely to silence a mismatch. Refreshing HTML does not reload server code: after
backend changes, restart the server when agent turns have finished, then reopen the current page.

## Daily commands

Use `--help` for the precise arguments of each supported command. Some specialized tools are
Python modules rather than `kfr` subcommands; the linked guides identify their entry points.

| Task | Entry point or guide |
|---|---|
| Convert a Fusion archive | `kfr convert <design.f3z> --outdir <new-directory> --parity` |
| Capture and reconcile saved edits | `kfr exchange --help`; [exchange](docs/exchange.md), [common source](docs/common-source-workflow.md) |
| Audit schematic-to-board identity | `kfr project-links audit --board <board> --project <project-directory>` |
| Build the review's 3D evidence | `kfr review board3d --root <playground>`; [board review](docs/board-review.md) |
| Inspect model fit | `python -m kicad_fusion.verify.model_fit --help` |
| Inspect design rules | `python -m kicad_fusion.rules list`; `python -m kicad_fusion.rules check <project.kicad_pro>` |
| Route an existing placed board | `kfr route-board <board> --profile <routing-profile.json> --work <work-directory>` |
| Export or inspect assembled STEP | `kfr step --help`; [exchange](docs/exchange.md) |
| Recheck evidence | `kfr evidence <root> <manifest.json>` |
| Audit data-only project separation | `python -m kicad_fusion.project_data audit --root <playground>` |

Routing preferences and manufacturer profiles are project inputs. They do not authorize weaker
board constraints. Applying a rule or thickness decision requires the owner, its reason where
required, and the recorded authorization—not an agent choosing values to obtain a pass.

A small synthetic example is included for exploring the spec-to-design path. Use a fresh output
directory; this example is not evidence that an arbitrary product is ready to manufacture:

```text
kfr resolve boards/blink.yaml --out <output-directory>/resolve.json
kfr synth sch boards/blink.yaml --outdir <output-directory>
kfr route boards/blink.yaml --outdir <output-directory>
kfr gate fab boards/blink.yaml --outdir <output-directory>
```

The fabrication gate may report findings or unverified requirements. Inspect its manifest rather
than expecting a fixed clause count or forcing exit 0.

## Engineering rules and exit codes

| Code | Meaning |
|---|---|
| `0` | Everything within the command's stated scope passed |
| `5` | Findings are present: a violation or mismatch |
| `6` | A required clause could not be verified and has not been waived |
| `2` | Tooling or input failure, including changed input hashes |

A pass is always scoped: a successful export is not manufacturing approval.

- **Never relax a rule to make a check pass**, or change the gate definition to hide a failure.
- **Keep `not_verified` explicit.** Owner waivers require a reason, authorization and date;
  hard-clause failures cannot be turned into approval by an agent.
- **Bind claims to exact bytes.** Compare hashes rather than timestamps, and connectivity
  multisets rather than totals. A better-looking count can still hide a lost connection.
- **Use independent evidence.** Our reader agreeing with our writer is insufficient; native
  KiCad netlists, ERC/DRC and appropriate geometry checks must judge the generated artifacts.
- **Keep human authority explicit.** Agents prepare work; the owner decides requirements,
  exceptions, release and ordering. A recorded decision must identify the revision it concerns.

[AGENTS.md](AGENTS.md) is the working agreement. Commit, push and publication are separate acts;
finishing work is not authorization to perform them.

## Development and validation

Read [AGENTS.md](AGENTS.md), the [skills index](skills/README.md) and relevant
[verified findings](docs/findings.md) before building another implementation. Inspect existing
scripts and their docstrings; package `TOOLS.md` files provide inventories.

With `PYTHONPATH=src` set, run the default suite:

```text
python -m unittest discover -s tests
```

The suite does not require KiCad. Set `KFR_KICAD_ROOT` to enable applicable native tests;
`KFR_BROWSER_TESTS` opts into browser checks, and some corpus tests need additional fixture
configuration. Skipped tests are not evidence of qualification. Windows process-control tests
need permission to start and stop their own test children.

Optional test inputs are selected through the environment; keep their data in an
external project or verification folder:

| Variable | Input or opt-in |
| --- | --- |
| `KFR_KICAD_ROOT` | KiCad installation containing `bin/` and `share/` |
| `KFR_BROWSER_TESTS=1` | Enable headless browser tests; `CHROME_PATH` can select Chrome |
| `KFR_PARITY_CORPUS` | Folder containing `root-netlist-9.xml`, `root-netlist-10.xml`, and `root-netlist-resaved.xml` from the same real design |
| `KFR_REAL_ARCHIVE` | Real Fusion `.f3z` containing schematic and board documents |
| `KFR_FABOUT_TEST_STEP` | Real connector STEP fixture with a single body silhouette |
| `KFR_PROJECT_TERMS_FILE` | External UTF-8 list of project-specific names to exclude from source and tests, one term per line |

The native STEP/model tests also require OCP bindings. Enabling a test does not
guarantee it passes: retain its findings and inspect failures before changing code
or fixtures. Do not fabricate cross-engine evidence or change constraints to pass.

Useful focused checks:

```text
python -m unittest tests.test_no_literals tests.test_doctrine_generic
python -m kicad_fusion.ledger --check
python tools/inventory.py src/kicad_fusion/review --check
node tests/browser/probe_agent_chat.mjs
```

The ledger command checks its generated feature tables; it is not a fresh functional test of
all listed capabilities. Do not update claims of completion solely because a unit suite passes.

## Where things live

| Path | Contents |
|---|---|
| `src/kicad_fusion/ir`, `libs` | Format readers, design snapshots and library resolution |
| `src/kicad_fusion/synth`, `emit` | Design synthesis, CAD writers and conversion adapters |
| `src/kicad_fusion/roundtrip`, `review` | Intake/publication, review generation, agent chat and project evidence |
| `src/kicad_fusion/autoroute` | Routing passes and native-router integration |
| `src/kicad_fusion/verify`, `fab`, `procurement` | Checks, fabrication evidence and order-package preparation |
| `native`, `toolchain.json` | Native sources and owned toolchain definitions |
| `boards`, `checks`, `tests` | Synthetic examples, check registry and regression/browser tests |
| `skills`, `docs` | Reusable procedures, feature guides, roadmap and measured findings |
| `tools` | Repository utilities, inventories and job/event tooling |
| `vendor/PROVENANCE.md` | Provenance of retained historical code |

## Which document for what

| Question | Read |
|---|---|
| What is the product intended to become? | [Product specification](docs/product-spec.md), [roadmap](docs/plan.md) |
| How does the owner-led lifecycle work? | [EPDP draft](docs/product-development-process.md), [process research](docs/process-research.md) |
| How do I use the page and configure chat? | [Workbench](docs/workbench.md), [board review](docs/board-review.md) |
| How do I review or change a schematic? | [Schematic review](docs/schematic-review.md), [schematic revisions](docs/schematic-revisions.md), [pad connections](docs/pad-connections.md) |
| How do CAD returns and ground truth work? | [Exchange](docs/exchange.md), [common-source workflow](docs/common-source-workflow.md) |
| What belongs in a playground? | [Data-only projects](docs/data-only-projects.md), [working agreement](AGENTS.md) |
| What has actually been measured? | [Findings](docs/findings.md) |
| Where are the inspection and routing procedures? | [Inspection tools](docs/inspect-tools.md), [skills index](skills/README.md), [routing module index](src/kicad_fusion/autoroute/TOOLS.md) |
| What is the larger routing plan? | [Multi-layer routing plan](docs/large-board-routing-plan.md) |
