"""Stage a complete hash-bound review fixture, including transitive model/package assets.

Copies data only. Does not copy task state, generated pages or project-local tools.
Source CAD remains untouched; output gets a separate source contract and pointer.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage(config):
    source=Path(config['source_root']).resolve()
    target=Path(config['target_root']).resolve()
    if target==source or target.is_relative_to(source):
        raise ValueError('Fixture output must be separate from source')
    if target.exists():raise FileExistsError('Use a new fixture output directory')
    original=source/config.get('source_contract','review-source.json')
    original.resolve().relative_to(source)
    contract=json.loads(original.read_text(encoding='utf-8'))
    available=set(contract['inputs']) | set(config.get('extra_inputs',{}))
    missing=set(config.get('required_roles',[]))-available
    if missing:raise ValueError('Missing required review assets: '+', '.join(sorted(missing)))
    target.mkdir(parents=True)
    copied={}
    def copy_record(record, base=source):
        relative=Path(record['path'])
        if relative.is_absolute():raise ValueError('Fixture references must be relative')
        expected=record['sha256']
        candidates=list(dict.fromkeys(((source/relative).resolve(),(base/relative).resolve())))
        for candidate in candidates:candidate.relative_to(source)
        matching=[p for p in candidates if p.is_file() and sha(p)==expected]
        if not matching:raise ValueError('Missing or changed source asset: '+str(relative))
        incoming=matching[0]
        relative=incoming.relative_to(source)
        outgoing=(target/relative).resolve();outgoing.relative_to(target)
        key=relative.as_posix()
        if key in copied:
            if copied[key]!=expected:raise ValueError('Conflicting asset hashes')
            return
        outgoing.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(incoming,outgoing)
        if sha(outgoing)!=expected:raise ValueError('Copied asset differs')
        copied[key]=expected
        if incoming.suffix.lower()=='.json':
            walk(json.loads(incoming.read_text(encoding='utf-8')),incoming.parent)
    def walk(value, base):
        if isinstance(value,dict):
            if isinstance(value.get('path'),str) and isinstance(value.get('sha256'),str):
                copy_record(value,base)
            for item in value.values():walk(item,base)
        elif isinstance(value,list):
            for item in value:walk(item,base)
    for record in contract['inputs'].values():copy_record(record)
    copy_record(contract['policy'])
    policy_path=target/contract['policy']['path']
    policy=json.loads(policy_path.read_text(encoding='utf-8'))
    for role,relative in config.get('extra_inputs',{}).items():
        if role in contract['inputs']:raise ValueError('Cannot replace an existing source role')
        asset=(source/relative).resolve();asset.relative_to(source)
        record={'path':relative,'sha256':sha(asset)};copy_record(record)
        contract['inputs'][role]=record
    for role in config.get('extra_downloads',[]):
        if role not in contract['inputs']:raise ValueError('Unknown download role')
        if role not in policy['downloads']:policy['downloads'].append(role)
    contract['review_id']=config['review_id']
    if config.get('title'):contract['title']=config['title']
    if config.get('scope_note'):contract['scope']+=' '+config['scope_note']
    policy_path.write_text(json.dumps(policy,indent=2)+'\n',encoding='utf-8')
    contract['policy']['sha256']=sha(policy_path)
    origin={'source_contract_sha256':sha(original),'copied_assets':copied,
            'source_state_copied':False,'note':'Original Fusion source downloads precede native repairs when supplied.'}
    origin_path=target/'fixture-origin.json'
    origin_path.write_text(json.dumps(origin,indent=2)+'\n',encoding='utf-8')
    contract['inputs']['fixture_origin']={'path':'fixture-origin.json','sha256':sha(origin_path)}
    for relative,expected in copied.items():
        if sha(source/relative)!=expected:raise ValueError('Source changed during staging')
    output=target/'review-source.json'
    output.write_text(json.dumps(contract,indent=2)+'\n',encoding='utf-8')
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config',type=Path)
    parser.add_argument('--build',action='store_true')
    args=parser.parse_args()
    config=json.loads(args.config.read_text(encoding='utf-8'))
    output=stage(config)
    if args.build:
        from .build import build
        print(json.dumps(build(output.parent,output.name),indent=2))
    else:print(output)

if __name__=='__main__':main()
