# Always run the tests, and hand over only the latest

Two rules, both learned on real uploads. Mirrored from the sibling repo's knowledge layer.

## 1. Run the artifact's checks BEFORE it leaves your hands

An artifact you hand over is a claim. **"Unvalidated" is not a caveat on a deliverable, it is a defect in
it** — the recipient cannot see the difference, and a bundle that imports wrongly is worse than no bundle.

- **Run the checks that exist for that artifact type, every time, before offering it.** For a Fusion handoff:
  `build_fusion_import_bundle.py`, `check_eagle_consistency.py` (schematic vs board), `check_native_drc.py
  --cli`, `audit_fusion_airwires.py --source-archive … --candidate … --output …`.
- **A check that fails for an unrelated reason still means "not verified".** A validator pinned to a retired
  naming rejects every current set. That is a finding about the validator — and it is still not a pass.
- **Copy fidelity is not content validity.** A sha256 match proves the bytes travelled; it says nothing about
  whether the design is self-consistent.
- **Verify what the file actually is before choosing the check.** A Fusion-format `.fsch` begins `PK\x03\x04`
  (a ZIP), not EAGLE XML — an EAGLE-XML tool reading it fails on line 1, and the failure looks like a corrupt
  design rather than a wrong file type.
- **Withdraw anything that fails — from every place it was placed**, including the Desktop, so the next person
  cannot upload it by mistake.

## 2. Hand over the LATEST state, never a stale file

Handing over yesterday's file when tonight's exists is a defect the recipient cannot see. Before offering a
file:

- **Name which state it contains** — revision, commit, date — in the message, not only in the filename.
- **Say what is unverified about it**, explicitly, every time.
- **If the latest state cannot yet be packaged** — a gated publisher, an open DRC finding — say that, rather
  than substituting the previous artifact and calling it the latest.
- **If an older file is the only valid one, say so and say why the newest is not available yet.**

A file one revision behind is a wrong answer to "give me the latest", even when it is the only validated one.

## 3. Give the full path and the filename, every time

Every file you offer comes with its **absolute path and exact filename, in the message** — not a directory,
not a description, not "it's in the Fusion folder". Write paths so they can be pasted straight into a file
dialog, and where a name contains spaces, spell it out in full. Include the size, and a hash when the recipient
might want to confirm the copy. The recipient should never have to ask *where is it* — and when a file has been
withdrawn, say where it was removed from, so absence is never mistaken for a mistake.
