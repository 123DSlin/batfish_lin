"""Versioned, path-selected configuration contracts with fault/route provenance.

This is a data interface, not a UI or a new configuration projection. Failure
contexts describe applicability and provenance, never causal counterexamples.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from forwarding.output import safe_name
from forwarding.paths import conjunction
from forwarding.target_domains import TargetDomains
from utils.util_smt import (
    parse_smt2_sexpr, tokenize_smt2_sexpr, subspec_string_to_smt2_and,
)


class FaultContexts:
    """Exact symbolic condition plus solver-proven per-link necessities."""

    def __init__(self, engine):
        self.engine = engine
        self.cache = {}
        self.links = [dict(
            id=v.variable_id, endpoints=[v.first_router, v.second_router],
            symbol=engine.encoder.symbol(v.variable_id), polarity=v.polarity,
        ) for v in engine.encoder.variables]

    def describe(self, guard):
        if guard in self.cache:
            return self.cache[guard]
        engine = self.engine
        if not engine.sat(guard):
            raise ValueError('Cannot publish an unsatisfiable fault context')
        ast = parse_smt2_sexpr(tokenize_smt2_sexpr(guard))
        simplified = engine.solver.simplify(engine.document, ast)
        if not engine.solver.equivalent(engine.document, ast, simplified)[0]:
            raise ValueError('Fault context simplification is not equivalent')
        exact = subspec_string_to_smt2_and(simplified) or 'true'
        states = {'required_up': [], 'required_down': [], 'variable': []}
        all_up = []
        for link in self.links:
            up = link['symbol'] if link['polarity'] == 'UP' else f"(not {link['symbol']})"
            all_up.append(up)
            if not engine.sat(conjunction(guard, f'(not {up})')):
                states['required_up'].append(link['id'])
            elif not engine.sat(conjunction(guard, up)):
                states['required_down'].append(link['id'])
            else:
                states['variable'].append(link['id'])
        result = dict(
            condition_smt=exact,
            condition_ast=parse_smt2_sexpr(tokenize_smt2_sexpr(exact)),
            equivalence_check='UNSAT',
            includes_no_failure=engine.sat(conjunction(guard, *all_up)),
            link_states=states,
            link_states_semantics='necessary per-link states only; variable links are NOT independent; use condition_smt for the complete condition',
        )
        # Offer a compact description only when the complete condition really
        # is a conjunction of link states under the common failure budget.
        # A budget exhausted by required failures already forces all other
        # links up; listing those states again is redundant.
        budget = getattr(engine, 'budget', 'true')
        link_index = {link['id']: link for link in self.links}
        def literal(identifier, is_up):
            link = link_index[identifier]
            positive = is_up == (link['polarity'] == 'UP')
            return link['symbol'] if positive else f"(not {link['symbol']})"
        required = [(i, False) for i in states['required_down']]
        required += [(i, True) for i in states['required_up']]
        cube = conjunction(budget, *(literal(i, up) for i, up in required))
        # The guard implies the cube by construction. Check the other direction.
        if not engine.sat(conjunction(cube, f'(not {guard})')):
            # Remove redundant UP literals; retain required failures as the
            # meaningful context rather than replacing them by equivalent UPs.
            for identifier, up in list(required):
                if not up:
                    continue
                trial = [(i, u) for i, u in required if i != identifier]
                candidate = conjunction(budget, *(literal(i, u) for i, u in trial))
                if not engine.sat(conjunction(candidate, f'(not {guard})')):
                    required = trial
            result['display_condition'] = dict(
                kind='link_states_with_budget',
                required_failed=[i for i, up in required if not up],
                required_up=[i for i, up in required if up],
                condition_smt=conjunction(budget, *(literal(i, up) for i, up in required)),
                equivalence_check='UNSAT',
                semantics='all other links may vary subject to the shared failure budget',
            )
        else:
            result['display_condition'] = dict(
                kind='combined_condition', condition_smt=exact,
                equivalence_check='UNSAT',
                semantics='per-link necessities alone are insufficient; retain the complete condition',
            )
        self.cache[guard] = result
        return result


def _target_view(item, level, contexts, originals, domains=None):
    """Keep exact intersection and atom provenance; join every source by ID."""
    result = deepcopy(item)
    contributions = []
    target_key = 'config' if level == 'fields' else 'line_group'
    for source in item['sources']:
        pid = source['provenance_id']
        context = contexts[pid]
        if (source['router'], source['candidate_id']) != (
            context['verification_device'], context['candidate_id']
        ):
            raise ValueError('Intersection source identity mismatch')
        original = next(x for x in originals[pid][level] if x[target_key] == item['target'])
        if source['formula'] != original['constraint']:
            raise ValueError('Intersection source formula mismatch')
        projection = original.get('projection', {})
        command = original.get('source_command')
        if command is None and projection.get('source'):
            command = {key: deepcopy(projection.get(key)) for key in
                       ('source', 'source_fields', 'compilation', 'limitations')}
        contributions.append(dict(
            context_id=pid, formula=source['formula'],
            unrestricted=source['unrestricted'],
            constraint_ids=source['constraint_ids'],
            source_command=deepcopy(command),
            projection=deepcopy(original.get('projection')),
        ))
        if domains is not None:
            contributions[-1]['restriction'] = domains.classify(
                dict(configs=item.get('configs'), constraint=source['formula']),
                command, originals[pid])
    commands = [c['source_command'] for c in contributions if c['source_command'] is not None]
    if commands and any(c != commands[0] for c in commands):
        raise ValueError('Conflicting source-command mappings for one target')
    result.update(
        availability=('not_editable' if item.get('configs') == [] else
                      'unrestricted' if item['unrestricted'] else 'constrained'),
        edit_scope='single-field' if level == 'fields' else 'single-line',
        other_configuration='pinned to reference values',
        source_command=commands[0] if commands else None,
        contributions=contributions,
        provenance_semantics='branch contributions, not necessary causes or counterexamples',
    )
    if domains is not None:
        result['restriction'] = domains.classify(
            item, result['source_command'], originals[item['sources'][0]['provenance_id']])
    return result


def write_contract_interface(engine, result, output):
    """Emit one selectable contract per path; devices keyed by configuration owner.

    Requires completed, equivalence-checked path intersections. An absent target
    is not interpreted as unrestricted. Original branches remain untouched.
    """
    output = Path(output)
    faults = FaultContexts(engine)
    domains = TargetDomains(engine)
    originals = {b['provenance_id']: b for b in engine.report['branches']}
    manifest = dict(
        schema_name='path-configuration-contracts', schema_version=1,
        status='PASS', scope=deepcopy(engine.report['scope']),
        query={key: result[key] for key in ('source', 'destination', 'final_node', 'vrf')},
        failure_model=dict(max_failures=engine.report['scope']['k'],
                           budget_smt=result['failure_budget_smt'], links=faults.links),
        source_stage3_sha256=result['source_report_sha256'],
        source_stage4_sha256=result['source_stage4_sha256'],
        symbolic_route_sha256=result['symbolic_route_sha256'],
        association_complete=result['association_complete'],
        diagnostics=result['diagnostics'],
        semantics='intersection of existing whole-branch contracts compatible with each path',
        subspecs_recomputed=False, counterexamples_computed=False,
        missing_target_semantics='not represented; never infer unrestricted',
        paths=[],
    )
    for number, path in enumerate(result['paths'], 1):
        folder = f'path_{number:03d}_' + '_'.join(safe_name(x) for x in path['path'])
        raw = (output / folder / 'intersection.json').read_bytes()
        intersection = json.loads(raw)
        if intersection['status'] != 'PASS' or intersection['path_guard_smt'] != path['condition_smt']:
            raise ValueError('Path intersection does not match path context')
        for key in ('source_stage3_sha256', 'source_stage4_sha256'):
            if intersection[key] != manifest[key]:
                raise ValueError('Stale path intersection source')
        if intersection.get('path') != path['path']:
            raise ValueError('Path intersection node sequence mismatch')
        contexts = {}
        devices = {}
        for device, network in path['network_device_contexts'].items():
            ids = []
            for branch in network['branches']:
                pid = branch['provenance_id']
                ids.append(pid)
                contexts[pid] = dict(
                    verification_device=device, candidate_id=branch['candidate_id'],
                    branch_name=branch['branch_name'], selection=branch['selection'],
                    original_branch_guard_smt=branch['guard_smt'],
                    original_contract_domain_smt=conjunction(result['failure_budget_smt'], branch['guard_smt']),
                    path_fault_context=faults.describe(branch['path_context_guard_smt']),
                    contract_domain='original whole branch; NOT reprojected under path_fault_context',
                    seed_sha256=branch['seed_sha256'],
                )
            gap = network['uncovered_guard_smt']
            devices[device] = dict(
                config_owner=device, on_path=device in path['path'],
                selection_context_ids=ids,
                branch_coverage_complete=gap is None,
                uncovered_fault_context=faults.describe(gap) if gap else None,
                fields={}, lines={},
            )
        for level in ('fields', 'lines'):
            for item in intersection[level]:
                devices[item['config_owner']][level][item['target']] = _target_view(
                    item, level, contexts, originals, domains)
        identity = dict(query=manifest['query'], path=path['path'],
                        branches=[b['candidate_id'] for b in path['branches']],
                        condition=path['condition_smt'])
        path_id = 'path-' + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:20]
        payload = dict(
            schema_name='path-configuration-contract', schema_version=1, path_id=path_id,
            path=path['path'], outcome=path['outcome'],
            fault_context=faults.describe(path['condition_smt']),
            forwarding_steps=[dict(device=b['router'], context_id=b['provenance_id'],
                                   selection=b['selection']) for b in path['branches']],
            selection_contexts=contexts, devices=devices,
            intersection_status=intersection['status'],
            branch_coverage_complete=intersection['branch_coverage_complete'],
            intersection_sha256=hashlib.sha256(raw).hexdigest(),
            semantics=manifest['semantics'],
            reachability_proved=False,
            route_attributes_semantics='reference observations; projection metadata lists released attribute bindings',
        )
        contract_file = f'{folder}/configuration_contracts.json'
        (output / contract_file).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
        manifest['paths'].append(dict(
            path_id=path_id, path=path['path'], outcome=path['outcome'],
            contract_file=contract_file, fault_context=payload['fault_context'],
            branch_coverage_complete=payload['branch_coverage_complete'],
        ))
    # Publish the consumable manifest last. No successful API is written on error.
    (output / 'configuration_contracts.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    return manifest
