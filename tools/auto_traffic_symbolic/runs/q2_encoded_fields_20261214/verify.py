"""Audit Q2 encoded-field generation, cover witnesses, and the prepared viewer."""
import hashlib
import json
from pathlib import Path
import re
import sys

RUN = Path(__file__).resolve().parent
sys.path.insert(0, str(RUN.parents[1]))
from utils.util_symbolic import SmtDocument, SmtSolver

WORK = RUN/'work'
STUDY = RUN/'study'
solver = SmtSolver()
stage3 = json.loads((WORK/'3_branch_subspecs/branch_subspecs.json').read_text())
stage4 = json.loads((WORK/'4_final_subspecs/final_subspecs.json').read_text())
assert stage3['status'] == stage4['status'] == 'PASS'
assert stage4['source_sha256'] == hashlib.sha256((WORK/'3_branch_subspecs/branch_subspecs.json').read_bytes()).hexdigest()
projections = 0
for branch in stage3['branches']:
    for item in branch['fields'] + branch['lines']:
        projection = item['projection']
        assert projection.get('granularity') != 'source-commands'
        assert projection['equivalence_check'] == 'UNSAT'
        projections += 1

checks = []
def check_ip(items, label, key):
    item = next(x for x in items if x.get(key, '').startswith('Config_x_RouteFilterList_TARGET') and x[key].endswith('__ip'))
    formula = item['constraint']
    names = set(re.findall(r'Config_[A-Za-z0-9_]+', formula))
    assert all(n.endswith(('__ip', '__mask')) for n in names)
    doc = SmtDocument.parse('\n'.join(f'(declare-fun {n} () (_ BitVec 32))' for n in names))
    prefix = item[key][:-4]
    for cidr, ip, mask, expected in [('5.5.5.5/32', '#x05050505', '#xffffffff', True),
                                    ('5.5.5.0/24', '#x05050500', '#xffffff00', True),
                                    ('6.6.6.0/24', '#x06060600', '#xffffff00', False)]:
        actual = solver.satisfiable(doc, formula + f' AND (= {prefix}__ip {ip}) AND (= {prefix}__mask {mask})')
        assert actual == expected, (label, cidr, actual)
        checks.append(dict(scope=label, candidate=cidr, result='SAT' if actual else 'UNSAT'))

check_ip(stage4['fields'], 'Stage4', 'target')
for root in ('stage4_plus', '4_plus_forwarding'):
    filename = 'intersection.json' if root == 'stage4_plus' else 'forwarding_subspecs.json'
    for path in sorted((WORK/root).glob('path_*')):
        payload = json.loads((path/filename).read_text())
        assert payload['status'] == 'PASS'
        assert payload['source_stage3_sha256'] == stage4['source_sha256']
        check_ip(payload['fields'], root+'/'+path.name, 'target')

q = json.loads((STUDY/'questions/q2.json').read_text())
assert q['granularity'] == 'encoded-fields' and q['fieldCount'] == 29
for owner, rows in q['configs'].items():
    fields = q['devices'][owner]['fields']
    for row in rows:
        assert all(field in fields for field in row['fields'])
        assert re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', row['annotated']) == row['text']
paths = json.loads((STUDY/'q2_path_data.js').read_text().removeprefix('window.Q2_PATH_DATA=').strip().removesuffix(';'))
for path in paths['paths']:
    for kind in ('fields', 'lines'):
        assert all(not item.get('english', '').strip() for item in path['key_subspecs'][kind].values())
result = dict(status='PASS', branches=len(stage3['branches']), verified_projections=projections,
              fields=stage4['field_count'], lines=stage4['line_count'], cover_checks=checks,
              path_failure_counts=[dict(path=p['path'], failures=len(p['failure_sets'])) for p in paths['paths']],
              input_smt_sha256=hashlib.sha256((WORK/'smt_encoding.smt2').read_bytes()).hexdigest())
(RUN/'validation.json').write_text(json.dumps(result, indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k != 'cover_checks'}, indent=2))
print('Cover checks:', len(checks), 'passed')
