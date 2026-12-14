"""Compare all Q2 branch and final contracts with the pre-alignment snapshot."""
from collections import Counter
import json
from pathlib import Path
import sys

RUN = Path(__file__).resolve().parent
sys.path.insert(0, str(RUN.parents[1]))
from utils.util_symbolic import SmtDocument, SmtSolver
from utils.util_smt import parse_smt2_sexpr, tokenize_smt2_sexpr, subspec_string_to_smt2_and

old = RUN.parent/'q2_encoded_fields_20261214/work'
new = RUN/'work'
doc = SmtDocument.parse((new/'smt_encoding.smt2').read_text())
solver = SmtSolver()
checks = []
for relative in ('3_branch_subspecs/branch_subspecs.json', '4_final_subspecs/final_subspecs.json'):
    before = json.loads((old/relative).read_text())
    after = json.loads((new/relative).read_text())
    assert before['status'] == after['status'] == 'PASS'
    if 'branches' in before:
        aa = {b['candidate_id']:b for b in before['branches']}
        bb = {b['candidate_id']:b for b in after['branches']}
        assert aa.keys() == bb.keys()
        groups = [(cid+':'+kind, aa[cid][kind], bb[cid][kind], key)
                  for cid in aa for kind,key in [('fields','config'), ('lines','line_group')]]
    else:
        groups = [(kind, before[kind], after[kind], 'target') for kind in ('fields','lines')]
    for scope, aa, bb, key in groups:
        aa = {x[key]:x for x in aa}
        bb = {x[key]:x for x in bb}
        assert aa.keys() == bb.keys()
        for target, item in aa.items():
            original, current = item['constraint'], bb[target]['constraint']
            if original != current:
                expr = parse_smt2_sexpr(tokenize_smt2_sexpr(subspec_string_to_smt2_and(original) or 'true'))
                assert solver.equivalent(doc, expr, current)[0], (scope, target)
            checks.append(dict(scope=scope, target=target, equivalence='PASS', text_identical=original==current))
stage3 = json.loads((new/'3_branch_subspecs/branch_subspecs.json').read_text())
methods = Counter(f['derivation'] for b in stage3['branches'] for f in b['fields'])
assert methods['symbolic-line-specialization'] > 0
result = dict(status='PASS', field_methods=dict(methods), checks=checks)
(RUN/'baseline_comparison.json').write_text(json.dumps(result,indent=2)+'\n')
print(len(checks), 'contracts equivalent;', dict(methods))
