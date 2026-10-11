"""Supplement ERC with checks of the actual EAGLE/Fusion schematic drawing.

Pin lead crossings are ambiguous drawings even when the XML netlist is right.
Ordinary perpendicular wire crossings without junctions are allowed. This is
not a native ERC or a substitute for checking symbol electrical pin types.
"""
import collections
import math

TOL = 1e-5
LENGTHS = {'point': 0, 'short': 2.54, 'middle': 5.08, 'long': 7.62}


def on_segment(p, a, b):
    cross = (p[0]-a[0])*(b[1]-a[1]) - (p[1]-a[1])*(b[0]-a[0])
    return abs(cross) <= TOL*max(1, math.dist(a, b)) and all(
        min(a[i], b[i])-TOL <= p[i] <= max(a[i], b[i])+TOL for i in (0, 1))


def intersects(a, b, c, d):
    if any(on_segment(p, x, y) for p, x, y in ((a,c,d),(b,c,d),(c,a,b),(d,a,b))):
        return True
    def side(p, q, r):
        return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
    return side(a,b,c)*side(a,b,d) < 0 and side(c,d,a)*side(c,d,b) < 0


def pin_geometry(schematic, sheet):
    libraries = {(l.get('name'), l.get('urn','')):l for l in schematic.findall('libraries/library')}
    parts = {p.get('name'):p for p in schematic.findall('parts/part')}
    result = {}
    for inst in sheet.findall('instances/instance'):
        part = parts[inst.get('part')]
        lib = libraries[part.get('library'), part.get('library_urn','')]
        ds = lib.find(f"devicesets/deviceset[@name='{part.get('deviceset')}']")
        gate = ds.find(f"gates/gate[@name='{inst.get('gate')}']")
        symbol = lib.find(f"symbols/symbol[@name='{gate.get('symbol')}']")
        rot = inst.get('rot','R0')
        angle = math.radians(float(rot.split('R')[-1]))
        cosine, sine, mirror = math.cos(angle), math.sin(angle), -1 if 'M' in rot else 1
        def transform(x, y):
            return (round(float(inst.get('x'))+mirror*x*cosine-y*sine,6),
                    round(float(inst.get('y'))+mirror*x*sine+y*cosine,6))
        for pin in symbol.findall('pin'):
            x, y = float(pin.get('x')), float(pin.get('y'))
            angle = math.radians(float(pin.get('rot','R0').split('R')[-1]))
            length = LENGTHS[pin.get('length','middle')]
            key = part.get('name'), inst.get('gate'), pin.get('name')
            result[key] = (transform(x,y), transform(x+length*math.cos(angle),y+length*math.sin(angle)))
    return result


def audit(root):
    schematic = root.find('drawing/schematic')
    findings = []; pins_checked = 0; wires_checked = 0
    sheets = schematic.findall('sheets/sheet')
    for index, sheet in enumerate(sheets, 1):
        pins = pin_geometry(schematic, sheet); pins_checked += len(pins)
        owners = {(p.get('part'),p.get('gate'),p.get('pin')):n.get('name')
                  for n in sheet.findall('nets/net') for p in n.findall('segment/pinref')}
        wires = []
        for net in sheet.findall('nets/net'):
            name = net.get('name')
            for wire in net.findall('segment/wire'):
                a, b = [(float(wire.get('x'+i)),float(wire.get('y'+i))) for i in ('1','2')]
                wires_checked += 1
                if abs(float(wire.get('curve','0'))) > TOL:
                    findings.append({'sheet':index,'kind':'unsupported_curved_net_wire','net':name})
                    continue
                wires.append((name,a,b))
                for key, (terminal, end) in pins.items():
                    if owners.get(key) == name or not intersects(a,b,terminal,end):
                        continue
                    findings.append({'sheet':index, 'net':name, 'pin':'.'.join(key),
                        'pin_net':owners.get(key), 'wire':[a,b],
                        'kind':'foreign_pin_terminal' if on_segment(terminal,a,b) else 'foreign_pin_lead'})
        contacts = set()
        for j, (name,a,b) in enumerate(wires):
            for other,c,d in wires[j+1:]:
                if name == other:
                    continue
                # A T contact, coincident bend, or collinear overlap between
                # distinct named nets must never be treated as a plain crossing.
                for p,x,y in ((a,c,d),(b,c,d),(c,a,b),(d,a,b)):
                    if on_segment(p,x,y):contacts.add((tuple(sorted((name,other))),p))
        for net in sheet.findall('nets/net'):
            for junction in net.findall('segment/junction'):
                p = float(junction.get('x')),float(junction.get('y'))
                for other,a,b in wires:
                    if other != net.get('name') and on_segment(p,a,b):
                        contacts.add((tuple(sorted((net.get('name'),other))),p))
        findings.extend({'sheet':index,'kind':'foreign_net_contact','nets':names,'point':p}
                        for names,p in sorted(contacts))
    return {'sheet_count':len(sheets),'pins_checked':pins_checked,'wires_checked':wires_checked,
            'finding_counts':dict(collections.Counter(f['kind'] for f in findings)),
            'findings':findings,'native_erc_run':False}
