"""Rebuild the human catalogue index and manufacturer source directory after reviewed imports."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from hardware_agent import HardwareAgent, ROOT, VERSION, read_json, write_json


def retrieval_counts(agent):
    return Counter(source.get('retrieval_status', 'not_recorded')
                   for component in agent.components.values() for source in component['sources'])


def write_release(stats, retrieval, verification=None):
    path = ROOT / 'release.json'
    release = read_json(path) if path.is_file() else {
        'research_date': max(stats['review_dates']),
        'scope': 'Usable skill and local MCP toolkit with a sourced seed, not a trained recognition model or exhaustive market database.',
        'not_connected': ['ChatGPT web remote deployment', 'bundled image recognition model', 'continuous video', 'EasyEDA control'],
        'voice': 'Host supplies voice and vision.',
    }
    release.update(release=stats['version'], stats=stats, component_source_reference_retrieval_states=dict(retrieval))
    if verification is not None:
        release['mcp_tools'] = verification['mcp_tools']
        release['software_verification'] = {
            **release.get('software_verification', {}), **verification['software_verification'],
        }
    write_json(path, release)


def write_manifest():
    paths = subprocess.check_output(
        ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT
    ).split(b'\0')
    files = []
    for name in sorted({os.fsdecode(path) for path in paths if path} - {'manifest.json'}):
        path = ROOT / name
        if path.is_symlink():
            payload = os.fsencode(os.readlink(path))
        elif path.is_file():
            payload = path.read_bytes()
            if b'\0' not in payload[:8000]:
                payload = payload.replace(b'\r\n', b'\n')
        else:
            continue
        files.append({'path': name, 'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload)})
    # The manifest omits its own digest.
    write_json(ROOT / 'manifest.json', {'release': VERSION, 'hashing': 'repository (git index) content, LF line endings',
                                        'files': files})


def rebuild_catalogue(verification):
    agent = HardwareAgent()
    agent._require_valid()
    directory = [s for s in agent.registry['sources'] if s['kind'] != 'component_document_directory']
    groups = {}
    for c in sorted(agent.components.values(), key=lambda x:(x['manufacturer'],x['id'])):
        group = groups.setdefault(c['manufacturer'], {'categories':set(),'component_ids':[],'sources':{}})
        group['categories'].add(c['category'])
        group['component_ids'].append(c['id'])
        for source in c['sources']:
            group['sources'][source['url']] = source
    for name, group in groups.items():
        ident = re.sub('[^a-z0-9]+','-',name.lower()).strip('-')
        directory.append({'id':'maker-'+ident,'name':name,'manufacturer':name,
            'kind':'component_document_directory','categories':sorted(group['categories']),
            'component_ids':group['component_ids'],
            'documents':[{'url':s['url'],'retrieval_status':s.get('retrieval_status','not_recorded'),
                          'accessed_on':s['accessed_on']} for s in group['sources'].values()],
            'use_for':'Read the applicable full component record and its claim/access limitations. Source links are not stock or complete design verification.',
            'availability':'not_checked'})
    write_json(ROOT/'data/source-registry.json',{'schema_version':1,'sources':directory})
    agent = HardwareAgent()
    stats = agent.stats()
    retrieval = retrieval_counts(agent)
    lines = ['# Component catalogue index','',
        f"Reviewed seed: {stats['components']} component/family/module/board entries; {len(groups)} canonical manufacturer names; {stats['finished_device_guides']} finished-device guides; {stats['connection_patterns']} conditional connection patterns; {stats['build_recipes']} build architectures.",
        '', 'This is a human index of the local library. Orderable suffixes, component package-pad mapping, market stock and complete circuits require further verification. Use the tools to read full records and sources.', '',
        f"The engineering layer adds {stats['engineering']['circuit_blocks']} circuit blocks, {stats['engineering']['board_profiles']} specific board/header profiles and {stats['engineering']['engineering_checklists']} evidence checklists. See [project engineering](project-engineering.md), [discrete circuits](discrete-circuit-design.md) and [GPIO/expansion](gpio-and-expansion.md).", '',
        '## Completed-device guides', '',
        'Use `search_finished_devices` and `get_device_guide` for exact-variant identification, existing firmware, first use and programming. Documentary guides are not physical tests or GPIO profiles. Confirm the exact unit before wiring or uploading.', '',
        '| ID | Model | SKU / revision scope |', '|---|---|---|']
    for component in sorted(agent.components.values(), key=lambda c:c['id']):
        device = component.get('finished_device')
        if device:
            identity = device['identity']
            fields = [component['id'],identity['model'],identity.get('sku') or identity['revision_scope']]
            lines.append('| ' + ' | '.join(str(s).replace('|','/') for s in fields) + ' |')
    lines += ['', '## All records', '', '| ID | Component | Manufacturer | Entity | Category |', '|---|---|---|---|---|']
    for c in sorted(agent.components.values(),key=lambda x:(x['category'],x['id'])):
        fields = [c[k].replace('|','/') for k in ('id','name','manufacturer','entity_type','category')]
        lines.append('| '+' | '.join(fields)+' |')
    lines += ['', '## Evidence retrieval', '',
        'Counts below are source references attached to component records; repeated URLs can appear in several records. Reading a product page does not establish every electrical detail.', '',
        '| Retrieval state | References |','|---|---|']
    lines += [f'| {k} | {v} |' for k,v in sorted(retrieval.items())]
    lines += ['', f"{stats['evidence']['provisional_source_access_records']} current records have only indexed/blocked access. Supplier-only evidence is separately qualified. The [catalogue audit](../data/catalog-audit.json) checks the original 139-record seed structurally and samples named claims, not every field or added device. Source access does not establish complete electrical verification; market availability remains unchecked."]
    (ROOT/'references/catalogue-index.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    write_release(stats, retrieval, verification)
    print(json.dumps({'components':stats['components'],'canonical_manufacturers':len(groups),
        'conditional_connection_patterns':stats['connection_patterns'],'source_links':stats['unique_component_and_connection_sources'],
        'retrieval_states':dict(retrieval)},ensure_ascii=False,indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--release-only', action='store_true', help='Update release.json without rebuilding catalogue files.')
    modes.add_argument('--manifest', action='store_true', help='Hash the working tree for manifest.json.')
    parser.add_argument('--verification', type=Path, help='Update MCP tool and software verification metadata from JSON.')
    args = parser.parse_args()
    if args.manifest:
        if args.verification:
            parser.error('--verification updates release.json and cannot be used with --manifest')
        write_manifest()
        return
    verification = read_json(args.verification) if args.verification else None
    if args.release_only:
        agent = HardwareAgent()
        agent._require_valid()
        write_release(agent.stats(), retrieval_counts(agent), verification)
    else:
        rebuild_catalogue(verification)


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    main()
