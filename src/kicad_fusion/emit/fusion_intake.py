"""Prepare hash-bound native design returns without publishing an unchecked review.

Keep native model caches and all sheets in the accepted archive. Explicit managed
passive selections are the only source edits; legacy projections are disposable
import inputs, never replacements for the native source of truth.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from ..evidence import digest
from ..roundtrip.workflow import documents
from ..roundtrip.policy import native_canonical
from ..ir.fusion_native import projection, read_library
from .fusion_managed import substitute, library, device
from .fusion import repack


def cache_definitions(section):
    """Compare unordered definitions, excluding only cache revision stamps."""
    section=copy.deepcopy(section)
    if section is None:return Counter()
    for node in section.iter():node.attrib.pop('library_version',None)
    return Counter(json.dumps(native_canonical(node),sort_keys=True) for node in section)


def terminals(docs):
    """Resolve physical schematic terminals independently from board contactrefs."""
    sch=docs['sch'].find('drawing/schematic')
    parts={p.get('name'):p for p in sch.findall('parts/part')}
    result=Counter()
    for sheet in sch.findall('sheets/sheet'):
        for net in sheet.findall('nets/net'):
            for link in net.findall('segment/pinref'):
                part=parts[link.get('part')];lib=library(sch,part);_,dev=device(lib,part)
                if not dev.get('package'):continue
                connections=[c for c in dev.findall('connects/connect') if
                             (c.get('gate'),c.get('pin'))==(link.get('gate'),link.get('pin'))]
                if len(connections)!=1:raise ValueError('Ambiguous source terminal')
                for pad in connections[0].get('pad','').split():
                    result[(net.get('name'),part.get('name'),pad)]+=1
    return result


def prepare(root,plan_path,output):
    root=Path(root).resolve();plan_path=Path(plan_path).resolve();output=Path(output).resolve()
    if output.exists():raise ValueError('Intake output must be new')
    plan=json.loads(plan_path.read_bytes());inputs={str(plan_path):digest(plan_path)}
    def require(record):
        path=(root/record['path']).resolve();path.relative_to(root)
        if digest(path)!=record['sha256']:raise ValueError('Intake input hash changed: '+str(path))
        inputs[str(path)]=record['sha256'];return path
    archive=require(plan['archive']);native=documents(archive)
    supplied=read_library(require(plan['library']))
    supplied=supplied if supplied.tag=='library' else supplied.find('drawing/library')
    if supplied is None:raise ValueError('Returned library document absent')
    # A returned library may carry newer definitions than the project. Refuse a
    # silent merge: those differences need an explicit source decision.
    caches=native['sch'].findall('drawing/schematic/libraries/library')
    candidates=[c for c in caches if c.get('name')==supplied.get('name') or
                supplied.get('urn') and c.get('urn')==supplied.get('urn')]
    if not supplied.get('name') and not supplied.get('urn'):
        candidates=[c for c in caches if all(cache_definitions(c.find(tag))==cache_definitions(supplied.find(tag))
                    for tag in ('packages','packages3d','symbols','devicesets'))]
    if len(candidates)!=1:raise ValueError('Returned library identity not present in schematic')
    for section in ('packages','packages3d','symbols','devicesets'):
        a,b=candidates[0].find(section),supplied.find(section)
        if cache_definitions(a)!=cache_definitions(b):raise ValueError('Returned library cache differs: '+section)
    managed={name:ET.parse(require(rec)).getroot() for name,rec in plan.get('managed_libraries',{}).items()}
    changed,selections=substitute(native,plan.get('passives',[]),managed)
    from ..review.fusion_sync import authorized_rules
    rule_changes=authorized_rules(changed['brd'],plan.get('native_rule_updates',[]))
    if terminals(native)!=terminals(changed):raise ValueError('Managed selection changed terminal multiset')
    oldboard=native['brd'].find('drawing/board');newboard=changed['brd'].find('drawing/board')
    if native_canonical(oldboard.find('signals'))!=native_canonical(newboard.find('signals')):
        raise ValueError('Managed selection changed routed copper')
    # Footprint changes invalidate computed fill caches, not the pour rules or
    # contours. Keep a report of exactly which cached results were discarded.
    fills=[]
    for signal in newboard.findall('signals/signal'):
        for pour in signal.findall('polygonpour'):
            for cache in list(pour.findall('polygonfilldetails')):
                fills.append(dict(net=signal.get('name'),layer=pour.get('layer')));pour.remove(cache)
    output.mkdir(parents=True)
    projected={};notes={}
    for kind,doc in changed.items():
        (output/('accepted.'+kind)).write_bytes(ET.tostring(doc,encoding='utf-8',xml_declaration=True))
        projected[kind],notes[kind]=projection(doc)
        (output/('import.'+kind)).write_bytes(ET.tostring(projected[kind],encoding='utf-8',xml_declaration=True))
    exchange=repack(archive,output/'accepted.f3z',schematic=(output/'accepted.sch').read_bytes(),board=(output/'accepted.brd').read_bytes())
    report=dict(inputs=inputs,selections=selections,projection=notes,invalidated_fills=fills,
                authorized_native_rule_changes=rule_changes,
                terminal_multiset_preserved=True,routed_copper_preserved=True,
                sheets=[s.get('name') for s in changed['sch'].findall('drawing/schematic/sheets/sheet')],
                archive=exchange,native_fusion_open='not_verified',kicad_import='not_verified',
                retain_existing_kicad_models=plan.get('retain_existing_kicad_models',False))
    report['outputs']={p.name:digest(p) for p in output.iterdir() if p.is_file()}
    if any(digest(Path(p))!=pin for p,pin in inputs.items()):raise ValueError('Intake input changed during preparation')
    (output/'intake.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return report


def main():
    ap=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ('root','plan','output'):ap.add_argument('--'+key,type=Path,required=True)
    args=ap.parse_args()
    try:report=prepare(args.root,args.plan,args.output)
    except (ValueError,OSError,RuntimeError,KeyError,ET.ParseError) as error:
        print(json.dumps(dict(error=str(error),published=False)));return 2
    print(json.dumps(dict(sheets=report['sheets'],selections=len(report['selections']),validation='not_verified')))
    return 6


if __name__=='__main__':raise SystemExit(main())
