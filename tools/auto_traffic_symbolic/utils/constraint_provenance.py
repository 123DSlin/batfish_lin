"""Structural derivation lineage. Never invokes a solver or infers causes by value."""
from utils.util_smt import (subspec_string_to_list, subspec_string_to_smt2_and,
                            parse_smt2_sexpr, tokenize_smt2_sexpr, serialize_smt2_sexpr)


def expression(text):
    return parse_smt2_sexpr(tokenize_smt2_sexpr(subspec_string_to_smt2_and(text)))


def integer(value):
    try:
        if isinstance(value, str):
            return int(value)
        if len(value) == 2 and value[0] == '-':
            return -int(value[1])
    except (TypeError, ValueError):
        pass
    return None


def identity(formula, declarations):
    ast = expression(formula)
    if isinstance(ast, list) and len(ast) == 3 and ast[0] in ('<', '<=', '>', '>='):
        op, symbol, value = ast
        if integer(symbol) is not None and isinstance(value, str):
            symbol, value = value, symbol
            op = {'<': '>', '<=': '>=', '>': '<', '>=': '<='}[op]
        number = integer(value)
        if isinstance(symbol, str) and declarations.get(symbol) == 'Int' and number is not None:
            if op == '<': op, number = '<=', number - 1
            if op == '>': op, number = '>=', number + 1
            return ('integer_bound', op, symbol, number)
    return ('expression', serialize_smt2_sexpr(ast))


def atom_provenance(document, level, target, constraint, sources, identifiers):
    inputs = []
    for source in sources:
        atoms = [] if source.unrestricted else subspec_string_to_list(source.formula)
        if len(atoms) != len(source.constraint_ids):
            raise ValueError('Source atom/identifier count mismatch')
        inputs.extend((source, cid, formula) for cid, formula in zip(source.constraint_ids, atoms))
    atoms = [] if constraint == 'true' else subspec_string_to_list(constraint)
    if len(atoms) != len(identifiers):
        raise ValueError('Result atom/identifier count mismatch')
    records = []
    for cid, formula in zip(identifiers, atoms):
        key = identity(formula, document.declarations)
        matched = [entry for entry in inputs if identity(entry[2], document.declarations) == key]
        mode = ('integer_bound_normalization' if key[0] == 'integer_bound' else 'expression_identity') if matched else 'conjunction_input_lineage'
        # A generic solver simplification does not emit a derivation proof.
        # Preserve its complete input lineage without claiming per-atom causality.
        selected = matched or inputs
        grouped = {}
        for source, source_id, source_formula in selected:
            row = grouped.setdefault(source.provenance_id, dict(
                provenance_id=source.provenance_id, branch_name=source.branch_name,
                router=source.router, candidate_id=source.candidate_id,
                source_constraint_ids=[], source_formulas=[]))
            row['source_constraint_ids'].append(source_id)
            row['source_formulas'].append(source_formula)
        rows = list(grouped.values())
        records.append(dict(constraint_id=cid, level=level, target=target, formula=formula,
            sources=[{k: row[k] for k in ('provenance_id', 'branch_name', 'source_constraint_ids')} for row in rows],
            derivation=dict(operation=mode, input_sources=rows,
                            attribution_scope='matched_atoms' if matched else 'whole_target_conjunction',
                            extra_solver_queries=0,
                            semantics='recorded transformation inputs; not necessary causes or a minimal support proof')))
    return tuple(records)
