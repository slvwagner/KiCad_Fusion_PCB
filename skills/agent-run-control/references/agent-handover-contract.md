# The artifact contract for an agent's handover

Learned on a CAD session where the same stale artifact was handed over four times, each time with a green check.

## The failure shape

An agent works in an isolated worktree. The repo's tooling reads the main checkout. So every refresh succeeds
against a state that never contained the work: the review page renders, the validator passes,
`candidate_artifact_hashes_match: true` — and the artifact is two hours old. The check is not lying; it is
answering a different question than the one that matters.

Ask instead: **did the inputs the tool reads carry the new work?** Verify by timestamp and hash. Never by exit
code — an unchanged input set produces an unchanged output and a green check.

## The four checks that catch it

1. **Member matches the claim.** Open the bundle and read the artifact inside it; compare against the source it
   claims, by count (wires, vias, polygons, rows, records). "The bundle contains board X" is a claim until the
   member's numbers match X's.
2. **Freshness against every previous bundle.** An unchanged input set produces an unchanged output, so compare
   the bundle hash and the member hash against all earlier bundles — not just the newest.
3. **Companion files present.** An upload is usually a pair: the archive *and* its library (or schema, manifest,
   index). If the library's bytes are unchanged from the last accepted one, say that explicitly; never rename it
   to imply a new revision.
4. **Evidence files present.** If the agent says it ran tests, the test outputs must exist on disk. Absent
   evidence means not verified, however confident the summary.

## Container formats lie to keyword counts

A Fusion `.fbrd` is a nested ZIP of binary blobs, so searching its bytes for `polygonpour` returns **zero**
whatever the board holds — one agent reported "0 polygons" and another "5 polygonpour elements" about the same
file, both from keyword counts. Unwrap the container (`.fbrd` → inner ZIP → `electron.BlobParts/*.brd`) or use
the repo's own reader before drawing any conclusion.

## Presenting

Run the checks before anyone sees the artifact. Exit 0 → present it with absolute path, filename, size and hash.
Any FAIL → present the **failed check**, not the file. An unvalidated deliverable is a defect; calling it
"unvalidated" in the message does not convert it into a caveat.

## Reusable script

`D:\Projects\_routing-par\verify_handoff.py` implements checks 1–4 for `.f3z` board bundles (archive member wire/
via/polygon counts, freshness vs N previous bundles, claimed-board match, companion and evidence files, snapshot
self-test). Adapt the counting function for other artifact types.
