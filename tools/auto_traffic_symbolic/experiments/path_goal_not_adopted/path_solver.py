"""Re-solve configuration contracts against a forwarding-path property.

Uses full network equations, with no branch seed or peer snapshot bindings.
The baseline path guard is a frozen failure-domain condition, not an editable
route-selection constraint. Semantics match the existing forall-F/exists-state
projection, with only one field/line target released at a time.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from importlib import import_module
import ipaddress
import json
from pathlib import Path
import re

from consistency.branch_loader import SymbolicRib
from consistency.guard_encoder import GuardEncoder
from utils.util_symbolic import SmtDocument, SmtSolver, SubspecificationError
from utils.util_smt import serialize_smt2_sexpr, parse_smt2_sexpr, tokenize_smt2_sexpr, subspec_string_to_smt2_and
from utils.util_file import save_field_level_subspecs, save_line_level_subspecs
from forwarding.output import safe_name

stage3 = import_module('3_branch_simplifier')


def build_path_seed(work, path, k):
    work=Path(work)
    rib=SymbolicRib.from_work_directory(work)
    encoder=GuardEncoder(rib.guard_variables)
    doc=SmtDocument.parse((work/'smt_encoding.smt2').read_text())
    # Remove only the exported counterexample query, not network semantics.
    property_vars=(work/'0_properties_variables.txt').read_text().splitlines()
    removed=[]; assertions=[]
    for expression in doc.assertions:
        text=serialize_smt2_sexpr(expression)
        if (isinstance(expression,list) and expression and expression[0]=='not'
                and any(symbol in text for symbol in property_vars)):
            removed.append(expression)
        else: assertions.append(text)
    if len(removed)!=1:
        raise ValueError(f'Expected one property counterexample assertion, found {len(removed)}')
    if path['outcome']!='DELIVERED':
        raise ValueError('Only delivered, simple IP path goals are currently supported')
    if len(set(path['path']))!=len(path['path']):
        raise ValueError('Looping path is not a delivered path goal')
    selected={edge['source']:edge['interface'] for edge in path['edges']}
    terminal=rib.entry_index[path['branches'][-1]['candidate_id']]
    if terminal.protocol not in {'CONNECTED','LOCAL'}:
        raise ValueError('Final delivery interface is not proved by a local route')
    selected[path['path'][-1]]=terminal.attributes['nextHopInterface']
    predicates=[]
    for router in path['path']:
        prefix=f'|0_DATA-FORWARDING_{router}_'
        symbols=[name for name in doc.declarations if name.startswith(prefix)]
        wanted=prefix+selected[router]+'|'
        if wanted not in symbols:
            raise ValueError(f'Missing real data-forwarding symbol: {wanted}')
        predicates.extend(symbol if symbol==wanted else f'(not {symbol})' for symbol in symbols)
    # Global model retains every device's import/export, best-route, forwarding,
    # protocol, failure, and configuration equations. No RouteBinder snapshots.
    pieces=[*doc.declaration_forms,*doc.definition_forms,*encoder.declarations(),
            *[f'(assert {x})' for x in assertions],
            *[f'(assert {x})' for x in encoder.bridge_expressions(doc.declarations)],
            f'(assert (! {path["condition_smt"]} :named path_selection_guard))',
            f'(assert (! {encoder.at_most_k_expression(k)} :named path_at_most_{k}_failures))',
            f'(assert (! (and {" ".join(predicates)}) :named path_forwarding_property))']
    return '\n'.join(pieces)+'\n', predicates


class PathGoalSolver:
    def __init__(self, work, *, k, timeout=60, workers=4):
        self.work=Path(work).resolve();self.k=k;self.timeout=timeout;self.workers=workers

    def solve(self, path_result, output):
        output=Path(output);output.mkdir(parents=True,exist_ok=True)
        all_results=[]
        for number,path in enumerate(path_result['paths'],1):
            folder=output/(f'path_{number:03d}_'+'_'.join(safe_name(x) for x in path['path']))
            folder.mkdir(exist_ok=True)
            seed,predicates=build_path_seed(self.work,path,self.k)
            (folder/'seed.smt2').write_text(seed+'(check-sat)\n')
            doc=stage3._SmtDocument.parse(seed)
            # Fail early on an empty frozen failure domain.
            domain_doc=SmtDocument.parse('\n'.join(GuardEncoder(SymbolicRib.from_work_directory(self.work).guard_variables).declarations()))
            if not SmtSolver(timeout_seconds=self.timeout).satisfiable(domain_doc,path['condition_smt']):
                raise ValueError('Empty baseline path domain')
            targets=[('field',name,pins) for name,pins in stage3._field_targets(doc.config_pins)]
            targets += [('line',name,pins) for name,pins in stage3._group_config_pins(doc.config_pins)]
            print('PATH',path['path'],'targets',len(targets),flush=True)
            results=[];errors=[]
            def solve_target(item):
                level,name,pins=item
                engine=stage3.SymbolicSubspecifier(self.work,timeout_seconds=self.timeout)
                constraint,method,seconds,audit=engine._project(doc,pins,device=name.split('_')[1],
                    destination=path_result['destination'],identifier=name,level=level,is_pair=len(pins)==2)
                problem=doc.quantified_projection(pins,path_result['destination'])
                if not engine._is_exact_projection(doc,problem,constraint):
                    raise SubspecificationError('Final path contract equivalence was not established')
                audit['path_equivalence_check']='UNSAT'
                # Also reject an allowed configuration admitting a different
                # forwarding state, rather than relying on model uniqueness.
                target_indices={pin.assertion_index for pin in pins}
                goal=next(expr for expr,label in zip(doc.assertions,doc.assertion_names)
                          if label=='path_forwarding_property')
                body=[expr for i,(expr,label) in enumerate(zip(doc.assertions,doc.assertion_names))
                      if i not in target_indices and label!='path_forwarding_property']
                dst=stage3._destination_symbol(doc.declarations)
                network=ipaddress.ip_network(path_result['destination'],strict=False)
                if network.num_addresses!=1:
                    raise ValueError('Non-host path counterexample check not implemented')
                body += [['=',dst,['_',f'bv{int(network.network_address)}',str(network.max_prefixlen)]],
                         ['not',goal],parse_smt2_sexpr(tokenize_smt2_sexpr(
                             subspec_string_to_smt2_and(constraint) or 'true'))]
                bad=['and',*body]
                if engine.solver.satisfiable(doc,serialize_smt2_sexpr(bad)):
                    raise SubspecificationError('Allowed configuration admits a different forwarding path')
                audit['path_counterexample_check']='UNSAT'
                pin_expr=['and',parse_smt2_sexpr(tokenize_smt2_sexpr(
                    subspec_string_to_smt2_and(constraint) or 'true')),
                    *[['=',pin.name,parse_smt2_sexpr(tokenize_smt2_sexpr(pin.original_value))] for pin in pins]]
                if not engine.solver.satisfiable(doc,serialize_smt2_sexpr(pin_expr)):
                    raise SubspecificationError('Original configuration is excluded by path contract')
                audit['original_configuration_check']='SAT'

                # Save the actual released-target projection problem for audit.
                query=doc.query(f'(assert {serialize_smt2_sexpr(problem.expression)})','(check-sat)')
                query_file=hashlib.sha256((level+name).encode()).hexdigest()[:16]+'.smt2'
                queries=folder/'target_queries';queries.mkdir(exist_ok=True)
                (queries/query_file).write_text(query)
                return dict(level=level,target=name,owner=name.split('_')[1],configs=[p.name for p in pins],
                    constraint=constraint,unrestricted=constraint=='true',original_values={p.name:p.original_value for p in pins},method=method,seconds=seconds,
                    projection=audit,query='target_queries/'+query_file)
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                pending={pool.submit(solve_target,item):item for item in targets}
                for future in as_completed(pending):
                    item=pending[future]
                    try:
                        value=future.result();results.append(value)
                        print(' OK',item[0],item[1],round(value['seconds'],2),flush=True)
                    except Exception as error:
                        errors.append(dict(level=item[0],target=item[1],error=str(error)))
                        print(' ERROR',item[1],str(error),flush=True)
            results.sort(key=lambda x:(x['owner'],x['level'],x['target']))
            status='PASS' if not errors else 'FAIL'
            metadata=dict(path=path['path'],baseline_guard=path['condition_smt'],k=self.k,
                semantics='forall baseline-path failures, exists recomputed full-network state satisfying exact forwarding path',
                branch_snapshots_bound=False,path_predicates=predicates,results=results,errors=errors,status=status)
            (folder/'path.json').write_text(json.dumps(metadata,indent=2)+'\n')
            owners=sorted(set(json.loads((self.work/'3_branch_subspecs/branch_subspecs.json').read_text())['scope']['routers']))
            for owner in owners:
                directory=folder/owner;directory.mkdir(exist_ok=True)
                (directory/'seed.smt2').write_text(seed+'(check-sat)\n')
                mine=[x for x in results if x['owner']==owner]
                (directory/'subspecs.json').write_text(json.dumps(dict(device=owner,status=status,
                    path=path['path'],results=mine,errors=[x for x in errors if x['target'].split('_')[1]==owner]),indent=2)+'\n')
                save_field_level_subspecs(directory/'field_level_subspecs.txt',
                    {x['target']:{'empty' if x['unrestricted'] else x['constraint']} for x in mine if x['level']=='field'})
                save_line_level_subspecs(directory/'line_level_subspecs.txt',
                    {x['target']:{'empty' if x['unrestricted'] else x['constraint']} for x in mine if x['level']=='line'})
            all_results.append(dict(path=path['path'],folder=folder.name,status=status,errors=errors))
            (output/'index.json').write_text(json.dumps(dict(k=self.k,paths=all_results,
                status='PASS' if all(x['status']=='PASS' for x in all_results) else 'FAIL'),indent=2)+'\n')
        return all(x['status']=='PASS' for x in all_results)
