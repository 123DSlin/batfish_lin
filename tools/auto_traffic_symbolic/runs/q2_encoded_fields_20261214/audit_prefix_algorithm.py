"""Check cover completeness against full seeds, not just reported projections."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib
import ipaddress
import json
from pathlib import Path
import sys

RUN = Path(__file__).resolve().parent
sys.path.insert(0, str(RUN.parents[1]))
from utils.util_symbolic import SmtSolver, SmtDocument
from utils.util_smt import serialize_smt2_sexpr, subspec_string_to_smt2_and, parse_smt2_sexpr, tokenize_smt2_sexpr
module = importlib.import_module('3_branch_simplifier')
work = RUN/'work'
report = json.loads((work/'3_branch_subspecs/branch_subspecs.json').read_text())
seeds = {hashlib.sha256(p.read_bytes()).hexdigest():p for p in (work/'2_consistency_check/seeds').rglob('*.smt2')}
jobs = [(branch, field) for branch in report['branches'] for field in branch['fields'] if field['config'].endswith('__ip')]

def audit(job):
    branch, field = job
    doc = module._SmtDocument.parse(seeds[branch['seed_sha256']].read_text())
    pins = next(pins for name,pins in module._field_targets(doc.config_pins) if name == field['config'])
    problem = doc.quantified_projection(pins, branch['destination'])
    assert len(pins) == 2 and not problem.released_route_attribute_bindings
    base = field['config'][:-4]
    cover = f'(= (bvand #x05050505 {base}__mask) (bvand {base}__ip {base}__mask))'
    solver = SmtSolver(timeout_seconds=30)
    # A SAT result would be a covering pair excluded by the COMPLETE seed projection.
    query = doc.query(f'(assert {cover})', f'(assert (not {serialize_smt2_sexpr(problem.expression)}))',
                      '(check-sat-using (then simplify qe-light qe smt))')
    result = solver._invoke(query)
    assert result.returncode == 0 and not result.stderr.strip(), result.stderr
    answer = result.stdout.strip()
    assert answer == 'unsat', (branch['branch_name'], field['config'], answer)
    exact, _ = solver.equivalent(doc, problem.expression, field['constraint'])
    assert exact, (branch['branch_name'], field['config'], 'reported result differs from full projection')
    print(branch['branch_name'], field['config'], 'all covering pairs admitted; exact projection verified', flush=True)
    return dict(branch=branch['branch_name'], field=field['config'],
                covering_pair_counterexample=answer, report_equivalence='UNSAT')

with ThreadPoolExecutor(max_workers=4) as pool:
    checks = list(pool.map(audit, jobs))

final = json.loads((work/'4_final_subspecs/final_subspecs.json').read_text())
witnesses = []
for owner in ('x', 's'):
    item = next(x for x in final['fields'] if x['config_owner']==owner and x['target'].endswith('__ip'))
    base = item['target'][:-4]
    doc = SmtDocument.parse(f'(declare-fun {base}__ip () (_ BitVec 32)) (declare-fun {base}__mask () (_ BitVec 32))')
    cover = f'(= (bvand #x05050505 {base}__mask) (bvand {base}__ip {base}__mask))'
    solver = SmtSolver()
    assert solver.equivalent(doc,parse_smt2_sexpr(tokenize_smt2_sexpr(cover)),item['constraint'])[0]
    for length in range(33):
        network=ipaddress.ip_network(f'5.5.5.5/{length}',strict=False)
        values=f' AND (= {base}__ip #x{int(network.network_address):08x}) AND (= {base}__mask #x{int(network.netmask):08x})'
        assert solver.satisfiable(doc,item['constraint']+values)
        witnesses.append(dict(owner=owner, prefix=str(network), result='SAT'))

result=dict(status='PASS', semantics='encoded IP/mask pair; other configuration pinned; full branch scenarios',
            full_seed_checks=checks, final_cover_equivalence={'x':'UNSAT','s':'UNSAT'}, canonical_cover_witnesses=witnesses)
(RUN/'prefix_algorithm_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print('PASS:',len(checks),'full-seed checks;',len(witnesses),'canonical cover witnesses',flush=True)
