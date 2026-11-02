"""Derive review findings and check evidence from a bound native repair report.

Project-specific group IDs/titles are JSON data. Actual DRC/ERC results decide
their status; unknown finding types remain visible. No exclusions or waivers.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path

from ..evidence import digest
from .tasks import review_id


def build(board, report_path, prior_path, groups_path, output):
    board,report_path,prior_path,groups_path,output=map(Path,(board,report_path,prior_path,groups_path,output))
    if output.exists():raise ValueError('Evidence output must be new')
    pins={str(p):digest(p) for p in (board,report_path,prior_path,groups_path)}
    report=json.loads(report_path.read_bytes());prior=json.loads(prior_path.read_bytes());groups=json.loads(groups_path.read_bytes())
    board_sha=pins[str(board)]
    if report['board_sha256']!=board_sha:raise ValueError('Native repair report belongs to another board')
    if prior['board_sha256'] not in report['inputs'].values():raise ValueError('Prior findings do not describe the repaired source')
    drc=report['drc'];counts=Counter(v['type'] for v in drc.get('violations',[]));covered=set();rows=[]
    for old in prior['findings']:
        row=copy.deepcopy(old);group=groups.get(row['id'])
        if group is not None:
            kinds=group['types'];covered.update(kinds);count=sum(counts[k] for k in kinds)
            row['status']='open' if count else 'resolved'
            row['title']=group['open_title'] if count else group['resolved_title']
            row['description']='Fresh native DRC: '+str(count)+' matching findings; '+json.dumps({k:counts[k] for k in kinds})
            row['native_types']=kinds;row['native_count']=count
        rows.append(row)
    for kind in sorted(counts.keys()-covered):
        rows.append(dict(id='native-drc-'+kind,kind='native_drc',status='open',severity='error',
                         title=str(counts[kind])+' native DRC findings: '+kind, references=[],native_count=counts[kind]))
    if drc.get('unconnected_items'):
        rows.append(dict(id='native-opens',kind='routing_open',status='open',severity='error',references=[],
                         title=str(len(drc['unconnected_items']))+' native unconnected items'))
    erc=[v for s in report['erc'].get('sheets',[]) for v in s.get('violations',[])]
    for kind in sorted({v['type'] for v in erc}):
        selected=[v for v in erc if v['type']==kind]
        rows.append(dict(id='native-erc-'+kind,kind='native_erc',status='open',severity='error',references=[],
                         title=str(len(selected))+' ERC findings: '+kind,
                         description='; '.join(v.get('description','') for v in selected)))
    findings=dict(schema_version=1,board_sha256=board_sha,engine=report['engine'],findings=rows,
                  input_hashes=pins,scope='Fresh native DRC/ERC; source and physical terminal parity verified; no manufacturing approval.')
    findings['review_id']=review_id(findings)
    drc_count=sum(counts.values())+len(drc.get('unconnected_items',[]))+len(drc.get('schematic_parity',[]))
    evidence=dict(status='failed' if drc_count or erc else 'passed',board_sha256=board_sha,
                  finding='%d DRC, %d ERC findings; %d opens; source and PCB terminal parity match.' % (drc_count,len(erc),len(drc.get('unconnected_items',[]))),input_hashes=pins)
    if any(digest(p)!=pin for p,pin in pins.items()):raise ValueError('Evidence input changed')
    output.mkdir(parents=True)
    for name,data in [('findings.json',findings),('native-evidence.json',evidence)]:
        (output/name).write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    return findings,evidence


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ('board','report','prior','groups','out'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args(argv)
    try:
        f,e=build(a.board,a.report,a.prior,a.groups,a.out)
        print(json.dumps(dict(output=str(a.out),findings=len(f['findings']),status=e['status'])))
        return 5 if e['status']=='failed' else 0
    except (ValueError,KeyError,OSError) as error:print(json.dumps({'error':str(error)}));return 2


if __name__=='__main__':raise SystemExit(main())
