# Read-only inspection commands

Questions that used to be answered by code typed into a command line and thrown
away. Each of these is a saved command with tests; none writes its input, each
prints JSON bound to the sha256 of what it read, and each takes `--out` (or an
explicit output argument) when the report should go to a file. Exit codes are the
working agreement's: `0` clean, `5` findings, `6` something could not be
verified, `2` bad input.

All examples assume `PYTHONPATH=src` and are run from the checkout.

## What is in a Fusion / EAGLE design file

```bash
python -m kicad_fusion.ir.inspect_design <design.f3z>                    # summary
python -m kicad_fusion.ir.inspect_design <schematic.fsch> --parts --nets --text --sheets
python -m kicad_fusion.ir.inspect_design <board.fbrd> --elements --pads J1 J2 \
    --outline --stack --rules --restricts
python -m kicad_fusion.ir.inspect_design <board.brd> --all --out <report.json>
```

Reads a `.f3z` archive (zip in zip), a `.fsch` / `.fbrd` container saved on its
own, or bare `.sch` / `.brd` XML, in memory; the shape is decided by content, not
by suffix. Exit `0` or `2`: a listing judges nothing. The loader is
`kicad_fusion.ir.fusion.read_documents`. Tests: `tests/test_inspect_design.py`.

## Do two connectors agree pin by pin

```bash
python -m kicad_fusion.verify.interface_pins <boardA.fbrd> J1 <boardB.brd> J2 \
    --rule both --strip-prefix-a CH1_ --strip-prefix-b CH_
```

Scores the straight (n to n) and the reversed (n to N+1-n) mapping, prints both
raw net names and the normalised ones per pin, and names the rule with the most
agreements. The prefix is the caller's statement and is never fitted. A design
may be a native archive, container or XML, or a `.kicad_pcb`. Exit `0` when a
requested rule agrees on every pin, `5` when none does, `2` for unequal pin
counts or pads that are not numbered 1..N. Tests: `tests/test_interface_pins.py`.

## Keepout census of one board, and where it changed in a project

```bash
python -m kicad_fusion.verify.keepouts <board.brd>           # native boards too
python -m kicad_fusion.verify.keepout_history <project-root> --archives --changes-only
```

`keepouts` now reads a native board's restricts into the vocabulary it uses for a
KiCad board (`copper B.Cu+F.Cu`, `via ...`), with the drawn `forms`.
`keepout_history` reads every `.kicad_pcb`, `.brd`, `.fbrd` and `.f3z` under a
root (with `--archives` also board members of `.zip` files, in memory), orders
them by modification time and lists only the files where the census changes.
Modification time orders the list and is not evidence; every row carries a
sha256 and identical bytes are one row. Exit `0` no change, `5` changes, `6` a
board could not be read (listed under `not_verified`), `2` bad root.
Tests: `tests/test_keepout_history.py`.

## A Markdown draft as a page

```bash
python -m kicad_fusion.document_page <draft.md> <draft.html>
```

One self-contained dark page (no external asset) in the review skin's colours,
with a footer naming the source file's sha256. Standard library only; the subset
is headings, paragraphs, bold, italic, inline code, links, lists, pipe tables,
fenced code, quotes and rules. Everything else is shown as written. Exit `0` or
`2`. Tests: `tests/test_document_page.py`.

## Screenshots at given sizes, and the screen itself

```bash
node tests/browser/shot_page.mjs <page.html-or-url> <out-dir> 1920x1080 1280x800@2 \
    --wait-selector "#ready"
node tests/browser/screen_geometry.mjs
```

`shot_page` writes one PNG per size into an existing directory and reports
`innerWidth` / `scrollWidth` per size; exit `5` when a size overflows sideways,
`2` when the page did not become ready or Chrome did not start (`CHROME_PATH`
overrides the default). The sizes are emulated viewports. `screen_geometry`
reads the monitor from the operating system and prints headless Chrome's own
window beside it, marked as not the monitor; what no instrument measured is
`not_verified`, and the exit is `6` when the OS reading could not be made.
Both share `tests/browser/cdp.mjs`. Tests: `tests/test_page_tools.py` (the
browser tier needs `KFR_BROWSER_TESTS`).
