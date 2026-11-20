"""Write a standalone native library from the exact library embedded in the design.

LBR is Fusion's supported local electronics-library import format. No unrelated
FLBR metadata or cloud library identity is borrowed from a historical library.
"""
import copy
import xml.etree.ElementTree as ET
from ..roundtrip.policy import native_canonical


def build(schematic, board, output, library_name=None):
    libraries=schematic.findall('drawing/schematic/libraries/library')
    if library_name is not None:libraries=[lib for lib in libraries if lib.get('name')==library_name]
    if len(libraries)!=1:raise ValueError('Expected one generated shared library')
    selected=libraries[0];library=copy.deepcopy(selected);library.attrib.pop('name',None);library.attrib.pop('urn',None)
    packages={n.get('name'):n for n in library.findall('packages/package')}
    symbols={n.get('name'):n for n in library.findall('symbols/symbol')}
    devices={n.get('name'):n for n in library.findall('devicesets/deviceset')}
    board_libraries=[lib for lib in board.findall('drawing/board/libraries/library') if (lib.get('name'),lib.get('urn',''))==(selected.get('name'),selected.get('urn',''))]
    anonymous=board.findall('drawing/board/libraries/library')
    if not board_libraries and len(anonymous)==1 and not anonymous[0].get('name') and not anonymous[0].get('urn') and library_name is None:
        board_libraries=anonymous
    if len(board_libraries)!=1:raise ValueError('Selected schematic/board library identity differs')
    for native in board_libraries[0].findall('packages/package'):
        if native.get('name') not in packages or native_canonical(native)!=native_canonical(packages[native.get('name')]):
            raise ValueError('Board and schematic library footprints differ')
    for device in devices.values():
        gates={g.get('name'):g.get('symbol') for g in device.findall('gates/gate')}
        if any(s not in symbols for s in gates.values()):raise ValueError('Device references absent symbol')
        for variant in device.findall('devices/device'):
            package=variant.get('package')
            if package is None:continue
            if package not in packages:raise ValueError('Device references absent footprint')
            pads={p.get('name') for p in packages[package] if p.tag in ('pad','smd')}
            for connection in variant.findall('connects/connect'):
                symbol=symbols[gates[connection.get('gate')]]
                if connection.get('pin') not in {p.get('name') for p in symbol.findall('pin')}:
                    raise ValueError('Device connection references absent pin')
                if not set(connection.get('pad','').split())<=pads:raise ValueError('Device connection references absent pad')
    root=ET.Element('eagle',dict(schematic.attrib));drawing=ET.SubElement(root,'drawing')
    for tag in ('settings','grid','layers'):
        node=schematic.find('drawing/'+tag)
        if node is not None:drawing.append(copy.deepcopy(node))
    drawing.append(library)
    output.write_bytes(ET.tostring(root,encoding='utf-8',xml_declaration=True))
    if native_canonical(ET.parse(output).find('drawing/library'))!=native_canonical(library):
        raise ValueError('Standalone library readback differs')
    return dict(packages=len(packages),symbols=len(symbols),devices=len(devices),
                embedded_library_equal=True,format='EAGLE XML library; native Fusion import supported',
                native_library_open='not_verified')
