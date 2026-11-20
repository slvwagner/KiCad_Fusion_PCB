"""Invented native designs for the read-only command tests: XML and the three containers.

Not a test module (the name does not start with ``test_``); the tests load it by
file location, the way ``test_tools_index.py`` loads the inventory tool, so it is
found under ``unittest discover -s tests`` and under ``python -m unittest
tests.<name>`` alike.

Everything here is made up: a four-layer board in the native spelling, where the
layer *table* calls the bottom copper layer 304 while ``layerSetup`` and
``restrictlayers`` call it 64; a four-way connector package with one mounting
pad; a hole package that carries its own restricts.  The containers are built in
memory exactly as deep as the real ones nest: bare XML, one document container,
and the archive whose members are document containers.
"""
import io
import zipfile

HEAD = '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE eagle SYSTEM "eagle.dtd">\n'

LAYERS = '''<layers>
<layer number="1" name="Top" color="4" fill="1" visible="yes" active="yes"/>
<layer number="2" name="Inner1" color="4" fill="1" visible="yes" active="yes"/>
<layer number="16" name="Unused" color="1" fill="1" visible="no" active="no"/>
<layer number="303" name="Inner2" color="4" fill="1" visible="yes" active="yes"/>
<layer number="304" name="Bottom" color="1" fill="1" visible="yes" active="yes"/>
<layer number="20" name="BoardOutline" color="24" fill="1" visible="yes" active="yes"/>
<layer number="41" name="RestrictCopper" color="4" fill="10" visible="yes" active="yes"/>
<layer number="42" name="RestrictBottom" color="1" fill="11" visible="yes" active="yes"/>
<layer number="43" name="RestrictVias" color="2" fill="9" visible="yes" active="yes"/>
</layers>'''

CONNECTOR = '''<package name="CONN4">
<smd name="1" x="-1.5" y="2" dx="0.6" dy="1.2" layer="1"/>
<smd name="2" x="-0.5" y="2" dx="0.6" dy="1.2" layer="1"/>
<smd name="3" x="0.5" y="2" dx="0.6" dy="1.2" layer="1"/>
<smd name="4" x="1.5" y="2" dx="0.6" dy="1.2" layer="1"/>
{extra}</package>'''

HOLE = '''<package name="HOLE">
<circle x="0" y="0" radius="3" width="0" layer="41" restrictlayers="1,64"/>
<circle x="0" y="0" radius="3" width="0" layer="43"/>
<circle x="0" y="0" radius="2" width="0" layer="41" restrictlayers="1"/>
<pad name="P" x="0" y="0" drill="3.3" diameter="3.3"/>
</package>'''

OUTLINE = '''<wire x1="0" y1="0" x2="40" y2="0" width="0" layer="20"/>
<wire x1="40" y1="0" x2="40" y2="18" width="0" layer="20"/>
<wire x1="40" y1="18" x2="38" y2="20" width="0" layer="20" curve="90"/>
<wire x1="38" y1="20" x2="0" y2="20" width="0" layer="20"/>
<wire x1="0" y1="20" x2="0" y2="0" width="0" layer="20"/>'''


def connector(mounting_pad=True):
    extra = '<smd name="MP1" x="-3" y="0" dx="1" dy="2" layer="1"/>\n' if mounting_pad else ''
    return CONNECTOR.format(extra=extra)


def board(elements=None, signals=None, plain=OUTLINE, packages=None,
          setup='(1+2*63+64)', extra_rules=''):
    """Board XML.  ``elements``: ``[(name, package, x, y, rot)]``;
    ``signals``: ``{net: [(element, pad), ...]}`` -- each also gets one wire, on
    the top layer, between two given points when the value is a dict with
    ``contacts`` and ``wires``."""
    if elements is None:
        elements = [('J1', 'CONN4', 10, 5, 'R0'), ('J2', 'CONN4', 30, 5, 'MR90'),
                    ('H1', 'HOLE', 5, 15, 'R0'), ('H2', 'HOLE', 35, 15, 'MR180')]
    if packages is None:
        packages = connector() + '\n' + HOLE
    if signals is None:
        signals = {'N1': [('J1', '1'), ('J2', '4')], 'N2': [('J1', '2'), ('J2', '3')],
                   'N3': [('J1', '3'), ('J2', '2')], 'N4': [('J1', '4'), ('J2', '1')]}
    placed = '\n'.join(
        '<element name="%s" library="lib" package="%s" value="%s" x="%s" y="%s" rot="%s">'
        '<attribute name="MPN" value=""/><attribute name="NOTE" value="keep"/></element>'
        % (name, package, package, x, y, rot) for name, package, x, y, rot in elements)
    nets = []
    for name, value in signals.items():
        contacts = value['contacts'] if isinstance(value, dict) else value
        wires = value.get('wires', []) if isinstance(value, dict) else []
        body = ''.join('<contactref element="%s" pad="%s"/>' % pair for pair in contacts)
        body += ''.join('<wire x1="%s" y1="%s" x2="%s" y2="%s" width="0.2" layer="1"/>' % wire
                        for wire in wires)
        nets.append('<signal name="%s">%s</signal>' % (name, body))
    rules = ('<param name="layerSetup" value="%s"/>' % setup) if setup else ''
    return (HEAD + '<eagle version="9.7.0"><drawing>\n' + LAYERS + '\n<board>\n<plain>\n'
            + plain + '\n</plain>\n<libraries><library name="lib"><packages>\n' + packages
            + '\n</packages></library></libraries>\n'
            '<designrules name="made up rules">' + rules
            + '<param name="mtCopper" value="0.035mm 0.035mm"/>'
              '<param name="mdWireWire" value="6mil"/>' + extra_rules + '</designrules>\n'
            '<elements>\n' + placed + '\n</elements>\n<signals>\n' + '\n'.join(nets)
            + '\n</signals>\n</board></drawing></eagle>').encode('utf-8')


def schematic(parts=None, nets=None, notes=('first note', 'second note')):
    """Schematic XML.  ``parts``: ``[(name, value)]`` of one resistor device;
    ``nets``: ``{net: [(part, pin), ...]}``."""
    if parts is None:
        parts = [('R1', '1k'), ('R2', '1k'), ('R3', '1k')]
    if nets is None:
        nets = {'A': [('R1', '1'), ('R2', '1')], 'B': [('R1', '2'), ('R3', '1')],
                'C': [('R2', '2'), ('R3', '2')]}
    listed = '\n'.join(
        '<part name="%s" library="res" deviceset="R" device="SMALL" technology="_" '
        'value="%s"/>' % part for part in parts)
    wired = '\n'.join(
        '<net name="%s" class="0"><segment>%s</segment></net>'
        % (name, ''.join('<pinref part="%s" gate="G$1" pin="%s"/>' % pin for pin in pins))
        for name, pins in nets.items())
    text = '\n'.join('<text x="%d" y="5" size="1.778" layer="97">%s</text>' % (index, note)
                     for index, note in enumerate(notes))
    placed = '\n'.join('<instance part="%s" gate="G$1" x="0" y="0"/>' % part[0]
                       for part in parts)
    return (HEAD + '''<eagle version="9.7.0"><drawing>
<schematic>
<libraries><library name="res">
<packages><package name="CHIP"><smd name="1" x="-0.5" y="0" dx="0.5" dy="0.6" layer="1"/>
<smd name="2" x="0.5" y="0" dx="0.5" dy="0.6" layer="1"/></package></packages>
<devicesets><deviceset name="R" prefix="R">
<gates><gate name="G$1" symbol="R" x="0" y="0"/></gates>
<att_values><att_value name="CATEGORY" value="Resistors"/>
<att_value name="DATASHEET" value=""/></att_values>
<devices><device name="SMALL" package="CHIP">
<connects><connect gate="G$1" pin="1" pad="1"/><connect gate="G$1" pin="2" pad="2"/></connects>
<att_values><att_value name="SIZE" value="0402"/></att_values>
<att_sets><att_set name="_"><att_value name="CATEGORY" value="Thin film"/></att_set>
<att_set name="other"><att_value name="CATEGORY" value="wrong set"/></att_set></att_sets>
</device></devices>
</deviceset></devicesets>
</library></libraries>
<parts>
''' + listed + '''
</parts>
<sheets><sheet>
<plain>
''' + text + '''
</plain>
<instances>
''' + placed + '''
</instances>
<nets>
''' + wired + '''
</nets>
</sheet></sheets>
</schematic></drawing></eagle>''').encode('utf-8')


def _zip(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members:
            archive.writestr(name, payload)
    return buffer.getvalue()


def container(kind, xml, extra=()):
    """One document container: the XML under ``... Asset[Active]/electron.BlobParts/``."""
    folder, suffix = {'schematic': ('Schematic Document Asset[Active]', '.sch'),
                      'board': ('PCB Document Asset[Active]', '.brd')}[kind]
    return _zip([('Manifest.dat', b'manifest'),
                 (folder + '/electron.BlobParts/ExtFile.0000' + suffix, xml),
                 (folder + '/Previews/small.png', b'not a picture'), *extra])


def archive(schematic_xml=None, board_xml=None, extra=()):
    """The archive: document containers as members of an outer zip."""
    members = [('aaaa.f3d', b'model'), ('bbbb.fprj', b'project'),
               ('Manifest.json', b'{"root":"bbbb.fprj"}')]
    if schematic_xml is not None:
        members.append(('cccc.fsch', container('schematic', schematic_xml)))
    if board_xml is not None:
        members.append(('dddd.fbrd', container('board', board_xml)))
    return _zip(members + list(extra))


def plain_zip(members):
    return _zip(members)
