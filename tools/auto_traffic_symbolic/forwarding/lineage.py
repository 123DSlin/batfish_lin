"""Join existing route, model, source-command and projection provenance."""
from copy import deepcopy

from utils.util_symbolic import collect_declared_symbols
from utils.util_smt import serialize_smt2_sexpr, subspec_string_to_list


def walk(node):
    if isinstance(node, list):
        yield node
        for child in node:
            yield from walk(child)


def command(item):
    projection = item.get('projection', {})
    return deepcopy(item.get('source_command') or {
        k: projection.get(k) for k in ('source', 'source_fields', 'compilation', 'limitations')})


def model_lineage(document, item, branch):
    """Record equations and comparisons referencing the existing dependency set.

    A comparison is model context, not proof that it uniquely generates a bound.
    Configuration references come from symbolic equations, never equal numbers.
    """
    projection = item.get('projection', {})
    configs = item.get('released_configs', item.get('configs', []))
    relevant = set(configs) | set(projection.get('dependent_route_attribute_symbols', []))
    direct = {}
    for assertion in document.assertions:
        for node in walk(assertion):
            if len(node) == 3 and node[0] == '=':
                for left, right in ((node[1], node[2]), (node[2], node[1])):
                    if isinstance(left, str) and left in document.declarations and not left.startswith('Config_'):
                        direct.setdefault(left, set()).update(
                            s for s in collect_declared_symbols(right, document.declarations) if s.startswith('Config_'))
    fields = {symbol: field for field in branch['fields']
              for symbol in field.get('released_configs', [])}
    pins = {pin.name: pin.original_value for pin in document.config_pins}
    records = []
    for index, assertion in enumerate(document.assertions):
        symbols = collect_declared_symbols(assertion, document.declarations)
        if not symbols & relevant:
            continue
        references = set(s for s in symbols if s.startswith('Config_'))
        for symbol in symbols:
            references.update(direct.get(symbol, ()))
        records.append(dict(assertion_index=index, assertion_name=document.assertion_names[index],
            expression=serialize_smt2_sexpr(assertion),
            route_attributes=sorted(s for s in symbols if not s.startswith('Config_')),
            configuration_references=[dict(symbol=s, original_value=pins.get(s),
                source_command=command(fields[s]) if s in fields else None) for s in sorted(references)],
            semantics='equation dependency or comparison context, not per-bound necessary cause'))
    return records


def attach_lineage(engine, payload, originals, contexts):
    """Only reads existing records and parsed seed assertions; no solver calls."""
    for level, target_key in (('fields', 'config'), ('lines', 'line_group')):
        for item in payload[level]:
            nodes = {}
            for source in item['sources']:
                pid = source['provenance_id']
                branch = originals[pid]
                original = next(f for f in branch[level] if f[target_key] == item['target'])
                if original['constraint'] != source['formula']:
                    raise ValueError('Provenance source formula differs from Stage3')
                context = contexts[pid]
                document = engine._document_for(branch)
                projection = original.get('projection', {})
                targets = set(original.get('released_configs', original.get('configs', [])))
                released = set(projection.get('released_route_attribute_bindings', []))
                excluded = {p.assertion_index for p in document.config_pins if p.name in targets}
                projection_inputs = [dict(assertion_index=i, assertion_name=name,
                    role='branch_condition' if name and (name.endswith('_selection_guard') or '_at_most_' in name)
                    else 'model_or_fixed_observation') for i, name in enumerate(document.assertion_names)
                    if i not in excluded and name not in released]
                nodes[pid] = dict(
                    provenance_id=pid, branch_name=branch['branch_name'], router=branch['router'],
                    candidate_id=branch['candidate_id'], selection=deepcopy(context.get('selection')),
                    source_command=command(original), projection=deepcopy(original.get('projection', {})),
                    derivation_method=original.get('derivation'),
                    source_atoms=[dict(constraint_id=cid, formula=formula) for cid, formula in zip(
                        original['constraint_ids'],
                        subspec_string_to_list(original['constraint']))],
                    seed_file=branch['seed_file'], seed_sha256=branch['seed_sha256'],
                    projection_input_refs=projection_inputs,
                    fixed_configuration_inputs=[dict(symbol=p.name, value=p.original_value,
                                                     assertion_index=p.assertion_index)
                                                for p in document.config_pins if p.name not in targets],
                    model_context=model_lineage(document, original, branch))
            item['branch_lineage'] = nodes
            for atom in item['constraint_provenance']:
                atom['branch_lineage_refs'] = [s['provenance_id'] for s in atom['sources']]
                atom['expression_operator'] = (
                    atom['formula'].split()[0].lstrip('(') if atom['formula'].startswith('(') else 'boolean_symbol')
            item['provenance_policy'] = 'existing records and structural transformation lineage; no extra logical verification'
