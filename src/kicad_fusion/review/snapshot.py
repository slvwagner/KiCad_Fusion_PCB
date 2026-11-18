"""See a board: KiCad's own plot of copper and outline, for visual review of candidates.

Numbers say whether a route passed; a picture says whether it is a route a
designer would keep.  ``copper_svg`` asks ``kicad-cli pcb export svg`` for
the board area only (no drawing sheet), one layer or several, so candidates
from different tools can be looked at side by side without publishing a
review.  Rasterising for an image viewer is ``tests/browser/svg_to_png.mjs``.

    python -m kicad_fusion.review.snapshot <board.kicad_pcb> <out.svg> [top|bottom|both|all|In1.Cu,...]
"""

import sys
from pathlib import Path

from .. import env

LAYERS = {'top': ('F.Cu', 'Edge.Cuts'), 'bottom': ('B.Cu', 'Edge.Cuts'),
          'both': ('B.Cu', 'F.Cu', 'Edge.Cuts')}


def _layer_list(board, which):
    """top / bottom / both, ``all`` (the board's own stack), or KiCad layer names."""
    if which in LAYERS:
        return LAYERS[which]
    if which == 'all':
        from ..autoroute.stack import copper_layers
        return tuple(copper_layers(board)) + ('Edge.Cuts',)
    names = tuple(n.strip() for n in str(which).split(',') if n.strip())
    return names + ('Edge.Cuts',) if 'Edge.Cuts' not in names else names


def _without_fills(text):
    """Board text with every ``(filled_polygon ...)`` removed (outlines kept).

    Pour fills plotted over the tracks hide them: top tracks vanish into a top
    pour of the same colour and bottom pads disappear under it (measured on the
    first renders).  Routes are judged on their tracks, so the view copy drops
    the fills; the board file is never modified.
    """
    from ..autoroute.text import matching_paren
    out, at = [], 0
    while True:
        start = text.find('(filled_polygon', at)
        if start < 0:
            out.append(text[at:])
            return ''.join(out)
        out.append(text[at:start])
        at = matching_paren(text, start)


def copper_svg(board, out_svg, which='both', fills=False):
    """Plot ``which`` copper (top / bottom / both) plus the outline to ``out_svg``."""
    import tempfile
    out_svg = Path(out_svg)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(board)
        if not fills:
            view = Path(tmp) / Path(board).name
            view.write_text(_without_fills(source.read_text(encoding='utf-8')), encoding='utf-8')
            source = view
        command = [str(env.kicad_cli()), 'pcb', 'export', 'svg', '--mode-single',
                   '--page-size-mode', '2', '--exclude-drawing-sheet', '--drill-shape-opt', '2',
                   '-l', ','.join(_layer_list(board, which)), '-o', str(out_svg), str(source)]
        run = env.run_hidden(command, timeout=300)
    if run.returncode != 0 or not out_svg.is_file():
        raise RuntimeError('board plot failed: ' + (run.stderr or run.stdout)[-400:])
    return out_svg


if __name__ == '__main__':
    args = sys.argv[1:]
    if len(args) < 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        raise SystemExit(2)
    print(copper_svg(args[0], args[1], args[2] if len(args) > 2 else 'both'))
