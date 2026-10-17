# Release failure modes

Ways a release looks finished while its bytes are wrong. Each of these was reached by measurement
or by a mistake, not by inspection; they are grouped by how they deceive. Board-independent.

## A. Success that is not progress

- **A tool exiting zero is not a gate passing.** Import success, page generation, a green
  checklist, a successful archive build — each is evidence of itself and of nothing else.
- **A successful import is not a clean rules run.** The file opened; the design was not checked.
- **A completed review checklist is evidence that a review happened.** It is not a waiver of
  findings that appear afterwards, and it does not transfer to bytes that changed since.
- **A ledger validates records; it does not run tools and does not authenticate a signature.** An
  entry saying a check passed is a person's assertion. Attribute it to that person, or say it is
  unattributed.
- **A supplementary upload package does not issue a manufacturing release.** Sending files is not
  releasing them.

## B. Checks that can pass while the thing is wrong

- **A saved checkbox is a progress note, never an approval.** Completeness must distinguish a
  *placement* review from a *final export* review — the same form, filled twice, at two different
  points, is two different pieces of evidence.
- **A report that stops at its limit is not a count.** Findings are commonly reported in capped
  categories. Until the reporting limits have been demonstrated, absence of a finding is not
  evidence of absence — and a clean summary over a truncated report is the most confident-looking
  wrong answer in this whole area.
- **A restriction is not an enforcement.** A keep-out outline, or an attribute in the source, does
  not prove the region is protected, and it does not prove that a manual routing mode will refuse
  a placement inside it. Check the *result* and the *mode* separately, because a warning reported
  afterwards and a tool refusing the action are different guarantees. Enable the rule as a *live*
  rule; drawing the outline does not enable anything.
- **Test a detector with a negative control.** Deliberately place a track, pad or via inside the
  protected region, and require each injected object to be named in a real finding. A detector that
  has never been shown to fire is an assertion — and do this **on an isolated copy**, never on the
  working design. Then count coverage **stratified by object type and by layer**, not as one total:
  a total that matches while a whole layer was never inspected is the same silence as no check at
  all.
- **Agreement is not equivalence.** Matching placements and a matching part list do not establish
  that the copper in two output sets is the same; a part list and a placement list that agree with
  each other establish nothing about the artwork. Do not reuse a historical output set because
  positions happen to match — prove the equivalence or re-derive it.
- **Two marks, two checks.** The printed mark on the board is verified from the native design; the
  mark in the supplied artwork legend is a separate, mandatory check of the actual output. Neither
  substitutes for the other, because they are produced by different tools at different times.
- **A mark that decodes is not a mark that scans.** Software decoding of a generated mark proves
  the encoding, not the print: module size, quiet zone and the physical scanner still have to be
  validated on the real board.
- **A hash in an index is not a file in the package.** Inspect the final member list. A recorded
  source path and hash says what you *intended* to include.
- **A source-index digest is not a build digest**, and the one must not be offered as the other.
- **No observation of stock reserves anything.** Availability noted in a review is a fact about a
  moment; it is not an allocation, and it does not survive the interval before ordering.
- **Fixed-width exports split fields.** A column-formatted part list can break a value containing
  a comma into extra cells while the identity fields survive intact. Recovery of a part number
  from that raw parse is permitted **only** after all of: exact reference, value and package
  matching; exact placement matching; agreement between the schematic and board procurement data;
  and reproduction of every exported attribute cell from the matching CAD. Anything less, and an
  unexplained discrepancy fails rather than being smoothed over — and the original output and the
  raw parsed rows are left untouched throughout.
- **A filename suffix can be ambiguous.** Recover the board side *after* every reference, value,
  position and angle matches — never from the suffix.
- **A conversion cannot be more precise than its input.** Where coordinates have been converted
  between unit systems, the rounding of the export is a floor on the precision, and that limit
  stays explicit rather than being rounded away. A converter also does not invent the supplier's
  own footprint-zero or rotation corrections: that adjustment belongs in the fabricator's preview,
  not silently in the file.
- **Three different things are called "a model":** a link to one, a downloaded file, and a
  refreshed, aligned body in the design. Name which one you have, and name the ones that are
  missing or mismatched.
- **A rating, a requirement and a qualification are three fields.** What a part is rated for, what
  the circuit requires of it, and what has been measured are separate claims. A stale note cannot
  establish a new part's dissipation, and an unknown field stays unknown — do not invent a
  tolerance to fill a column.
- **A distributor code is not a part number.** Keep a fabricator's catalogue column blank unless
  that code was explicitly supplied for that fabricator. Validating the format of a code does not
  select a part.
- **Case-insensitive references collide.** Two designators differing only in letter case are the
  same reference to a fabricator, so they are a defect.

## C. Stale, reused or rewritten state

- **A generic "latest" filename is not an identity.** It is a pointer that has already moved.
- **Never choose by newest timestamp alone.** An intake folder can hold an earlier upload beside
  a newer return, and a stale selection must never be read as an instruction to import newer bytes.
- **A previous production archive does not replace this revision's inputs**, and an output set
  built for other footprints must not be shipped as this one's production data.
- **Do not run an old configuration and report it as the active release.**
- **A changed part list alone is not an implemented CAD change.**
- **A derived file never replaces its original.** Where a filtered, repaired or otherwise
  convenient copy is produced — of a placement export, a part list, a parsed table — the raw
  original is retained beside it. The derived copy does not overwrite, and the original's CAM and
  raw rows stay untouched.
- **A route is not finished by touching a pad edge.** It terminates at a pad or via centre, or at
  an exact track junction. Pad-edge contact is the classic "looks terminated" defect, which is why
  it is checked separately from the electrical rules.
- **A return built on an older revision must be merged** before it is reviewed; the merge is what
  produces the next candidate.

## D. Build and regeneration hygiene

- **A builder refuses an output directory that already exists.** Writing into a populated
  directory is how a fresh build silently becomes an edit of an old one.
- **The build takes an explicit configuration and a fresh output.** No silently defaulted
  historical release, and no fixed output path.
- **Updating a hash does not bypass anything.** A changed hash is not a reason to skip the
  identity, position, rotation, side or population checks; it is a reason to run them.
- **No force switch may silently discard someone's edits.** A refresh accepts unchanged pinned
  templates, byte-identical already-generated copies, or an explicitly pinned previous generated
  workbook — and refuses the rest rather than overwriting.
- **Reject formulas where saved values are required.** Cached formula results can be stale, so
  generated purchasing data carries explicit values.
- **Record spares and pack multiples explicitly**, and retain complete part-number suffixes rather
  than truncating to a family.

## E. Delivery and packaging mechanics

- **A file existing on disk is not verification.** Verify by using the thing the way the recipient
  will: open the archive, open the project inside it, follow the link, hash the file that actually
  arrived.
- **A link can open text instead of saving a file**, and an in-browser export succeeding does not
  prove the download works. Click each control and hash what was saved — in a private profile,
  at human pace, because rapid downloads get throttled and a throttled download looks like a
  broken one.
- **Packaged links must survive moving the release.** A relative link that worked in place and
  breaks once the release is extracted elsewhere has not been verified.
- **A missing preview is stated as missing.** Do not generate a drawing to fill the gap.
- **Do not leave the main review pointing at a page that omits uploads that are available.** The
  pointer is part of the deliverable.
- **An intentionally unfinished handoff is allowed when it is asked for** — a placement-only
  review, for instance. It takes a new identity and states its limitations in terms of what was
  and was not checked, so that it cannot later be mistaken for a final export review.
- **Staging through a language-runtime temporary directory can produce owner-only permissions**
  that follow the files when they are moved, so the recipient cannot read them. Stage beside the
  destination so the destination's permissions are inherited, and never copy intake material into
  a runtime temp directory.
- **Never extract an archive by a path it controls.** A member name is attacker-chosen input.
- **Reuse a cached check only for unchanged, hash-matched artifacts.** Navigation and download
  transport have to be re-checked when anything about them changed.
- **Do not put the acceptance record inside the frozen package.** Its purpose is to be outside; put
  it in and you create a checksum cycle where the package's hash depends on a record about the
  package.
- **A package of indexes is not a package.** Pin and include the actual files — library, native
  sources, portable project, PDF, notes, originals, evidence, software — rather than a list of
  where they were.

## F. The provenance of what comes back

- **Never edit a returned protocol** to add a purpose, and never carry its approval over data that
  changed afterwards.
- **A download folder is intake, not storage.** Release pages, validation and builds read
  repository copies.
- **Importing is not identifying.** Two differently named files — a source and a manufacturing
  export — are not the same design merely because both were imported; that is what the equivalence
  check is for.
- **Record what is missing, not just what was checked.** A receipt that notes the absence of a
  separate detailed part list stays honest about a checklist that was nevertheless completed. The
  absence is the finding.
