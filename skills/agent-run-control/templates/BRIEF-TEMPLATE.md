# Brief template — every section is required. A brief missing one is not ready to launch.

Copy this, fill every line, and only then launch the run. Each section exists because it was missing at least
once on a real project and the reviewer had to catch the consequences.

## 1. Deliverable

Exactly one artifact, named precisely — e.g. *"a `to fusion … .f3z` plus its matching `.flbr` in
`hardware/Fusion/`, with copies on the Desktop"*. A page, a board, a report or a plan is **not** a deliverable
unless this section names it as one.

## 2. The state it must carry

Which arrangement / revision / placement, **by name** — and critically, **the arrangement the reviewer agreed**,
not the baseline they were rejecting. If the arrangement is in dispute, this section blocks the launch until it
is settled.

## 3. Review gate

If the work changes placement, or any artifact the reviewer inspects:

> apply → **snapshot** (with a passing `verification.json`) → **render the review page** → **print both paths**
> → *then* continue.

A changed placement without its snapshot and page is not reviewable.

**The review page must carry the upload itself.** Put a **sticky header** on the page with the project name and a
labelled download button for **each** file — the `.f3z` and the `.flbr` — showing its **size and sha256**. Then the
reviewer takes the right files from the page they are already looking at, and can detect a wrong file by hash.
Re-inject after every new upload; the injection must be **idempotent** (replace, never duplicate) and must pick up
**whatever pair is newest**.

## 4. What it must not do

Named prohibitions. At minimum: the rejected arrangement; relaxing a clearance, a DRC severity or a netclass;
bypassing a gate; substituting an older bundle; implying anything that is not inside the artifact.

## 5. Test list — named, never "whatever is relevant"

Every check by filename, with the evidence artifact it writes. "Run the tests" degrades into "whichever seemed
relevant"; a list does not.

## 6. Proof, before reporting

- The artifact inside the bundle must match the source it claims — **counted, not asserted**.
- It must **differ from every previous bundle** (an unchanged input set produces an unchanged output and a green
  check).
- Run `verify_handoff.py`: **exit 0 → present it; any failure → report the failed check instead of the file.**

## 7. Handover block — the run is not finished without it

```
HANDOVER
  revision:                 <what it carries, with its hash>
  archive/library/manifest: <paths, sizes, sha256>
  tests:                    <each check, PASS/FAIL, with its evidence artifact>
  snapshot:                 <dir + verification.json result>
  contains / missing:       <with numbers>
  freshness:                <archive + member hashes vs every previous bundle>
```

## 8. Control

One line, always: *"At every milestone, and before you finish, re-read `AGENT-CONTROL.md` and follow anything new
in it."* Steering then costs no relaunch.

---

## Why these eight, and not diligence

| Mistake | Caught by | Caught earlier by |
|---|---|---|
| Stale upload handed over | the reviewer | §6, run before the message |
| A dozen relaunches | the reviewer's token bill | §8 control file |
| Placement gate omitted | the reviewer | §3 review gate |
| Snapshot directory offered as an upload | the reviewer | §1 named deliverable |
| "The pour is in it" / "there is no pour" | the reviewer | §6 counted-in-the-file check |
| Wrong test inputs (false FAILs) | the mechanism itself | its own loud failure — the one that worked |

The pattern: **the checks ran after the claim.** So these eight sections enforce a single rule:

> **No sentence about an artifact that a command has not just printed.**

Everything above is that rule made mechanical, because diligence is not a mechanism — and on real work the
reviewer was the first line of defence in six of six cases.
