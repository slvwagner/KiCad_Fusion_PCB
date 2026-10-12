# Read the artifact with its own reader

A container that looks opaque almost always has a reader in the repo that produced it.

## The case

A Fusion `.f3z` was declared unreadable — *"binary blobs, the placement cannot be read"* — and uploads were rejected
on that basis, twice. The repo's own `fusion_native_io.read_archive(path)` parses it to
`{"sch": Element, "brd": Element}`. Reading the board showed the agreed placement **had been inside the file all
along**: 48 of 48 roles at the agreed positions, U84 at 24.2100000 / 7.8400000.

So the file was never the problem. The assertion about it was.

## The rule

**Before concluding a file cannot be read, grep the repo for a reader.** Formats that look like blobs — nested
ZIPs, protobuf-ish asset folders, proprietary archives — are usually handled by the very tool that wrote them, and
that tool is already in the repository.

## Why it matters in review

A reviewer's complaint — *"your file is stale"*, *"the placement is missing"*, *"this is old data"* — is a claim
about an artifact. Settle it by reading the artifact, in the artifact's own terms, and reporting what you read:

- the field in question, **before and after**;
- the file's hash, and how it differs from every previous one;
- what the reader could **not** tell you.

An assertion about a file you have not opened is not a verification. It is the same class of claim the reviewer is
making, and it escalates the disagreement instead of settling it.

## Corollary

When the reviewer's claim turns out to match what you read, say so plainly — the file is wrong. When it does not,
say that too, and name the test that would decide it (a fresh import into an empty document, a re-read with the
repository's tool), rather than defending your earlier reading.
