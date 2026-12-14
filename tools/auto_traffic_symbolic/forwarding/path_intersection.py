"""Intersect existing path-compatible branch contracts using the Stage-4 kernel."""
from importlib import import_module
import json
from pathlib import Path
from forwarding.output import safe_name
from utils.util_file import save_field_level_subspecs, save_line_level_subspecs

stage4=import_module('4_branch_intersection')


def intersect_path_level(engine, source, level):
    """Adapt source-command exports with non-editable lines to the old kernel.

    Empty target sets are metadata, not permission to edit arbitrary arguments.
    Only literal-true, source-mapped empty lines are accepted here.
    """
    key = 'fields' if level == 'field' else 'lines'
    configs_key = 'released_configs' if level == 'field' else 'configs'
    filtered = []
    empty = {}
    for branch in source['branches']:
        items = []
        for item in branch[key]:
            if item.get(configs_key) != []:
                items.append(item)
                continue
            projection = item.get('projection', {})
            if (level != 'line' or item.get('constraint') != 'true'
                    or item.get('unrestricted') is not True or item.get('constraint_ids') != []
                    or projection.get('granularity') != 'source-commands'
                    or projection.get('source_fields') != [] or not projection.get('source')):
                raise ValueError('Unsupported empty configuration target')
            engine._document_for(branch)  # original seed/hash validation still applies
            target = item['line_group']
            owner = engine._config_owner(target)
            empty.setdefault((owner, target), []).append(stage4.IntersectionSource(
                provenance_id=branch['provenance_id'], candidate_id=branch['candidate_id'],
                branch_name=branch['branch_name'], router=branch['router'],
                formula='true', unrestricted=True, constraint_ids=()))
        filtered.append({**branch, key: items})
    results = list(engine._intersect_level({'branches': filtered}, level))
    for (owner, target), sources in empty.items():
        if any(x.target == target for x in results):
            raise ValueError('Mixed editable and non-editable occurrences of one target')
        results.append(stage4.FinalSubspec(
            level=level, router=owner, config_owner=owner, target=target, configs=(),
            original_values={}, constraint='true', unrestricted=True,
            source_branch_count=len(sources), sources=tuple(sources),
            constraint_ids=(), constraint_provenance=()))
    return tuple(sorted(results, key=lambda x: (x.config_owner, x.target)))


def intersect_forwarding_branches(engine, path, branch_index, result):
    """Intersect the exact forwarding-step branches, retaining every config owner.

    Recompute from original branch formulas: deleting provenance from an already
    simplified full-network intersection would leave off-path restrictions behind.
    """
    chosen = {}
    for branch in path['branches']:
        identity = (branch['router'], branch['candidate_id'])
        if branch['router'] not in path['path']:
            raise ValueError('Forwarding branch device is outside the path')
        original = branch_index[identity]
        if branch['fields'] != original['fields'] or branch['lines'] != original['lines']:
            raise ValueError(f'Changed source branch contract: {identity}')
        chosen[identity] = original
    source = {'branches': list(chosen.values())}
    return dict(
        schema_name='forwarding-branch-intersection', schema_version=1,
        status='PASS', path=path['path'], path_guard_smt=path['condition_smt'],
        outcome=path['outcome'], branch_scope='forwarding-step-branches-only',
        configuration_scope='all owners referenced by the selected branches, including off-path owners',
        semantics='conjunction of original forwarding-step branch contracts per configuration owner',
        limitation='original whole-branch contracts; not reprojected under the path guard',
        edit_scope='single field or encoded parameters within one line; other configuration fixed',
        missing_target_semantics='not represented; never infer unrestricted',
        subspecs_recomputed=False, reachability_proved=False,
        source_stage3_sha256=result['source_report_sha256'],
        source_stage4_sha256=result['source_stage4_sha256'],
        branch_count=len(chosen),
        source_branches=[dict(router=b['router'], candidate_id=b['candidate_id'],
                              provenance_id=b['provenance_id'], branch_name=b['branch_name'],
                              guard_smt=b['selection_guard_smt'], seed_sha256=b['seed_sha256'])
                         for b in chosen.values()],
        fields=[x.to_dict() for x in intersect_path_level(engine, source, 'field')],
        lines=[x.to_dict() for x in intersect_path_level(engine, source, 'line')],
    )


def write_path_intersections(work, result, output, *, z3_path=None, timeout_seconds=30.0):
    """Group editable targets by configuration owner exactly as original Stage 4.

    Branch origins may be other devices: an owner's contract must account for
    every selected branch containing that owner's target, not just local seeds.
    """
    output=Path(output)
    engine=stage4.SymbolicIntersection(work, z3_path=z3_path, timeout_seconds=timeout_seconds)
    source,_=engine._load_source_report()
    branch_index={(b['router'],b['candidate_id']):b for b in source['branches']}
    summary=[]
    for number,path in enumerate(result['paths'],1):
        folder=output/(f'path_{number:03d}_'+'_'.join(safe_name(x) for x in path['path']))
        chosen={}
        for context in path['network_device_contexts'].values():
            for branch in context['branches']:
                identity=(branch['router'],branch['candidate_id'])
                original=branch_index[identity]
                if branch['fields']!=original['fields'] or branch['lines']!=original['lines']:
                    raise ValueError(f'Changed source branch contract: {identity}')
                chosen[identity]=original
        filtered={'branches':list(chosen.values())}
        fields=intersect_path_level(engine,filtered,'field')
        lines=intersect_path_level(engine,filtered,'line')
        gaps={device:ctx['uncovered_guard_smt'] for device,ctx in path['network_device_contexts'].items()
              if ctx['uncovered_guard_smt'] is not None}
        payload=dict(schema_name='path-compatible-branch-intersection',schema_version=1,
            status='PASS',path=path['path'],path_guard_smt=path['condition_smt'],
            semantics='conjunction of existing compatible branch contracts per configuration owner',
            limitation='conservative reuse of original whole-branch contracts; not a maximal path-preserving region',
            branch_count=len(chosen),source_stage3_sha256=result['source_report_sha256'],
            source_stage4_sha256=result['source_stage4_sha256'],subspecs_recomputed=False,
            branch_coverage_complete=not gaps,uncovered_device_guards=gaps,
            source_branches=[dict(router=b['router'],candidate_id=b['candidate_id'],guard_smt=b['guard_smt'],
                                 path_context_guard_smt=b['path_context_guard_smt'])
                             for ctx in path['network_device_contexts'].values() for b in ctx['branches']],
            fields=[x.to_dict() for x in fields],lines=[x.to_dict() for x in lines])
        (folder/'intersection.json').write_text(json.dumps(payload,indent=2)+'\n')
        for owner in result['device_scope']:
            directory=folder/safe_name(owner);directory.mkdir(exist_ok=True)
            owned_fields=[x.to_dict() for x in fields if x.config_owner==owner]
            owned_lines=[x.to_dict() for x in lines if x.config_owner==owner]
            metadata=dict(device=owner,grouping='configuration-owner',status='PASS',
                          path=path['path'],path_guard_smt=path['condition_smt'],
                          branch_coverage_complete=not gaps,uncovered_device_guards=gaps,
                          fields=owned_fields,lines=owned_lines)
            (directory/'intersection.json').write_text(json.dumps(metadata,indent=2)+'\n')
            save_field_level_subspecs(directory/'field_level_subspecs.txt',
                {x['target']:{'empty' if x['unrestricted'] else x['constraint']} for x in owned_fields})
            save_line_level_subspecs(directory/'line_level_subspecs.txt',
                {x['target']:{'empty' if x['unrestricted'] else x['constraint']} for x in owned_lines})
        summary.append(dict(path=path['path'],branch_count=len(chosen),fields=len(fields),lines=len(lines),
                            branch_coverage_complete=not gaps,status='PASS'))
    (output/'intersection_index.json').write_text(json.dumps(summary,indent=2)+'\n')
    index_path=output/'index.json'
    index=json.loads(index_path.read_text())
    index['branch_subspecs_recomputed']=False
    index['path_intersections_computed']=True
    index['device_summary_grouping']='configuration-owner, matching original Stage 4'
    index_path.write_text(json.dumps(index,indent=2)+'\n')
    text_path=output/'index.txt'
    text=text_path.read_text().replace(
        'Field/line files use the original subspec format. No path intersection is applied.',
        'Branch formulas stay unchanged. Device-root field/line files intersect all path-compatible sources by configuration owner.')
    text_path.write_text(text+'\nDevice summaries: <path>/<device>/field_level_subspecs.txt and line_level_subspecs.txt\nOriginal branches and seeds remain in the device branch subdirectories.\n')
    return summary


def render_forwarding_subspecs(metadata, level):
    """Readable per-target formulas and their branch/atom provenance."""
    branches = {b['provenance_id']: b for b in metadata['source_branches']}
    title, label = ('Field-Level Subspecs', 'Config Variable') if level == 'fields' else (
        'Line-Level Subspecs', 'Line Group')
    text = [title, '=' * len(title), '',
            f"Forwarding path: {' -> '.join(metadata['path'])}",
            f"Configuration owner: {metadata['device']}",
            f"Path condition (includes failure budget): {metadata['path_guard_smt']}",
            f"Scope: {metadata['branch_scope']}",
            'Provenance records logical sources, not necessary fault causes.',
            'Other configuration stays at reference values.', '']
    if not metadata[level]:
        text.append('No encoded configuration targets for this device at this level.')
    for item in metadata[level]:
        text += [f"{label}: {item['target']}", 'Subspecs (1):',
                 f"  1. {item['constraint']}"]
        if item.get('origin') == 'supplemental_off_path_empty':
            text += ['Origin: supplemental off-path empty',
                     'Empty: no constraint in the represented off-path branch contracts.',
                     f"Analysis scope: {item['analysis_scope']}"]
        if item['configs'] == []:
            text.append('Editability: not_editable (no encoded parameters).')
        text.append('Branch provenance:')
        for source in item['sources']:
            branch = branches[source['provenance_id']]
            text += [f"  Branch: {source['router']} / {source['branch_name']}",
                     f"  Provenance ID: {source['provenance_id']}",
                     f"  Candidate ID: {source['candidate_id']}",
                     f"  Original branch guard: {branch['guard_smt']}",
                     f"  Seed SHA256: {branch['seed_sha256']}",
                     f"  Source constraint IDs: {', '.join(source['constraint_ids']) or '(none)'}",
                     f"  Original branch formula: {source['formula']}"]
            for key in ('branch_file', 'stage4_provenance_file'):
                if key in branch:
                    text.append(f"  {key}: {branch[key]}")
        text.append('Constraint provenance:')
        for atom in item['constraint_provenance']:
            text += [f"  Constraint ID: {atom['constraint_id']}",
                     f"  Formula: {atom['formula']}"]
            derivation = atom.get('derivation', {})
            text.append(f"  Derivation: {derivation.get('operation', 'legacy')} / {derivation.get('attribution_scope', 'legacy')}")
            for ref in atom.get('branch_lineage_refs', []):
                lineage = item['branch_lineage'][ref]
                selection = lineage.get('selection') or {}
                text.append(f"  Contributing branch: {lineage['router']} / {lineage['branch_name']}; selected peer: {selection.get('selected_peer')}")
                source_command = lineage.get('source_command', {}).get('source')
                if source_command:
                    text.append(f"  Source command: {source_command['command']} (line {source_command['line']})")
                for model in lineage['model_context']:
                    text.append(f"  Model context [{model['assertion_index']}]: {model['expression']}")
                    for config in model['configuration_references']:
                        text.append(f"    Related model input: {config['symbol']} = {config['original_value']}")
            for source in atom['sources']:
                text.append(f"  From branch: {source['branch_name']} / {source['provenance_id']}"
                            f" / source constraints: {', '.join(source['source_constraint_ids'])}")
        if not item['constraint_provenance']:
            text.append('  No additional constraint atoms.')
        text += ['-' * 50, '']
    return '\n'.join(text) + '\n'


def append_off_path_empty(engine, payload, branches):
    """Append only absent editable targets whose off-path intersection is true."""
    added = {'fields': 0, 'lines': 0}
    used = set()
    for key, level, target_key in (('fields', 'field', 'config'), ('lines', 'line', 'line_group')):
        existing = {item['target'] for item in payload[key]}
        filtered = []
        for branch in branches:
            if branch['router'] in payload['path']:
                raise ValueError('Expected off-path branch for empty supplementation')
            items = [item for item in branch[key] if item[target_key] not in existing]
            filtered.append({**branch, key: items})
        for item in intersect_path_level(engine, {'branches': filtered}, level):
            if not item.configs or not item.unrestricted:
                continue
            value = item.to_dict()
            value['origin'] = 'supplemental_off_path_empty'
            value['analysis_scope'] = 'represented compatible off-path branches; missing targets are not unrestricted'
            payload[key].append(value)
            added[key] += 1
            used.update(s.provenance_id for s in item.sources)
    present = {b['provenance_id'] for b in payload['source_branches']}
    for branch in branches:
        if branch['provenance_id'] in used - present:
            payload['source_branches'].append(dict(
                router=branch['router'], candidate_id=branch['candidate_id'],
                provenance_id=branch['provenance_id'], branch_name=branch['branch_name'],
                guard_smt=branch['selection_guard_smt'], seed_sha256=branch['seed_sha256']))
            present.add(branch['provenance_id'])
    payload['supplemental_empty_counts'] = added
    payload.setdefault('forwarding_branch_count', payload['branch_count'])
    payload['branch_count'] = len(payload['source_branches'])
    payload['branch_scope'] = 'forwarding-step-branches-plus-off-path-empty'
    payload['semantics'] = 'forwarding-step contracts take priority; append absent editable off-path true contracts only'
    return used


def prepare_forwarding_subspecs(work, result, *, z3_path=None, timeout_seconds=30.0):
    """Compute key contracts first, then supplement known off-path empty items."""
    engine = stage4.SymbolicIntersection(work, z3_path=z3_path, timeout_seconds=timeout_seconds)
    source, _ = engine._load_source_report()
    branch_index = {(b['router'], b['candidate_id']): b for b in source['branches']}
    from forwarding.lineage import attach_lineage
    originals = {b['provenance_id']: b for b in source['branches']}
    payloads = []
    for path in result['paths']:
        payload = intersect_forwarding_branches(engine, path, branch_index, result)
        off_path = {}
        for router, context in path['network_device_contexts'].items():
            if router in path['path']:
                continue
            for branch in context['branches']:
                identity = (branch['router'], branch['candidate_id'])
                original = branch_index[identity]
                if branch['fields'] != original['fields'] or branch['lines'] != original['lines']:
                    raise ValueError(f'Changed source branch contract: {identity}')
                off_path[identity] = original
        extra = append_off_path_empty(engine, payload, list(off_path.values()))
        contexts_by_id = {b['provenance_id']: b for context in path['network_device_contexts'].values()
                          for b in context['branches']}
        attach_lineage(engine, payload, originals, contexts_by_id)
        keep = extra | {b['provenance_id'] for b in path['branches']}
        # Export provenance only for the key branches and supplemental sources.
        contexts = {}
        for router, context in path['network_device_contexts'].items():
            selected = [b for b in context['branches'] if b['provenance_id'] in keep]
            if selected:
                contexts[router] = {**context, 'branches': selected}
        path['network_device_contexts'] = contexts
        payloads.append(payload)
    return payloads


def write_forwarding_device_subspecs(payload, folder):
    """Export the selected contracts by config owner in the original text format."""
    owners = sorted(set(payload['path']) | {
        item['config_owner'] for level in ('fields', 'lines') for item in payload[level]})
    files = []
    for owner in owners:
        directory = Path(folder) / safe_name(owner)
        directory.mkdir(parents=True, exist_ok=True)
        fields = [x for x in payload['fields'] if x['config_owner'] == owner]
        lines = [x for x in payload['lines'] if x['config_owner'] == owner]
        source_ids = {s['provenance_id'] for item in fields + lines for s in item['sources']}
        source_branches = []
        for branch in payload['source_branches']:
            if branch['provenance_id'] not in source_ids:
                continue
            branch = dict(branch)
            relative = (Path('..') / safe_name(branch['router']) /
                        (safe_name(branch['branch_name']) + '_' + branch['candidate_id'][-12:]))
            if (directory / relative / 'branch.txt').exists():
                branch['branch_file'] = str(relative / 'branch.txt')
                branch['stage4_provenance_file'] = str(relative / 'stage4_provenance.txt')
            source_branches.append(branch)
        metadata = dict(
            schema_name='forwarding-device-subspecs', schema_version=1,
            device=owner, on_path=owner in payload['path'], grouping='configuration-owner',
            status=payload['status'], path=payload['path'], path_guard_smt=payload['path_guard_smt'],
            branch_scope=payload['branch_scope'], semantics=payload['semantics'],
            limitation=payload['limitation'], edit_scope=payload['edit_scope'],
            missing_target_semantics=payload['missing_target_semantics'],
            source_stage3_sha256=payload['source_stage3_sha256'],
            source_stage4_sha256=payload['source_stage4_sha256'],
            source_branches=source_branches,
            reachability_proved=False, fields=fields, lines=lines)
        (directory / 'forwarding_subspecs.json').write_text(json.dumps(metadata, indent=2) + '\n')
        (directory / 'field_level_subspecs.txt').write_text(render_forwarding_subspecs(metadata, 'fields'))
        (directory / 'line_level_subspecs.txt').write_text(render_forwarding_subspecs(metadata, 'lines'))
        files.append(dict(device=owner, on_path=metadata['on_path'],
            subspecs=f'{safe_name(owner)}/forwarding_subspecs.json',
            fields=f'{safe_name(owner)}/field_level_subspecs.txt',
            lines=f'{safe_name(owner)}/line_level_subspecs.txt'))
    return files


def write_forwarding_subspecs(work, result, output, *, z3_path=None, timeout_seconds=30.0, payloads=None):
    """Only process forwarding-step branches; skip network branch association."""
    if payloads is None:
        payloads = prepare_forwarding_subspecs(work, result, z3_path=z3_path,
                                              timeout_seconds=timeout_seconds)
    index_path = Path(output) / 'index.json'
    index = json.loads(index_path.read_text())
    index['branch_scope'] = 'forwarding-step-branches-plus-off-path-empty'
    for number, (path, payload) in enumerate(zip(result['paths'], payloads), 1):
        folder = Path(output) / (f'path_{number:03d}_' + '_'.join(safe_name(x) for x in path['path']))
        payload['schema_name'] = 'forwarding-subspecs'
        payload['device_files'] = write_forwarding_device_subspecs(payload, folder)
        (folder / 'forwarding_subspecs.json').write_text(json.dumps(payload, indent=2) + '\n')
        index['paths'][number - 1]['forwarding_subspecs'] = folder.name + '/forwarding_subspecs.json'
    index_path.write_text(json.dumps(index, indent=2) + '\n')
    text_path = Path(output) / 'index.txt'
    text = text_path.read_text().replace(
        'Field/line files use the original subspec format. No path intersection is applied.',
        'Forwarding-step contracts take priority; only absent editable empty contracts from compatible off-path branches are appended.')
    text_path.write_text(text + '\nPer-path summary: <path>/forwarding_subspecs.json\n'
                         'Device summaries: <path>/<device>/forwarding_subspecs.json, '
                         'field_level_subspecs.txt and line_level_subspecs.txt\n')
