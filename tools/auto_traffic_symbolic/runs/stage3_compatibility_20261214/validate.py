"""Exercise Stage3's serial API, parallel CLI, report readers, and Stage4 consumer."""
import importlib
import json
from pathlib import Path
import subprocess
import shutil
import sys

RUN = Path(__file__).resolve().parent
PROJECT = RUN.parents[1]
sys.path.insert(0, str(PROJECT))
from utils.util_symbolic import SmtDocument, SmtSolver
from utils.util_smt import parse_smt2_sexpr, tokenize_smt2_sexpr, subspec_string_to_smt2_and
from utils.util_file import load_field_level_subspecs_from_file, load_line_level_subspecs_from_file

stage3 = importlib.import_module('3_branch_simplifier')
stage4 = importlib.import_module('4_branch_intersection')
work = RUN/'work'
if not work.exists():
    source = PROJECT/'runs/q2_github_fields_20261214/work'
    work.mkdir()
    for p in source.iterdir():
        if p.is_file() and (p.name.startswith('0_') or p.name in ('smt_encoding.smt2', 'symbolic_route.json')):
            shutil.copy2(p, work/p.name)
    for name in ('configs', '1_sliced_device_smt_encoding', '2_consistency_check'):
        shutil.copytree(source/name,work/name)
serial = stage3.SymbolicSubspecifier(work, timeout_seconds=180).run(output_directory=RUN/'serial', max_workers=1)
assert serial.status == 'PASS'
print('serial API PASS', flush=True)
with (RUN/'parallel_cli.log').open('w') as log:
    subprocess.run([sys.executable, str(PROJECT/'3_branch_simplifier.py'), str(work), '--workers', '4', '--timeout', '180'],
                   stdout=log, stderr=subprocess.STDOUT, check=True)
print('parallel CLI PASS', flush=True)
baseline = json.loads((PROJECT/'runs/q2_github_fields_20261214/work/3_branch_subspecs/branch_subspecs.json').read_text())
parallel = json.loads((work/'3_branch_subspecs/branch_subspecs.json').read_text())
serial_json = json.loads((RUN/'serial/branch_subspecs.json').read_text())
doc = SmtDocument.parse((work/'smt_encoding.smt2').read_text())
solver = SmtSolver()
checked = 0
for other in (serial_json, baseline):
    assert other['schema_name'] == parallel['schema_name'] and other['schema_version'] == parallel['schema_version']
    aa = {b['candidate_id']:b for b in parallel['branches']}
    bb = {b['candidate_id']:b for b in other['branches']}
    assert aa.keys() == bb.keys()
    for cid, branch in aa.items():
        for kind,key in [('fields','config'), ('lines','line_group')]:
            before = {i[key]:i for i in bb[cid][kind]}
            after = {i[key]:i for i in branch[kind]}
            assert before.keys() == after.keys()
            for name,item in after.items():
                original = before[name]
                assert item.get('released_configs',item.get('configs')) == original.get('released_configs',original.get('configs'))
                if item['constraint'] != original['constraint']:
                    expr = parse_smt2_sexpr(tokenize_smt2_sexpr(subspec_string_to_smt2_and(original['constraint']) or 'true'))
                    assert solver.equivalent(doc,expr,item['constraint'])[0]
                assert item['projection']['equivalence_check'] == 'UNSAT'
                checked += 1
for router in {b['router'] for b in parallel['branches']}:
    load_field_level_subspecs_from_file(work/'3_branch_subspecs'/router/'field_level_subspecs.txt')
    load_line_level_subspecs_from_file(work/'3_branch_subspecs'/router/'line_level_subspecs.txt')
final = stage4.SymbolicIntersection(work,timeout_seconds=180).run()
assert final.status == 'PASS'
old_final = json.loads((PROJECT/'runs/q2_github_fields_20261214/work/4_final_subspecs/final_subspecs.json').read_text())
final_checks = 0
for kind in ('fields','lines'):
    current = {item.target:item.constraint for item in getattr(final,kind)}
    original = {item['target']:item['constraint'] for item in old_final[kind]}
    assert current.keys() == original.keys()
    for target,constraint in current.items():
        expr = parse_smt2_sexpr(tokenize_smt2_sexpr(subspec_string_to_smt2_and(original[target]) or 'true'))
        assert solver.equivalent(doc,expr,constraint)[0],target
        final_checks += 1
result = dict(status='PASS', branch_count=len(parallel['branches']), equivalent_contract_comparisons=checked,
              serial_api='PASS',parallel_cli='PASS',report_readers='PASS',stage4_consumer='PASS',
              final_contract_equivalences=final_checks,
              final_fields=len(final.fields),final_lines=len(final.lines))
(RUN/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2),flush=True)
