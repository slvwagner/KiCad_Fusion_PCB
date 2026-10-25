"""Review mechanics: a hash-bound review page plus a revision-bound task queue.

The review tool makes "the reviewer saw this exact evidence" enforceable.
``build.py`` turns a project-owned source contract into an immutable,
hash-pinned delivery and preparation; ``page.py`` assembles the review page;
``server.py`` serves the frozen page with hash-checked downloads and a task
API; ``tasks.py`` keeps reviewer assignments and ignores in SQLite under an
optimistic-revision contract; ``transfer.py`` carries those choices across a
successor publication.  Gates and check values are *policy data* owned by the
project's ``review-policy.json`` -- this package holds the mechanism, never a
project's values.  Adopted from the predecessor repository's review tooling;
see ``vendor/PROVENANCE.md`` for what was ported and what was not.
"""
