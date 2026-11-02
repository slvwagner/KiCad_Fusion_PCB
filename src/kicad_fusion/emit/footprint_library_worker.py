"""Create portable footprint templates through the pinned engine, without saving the board.

Normalization follows the predecessor's catalog procedure; see provenance.
One template per reference avoids merging distinct local footprint overrides.
Invoked only by the repository's linked-import builder under KiCad Python.
"""
import hashlib
import json
from pathlib import Path
import sys


def run(board_path, output, library, expected_version):
    import pcbnew as pcb
    if pcb.Version() != expected_version: raise ValueError('Unexpected footprint writer engine')
    board=pcb.LoadBoard(str(board_path)); pretty=Path(output)/(library+'.pretty');pretty.mkdir()
    finder=getattr(pcb.PCB_IO_MGR,'FindPlugin',None) or getattr(pcb.PCB_IO_MGR,'PluginFind')
    plugin=finder(pcb.PCB_IO_MGR.KICAD_SEXP); result={}
    for original in board.GetFootprints():
        ref=original.GetReference()
        if ref in result: raise ValueError('Duplicate footprint reference')
        key='FP_'+hashlib.sha256(ref.encode()).hexdigest()[:16]
        copied=pcb.FOOTPRINT(original)
        if copied.IsFlipped():copied.Flip(copied.GetPosition(),False)
        copied.SetOrientationDegrees(0);copied.SetPosition(pcb.VECTOR2I(0,0))
        copied.SetReference('REF**');copied.SetPath(pcb.KIID_PATH())
        copied.SetSheetname('');copied.SetSheetfile('')
        copied.SetFPID(pcb.LIB_ID(library,key))
        for pad in copied.Pads():pad.SetNetCode(0)
        plugin.FootprintSave(str(pretty.resolve()),copied)
        if not (pretty/(key+'.kicad_mod')).is_file():raise ValueError('Footprint writer produced no template')
        result[ref]=dict(footprint=library+':'+key, value=original.GetValue())
    return result


if __name__=='__main__':
    board,output,library,version,result=sys.argv[1:]
    Path(result).write_text(json.dumps(run(board,output,library,version),indent=2),encoding='utf-8')
