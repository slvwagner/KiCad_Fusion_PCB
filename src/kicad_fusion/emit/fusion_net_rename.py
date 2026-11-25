"""Rename a net in a Fusion electronics document (.fsch / .fbrd) and write a corrected copy.

A Fusion schematic or board download is a zip with one EAGLE-format document inside. This
renames ``<net name="OLD">`` (schematic) or ``<signal name="OLD">`` (board) to NEW in that
document and writes a new file; every other archive member is copied byte for byte. It
refuses when OLD is absent, when NEW already names a net (that would merge two nets), or
when the output exists. Labels in EAGLE show the net name, so they follow automatically.
Whether Fusion reopens the copy cleanly is not verified here.

    python -m kicad_fusion.emit.fusion_net_rename IN.fsch OUT.fsch --rename "S2+_=S2+"

Exit codes: 0 written, 2 bad input.
"""
import argparse
import json
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


def rename(source, output, renames):
    source, output = Path(source), Path(output)
    if output.exists():
        raise ValueError('output exists')
    with zipfile.ZipFile(source) as z:
        members = z.infolist()
        docs = [m for m in members if m.filename.lower().endswith(('.sch', '.brd'))]
        if len(docs) != 1:
            raise ValueError(f'expected one electronics document, found {len(docs)}')
        doc = docs[0]
        raw = z.read(doc.filename)
        root = ET.fromstring(raw)
        nets = root.findall('.//nets/net') + root.findall('.//signals/signal')
        names = {n.get('name') for n in nets}
        done = []
        for old, new in renames.items():
            if old not in names:
                raise ValueError(f'net {old!r} not in the document')
            if new in names:
                raise ValueError(f'net {new!r} already exists; renaming would merge two nets')
            for n in nets:
                if n.get('name') == old:
                    n.set('name', new)
            names = (names - {old}) | {new}
            done.append(dict(old=old, new=new))
        text = ET.tostring(root, encoding='utf-8', xml_declaration=True)
        with zipfile.ZipFile(output, 'w') as out:
            for m in members:
                data = text if m.filename == doc.filename else z.read(m.filename)
                out.writestr(m, data)
    return dict(document=doc.filename, renamed=done)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('input'); p.add_argument('output')
    p.add_argument('--rename', action='append', required=True, help='OLD=NEW')
    a = p.parse_args(argv)
    try:
        pairs = dict(r.split('=', 1) for r in a.rename)
        print(json.dumps(rename(a.input, a.output, pairs)))
        return 0
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        print(json.dumps({'error': str(error)}))
        return 2


if __name__ == '__main__':
    sys.exit(main())
