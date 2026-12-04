"""Export path/device/branch contracts in the original subspec text format."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from utils.util_file import save_field_level_subspecs, save_line_level_subspecs


def safe_name(value):
    # Hash suffix prevents collisions between different device names sanitizing alike.
    readable = re.sub(r'[^A-Za-z0-9_.-]', '_', value)
    return readable if readable == value and readable not in {'.', '..', ''} else (
        readable[:60] + '_' + hashlib.sha256(value.encode()).hexdigest()[:8])


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def write_path_subspecs(result: dict, directory: Path) -> Path:
    """Write one path file and a corresponding directory of ordered device branches.

    Does not merge contracts across branches, devices, or paths. Formulas stay
    unchanged; only unrestricted=true uses the existing writer's 'empty' label.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    index = dict(schema_name='guarded-path-subspec-files', schema_version=1,
                 flow_id=result['flow_id'], destination=result['destination'],
                 source_report=result['source_report'],
                 source_report_sha256=result['source_report_sha256'],
                 association_complete=result['association_complete'],
                 operation=result.get('operation','reorganize-existing-branch-contracts-by-path'),
                 subspecs_recomputed=False,
                 source_stage4_report=result.get('source_stage4_report'),
                 source_stage4_sha256=result.get('source_stage4_sha256'), paths=[])
    for number, path in enumerate(result['paths'], 1):
        stem = f'path_{number:03d}_' + '_'.join(safe_name(x) for x in path['path'])
        device_refs = []
        text = [f"Path: {' -> '.join(path['path'])}",
                f"Flow: {result['flow_id']}", f"Destination: {result['destination']}",
                f"Outcome: {path['outcome']}", 'Condition (SMT):', path['condition_smt'], '',
                'Device / Branch / Files:']
        contexts = path.get('network_device_contexts')
        selected = path['branches']
        if contexts is not None:
            selected = [branch for ctx in contexts.values() for branch in ctx['branches']]
            for device, ctx in contexts.items():
                device_dir = directory / stem / safe_name(device)
                device_dir.mkdir(parents=True, exist_ok=True)
                dump(device_dir / 'device_context.json', dict(device=device,
                    on_path=device in path['path'], branch_count=len(ctx['branches']),
                    uncovered_guard_smt=ctx['uncovered_guard_smt']))
        for step, branch in enumerate(selected, 1):
            if contexts is not None:
                name = branch.get('branch_name', Path(branch['seed_file']).stem)
                relative = Path(stem) / safe_name(branch['router']) / (safe_name(name) + '_' + branch['candidate_id'][-12:])
            else:
                relative = Path(stem) / f'{step:02d}_{safe_name(branch["router"])}' 
            device_dir = directory / relative
            device_dir.mkdir(parents=True, exist_ok=True)
            branch_name = branch.get('branch_name', Path(branch['seed_file']).stem.removeprefix('seed_'))
            dump(device_dir / 'branch.json', branch)
            if 'stage4_provenance' in branch:
                dump(device_dir / 'stage4_provenance.json', branch['stage4_provenance'])
                from forwarding.provenance import render_stage4_provenance
                (device_dir / 'stage4_provenance.txt').write_text(
                    render_stage4_provenance(branch['stage4_provenance']))
            seed_ref = None
            if result.get('source_consistency_directory'):
                seed_root = Path(result['source_consistency_directory']).resolve()
                seed = (seed_root / branch['seed_file']).resolve()
                if not seed.is_relative_to(seed_root):
                    raise ValueError('seed path escapes consistency directory')
                seed_bytes = seed.read_bytes()
                if hashlib.sha256(seed_bytes).hexdigest() != branch['seed_sha256']:
                    raise ValueError(f'stale seed: {seed}')
                (device_dir / 'seed.smt2').write_bytes(seed_bytes)
                seed_ref = str(relative / 'seed.smt2')
            (device_dir / 'branch.txt').write_text('\n'.join([
                f"Device: {branch['router']}", f"Branch: {branch_name}",
                f"Candidate ID: {branch['candidate_id']}", f"Guard (SMT): {branch['guard_smt']}",
                f"Path context (SMT): {branch.get('path_context_guard_smt', path['condition_smt'])}",
                f"Seed: {branch['seed_file']}", f"Seed SHA-256: {branch['seed_sha256']}",
                f"Field targets: {len(branch['fields'])}", f"Line targets: {len(branch['lines'])}",
                'Config owners are identified by each Config_<owner>_* target.', '']))
            for key, filename, target, writer in (
                ('fields', 'field_level_subspecs.txt', 'config', save_field_level_subspecs),
                ('lines', 'line_level_subspecs.txt', 'line_group', save_line_level_subspecs)):
                contracts = {}
                for item in branch[key]:
                    if item[target] in contracts:
                        raise ValueError(f'duplicate target within branch: {item[target]}')
                    contracts[item[target]] = {'empty' if item['unrestricted'] else item['constraint']}
                writer(device_dir / filename, contracts)
            ref = dict(step=step, device=branch['router'], branch_name=branch_name,
                       candidate_id=branch['candidate_id'], on_path=branch['router'] in path['path'],
                       branch_file=str(relative / 'branch.json'), seed_file=seed_ref,
                       field_subspecs=str(relative / 'field_level_subspecs.txt'),
                       line_subspecs=str(relative / 'line_level_subspecs.txt'))
            device_refs.append(ref)
            text += [f"{step}. {branch['router']} / {branch_name}",
                     f"   Branch: {relative / 'branch.txt'}", f"   Seed: {seed_ref}",
                     f"   Fields: {ref['field_subspecs']}", f"   Lines: {ref['line_subspecs']}"]
        path_record = dict(path=path['path'], condition_smt=path['condition_smt'],
                           outcome=path['outcome'], devices=device_refs,
                           all_devices=list(contexts) if contexts is not None else path['path'],
                           contract_scope=result.get('branch_scope',
                               'all-network-devices' if contexts is not None else 'path-devices'))
        (directory / stem).mkdir(exist_ok=True)
        dump(directory / stem / 'path.json', path_record)
        (directory / stem / 'path.txt').write_text('\n'.join(text) + '\n')
        index['paths'].append(dict(path_file=f'{stem}/path.json', path_text=f'{stem}/path.txt',
                                   path=path['path'], devices=device_refs))
    dump(directory / 'index.json', index)
    (directory / 'index.txt').write_text('\n'.join([
        f"Flow: {result['flow_id']}", f"Path count: {len(index['paths'])}",
        'Each path folder contains path.txt/path.json and ordered device branch directories.',
        'Field/line files use the original subspec format. No path intersection is applied.',
        *[f"{' -> '.join(p['path'])}: {p['path_text']}" for p in index['paths']], '']))
    return directory / 'index.txt'
