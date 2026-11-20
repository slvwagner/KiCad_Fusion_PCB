"""Read returned library containers and make explicit native-to-EAGLE projections.

Native archives remain authoritative and untouched. This projection converts
native library attribute tables and filled polygon boundaries for existing
KiCad importers; unsupported polygon holes refuse conversion.

A copper restrict keeps its ``restrictlayers`` attribute through the projection.
The attribute is the only place a native restrict says which copper layers it
binds (``ir/eagle_compat.py`` resolves it); a projection that rebuilt the polygon
from its layer number alone turned every bottom restrict into a top one.
"""
import copy
import zipfile
import xml.etree.ElementTree as ET


def read_library(path):
    if not zipfile.is_zipfile(path):return ET.parse(path).getroot()
    with zipfile.ZipFile(path) as archive:
        entries=[n for n in archive.namelist() if n.endswith('.lbr') and 'BlobParts' in n]
        if len(entries)!=1:raise ValueError('Expected one native library XML document')
        return ET.fromstring(archive.read(entries[0]))


def projection(document):
    result=copy.deepcopy(document);changes=[]
    for parent in result.iter():
        for shape in list(parent):
            if shape.tag!='polygonshape':continue
            if shape.findall('polygonholelist/*'):raise ValueError('Native filled polygon with holes needs explicit mapping')
            points=shape.findall('polygonoutlineobjects/vertex')
            if len(points)<3:raise ValueError('Native filled polygon lacks a closed boundary')
            polygon=ET.Element('polygon',{'width':'0','layer':shape.get('layer')})
            if shape.get('restrictlayers') is not None:polygon.set('restrictlayers',shape.get('restrictlayers'))
            polygon.extend(copy.deepcopy(points));parent.insert(list(parent).index(shape),polygon);parent.remove(shape)
            changes.append('polygonshape boundary -> zero-stroke filled polygon')
    for node in result.iter():
        if node.tag in ('pad','smd','via'):
            for source,target in [('solderMask','stop'),('solderPaste','cream')]:
                if source in node.attrib:
                    val=node.attrib.pop(source)
                    if val not in ('off','on','auto'):raise ValueError('Unknown native aperture setting')
                    node.set(target,'no' if val=='off' else 'yes')
    libraries=result.findall('.//libraries/library')+result.findall('drawing/library')
    for lib in libraries:
        for ds in lib.findall('devicesets/deviceset'):
            for dev in ds.findall('devices/device'):
                sets=dev.find('att_sets')
                if sets is None:continue
                if dev.find('technologies') is not None:raise ValueError('Both native and legacy technology tables')
                defaults={a.get('name'):a.get('value','') for n in (ds,dev) for a in n.findall('att_values/att_value')}
                technologies=ET.SubElement(dev,'technologies')
                for native in sets.findall('att_set'):
                    technology=ET.SubElement(technologies,'technology',name=native.get('name',''))
                    attrs=defaults|{a.get('name'):a.get('value','') for a in native.findall('att_value')}
                    for name,val in attrs.items():ET.SubElement(technology,'attribute',name=name,value=val,constant='no')
                dev.remove(sets)
                changes.append('native technology selection -> explicit legacy technology')
    return result,changes
