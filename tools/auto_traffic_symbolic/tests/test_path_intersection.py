"""Check path-scoped reuse of the original Stage-4 intersection kernel."""
import hashlib
import json
from copy import deepcopy
from importlib import import_module
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from utils.util_symbolic import SmtSolver,SmtDocument
from utils.util_smt import parse_smt2_sexpr,tokenize_smt2_sexpr
from forwarding.path_intersection import (
    intersect_path_level, intersect_forwarding_branches, write_forwarding_device_subspecs,
    append_off_path_empty,
)
stage4=import_module('4_branch_intersection')

class PathIntersectionTest(unittest.TestCase):
    def test_append_only_absent_editable_empty_after_all_off_path_contributions(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work/'0_hostnames.txt').write_text('a\nb\nc\n')
            (work/'2_consistency_check').mkdir()
            branches = []
            for router in ('b', 'c'):
                symbols = ['Config_b_keep', 'Config_b_free', 'Config_b_blocked']
                raw = ('\n'.join(f'(declare-fun {s} () Int)\n(assert (= {s} 2))' for s in symbols)).encode()
                (work/'2_consistency_check'/f'{router}.smt2').write_bytes(raw)
                fields = [dict(config=s, released_configs=[s],
                    constraint='(<= Config_b_blocked 3)' if s.endswith('blocked') and router == 'c' else 'true',
                    unrestricted=not (s.endswith('blocked') and router == 'c'),
                    constraint_ids=['limit'] if s.endswith('blocked') and router == 'c' else [])
                    for s in symbols]
                branches.append(dict(router=router, candidate_id=router, provenance_id=router,
                    branch_name=router, selection_guard_smt='true', seed_file=f'{router}.smt2',
                    seed_sha256=hashlib.sha256(raw).hexdigest(), fields=fields,
                    lines=[dict(line_group='Config_b_fixed', configs=[], constraint='true',
                                unrestricted=True, constraint_ids=[], projection=dict(
                                    granularity='source-commands', source_fields=[],
                                    source={'command': 'match community FIXED'}))]))
            original = dict(target='Config_b_keep', configs=['Config_b_keep'], constraint='(<= Config_b_keep 1)',
                            source_branch_count=1)
            payload = dict(path=['a'], branch_count=1, fields=[deepcopy(original)], lines=[], source_branches=[])
            used = append_off_path_empty(stage4.SymbolicIntersection(work), payload, branches)
            self.assertEqual(payload['fields'][0], original)
            self.assertEqual([x['target'] for x in payload['fields']], ['Config_b_keep', 'Config_b_free'])
            self.assertEqual(payload['fields'][1]['constraint'], 'true')
            self.assertEqual(payload['fields'][1]['origin'], 'supplemental_off_path_empty')
            self.assertEqual(used, {'b', 'c'})
            self.assertEqual(payload['lines'], [])  # not_editable is never appended
            unchanged = deepcopy(payload['fields'])
            append_off_path_empty(stage4.SymbolicIntersection(work), payload, branches)
            self.assertEqual(payload['fields'], unchanged)  # no duplicates or replacements
            self.assertEqual(payload['supplemental_empty_counts'], {'fields': 0, 'lines': 0})

    def test_forwarding_sources_only_keep_off_path_configuration_owners(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work/'0_hostnames.txt').write_text('a\nb\nc\n')
            seeds = work/'2_consistency_check'; seeds.mkdir()
            branches = []
            # a's on-path branch constrains b's config. c's off-path branch
            # tightens the same config and introduces a separate c-only target.
            for router, limit in [('a', 10), ('c', 3)]:
                raw = b'(declare-fun Config_b_value () Int)\n(declare-fun Config_c_value () Int)\n(assert (= Config_b_value 2))\n(assert (= Config_c_value 2))\n'
                (seeds/(router+'.smt2')).write_bytes(raw)
                fields = [dict(config='Config_b_value', released_configs=['Config_b_value'],
                               constraint=f'(<= Config_b_value {limit})', unrestricted=False,
                               constraint_ids=[router])]
                if router == 'c':
                    fields.append(dict(config='Config_c_value', released_configs=['Config_c_value'],
                                       constraint='(<= Config_c_value 3)', unrestricted=False,
                                       constraint_ids=['c-only']))
                branches.append(dict(router=router, candidate_id=router, provenance_id=router,
                    branch_name=router, selection_guard_smt='true', seed_file=router+'.smt2',
                    seed_sha256=hashlib.sha256(raw).hexdigest(), fields=fields,
                    lines=[dict(line_group='Config_b_policy', configs=['Config_b_value'],
                                constraint=f'(<= Config_b_value {limit})', unrestricted=False,
                                constraint_ids=[router])]))
            engine = stage4.SymbolicIntersection(work)
            path = dict(path=['a'], branches=[branches[0]], condition_smt='true', outcome='DELIVERED')
            result = intersect_forwarding_branches(engine, path,
                {(b['router'], b['candidate_id']): b for b in branches},
                dict(source_report_sha256='s3', source_stage4_sha256='s4'))
            self.assertEqual(result['branch_count'], 1)
            self.assertEqual([b['router'] for b in result['source_branches']], ['a'])
            doc = SmtDocument.parse('(declare-fun Config_b_value () Int)')
            expected = parse_smt2_sexpr(tokenize_smt2_sexpr('(<= Config_b_value 10)'))
            for level in ('fields', 'lines'):
                self.assertEqual(len(result[level]), 1)
                item = result[level][0]
                self.assertEqual(item['config_owner'], 'b')
                self.assertEqual([s['router'] for s in item['sources']], ['a'])
                self.assertTrue(SmtSolver().equivalent(doc, expected, item['constraint'])[0])
            folder = work / '4_plus_forwarding' / 'path_001_a'
            files = write_forwarding_device_subspecs(result, folder)
            self.assertEqual([x['device'] for x in files], ['a', 'b'])
            owned = json.loads((folder/'b/forwarding_subspecs.json').read_text())
            self.assertFalse(owned['on_path'])
            self.assertEqual(owned['fields'], result['fields'])
            self.assertEqual(owned['lines'], result['lines'])
            for ref in files:
                for key in ('subspecs', 'fields', 'lines'):
                    self.assertTrue((folder/ref[key]).is_file())
            self.assertIn('Config_b_value', (folder/'b/field_level_subspecs.txt').read_text())
            self.assertIn('Config_b_policy', (folder/'b/line_level_subspecs.txt').read_text())
            for name in ('field_level_subspecs.txt', 'line_level_subspecs.txt'):
                content = (folder/'b'/name).read_text()
                self.assertIn('Branch: a / a', content)
                self.assertIn('Provenance ID: a', content)
                self.assertIn('Original branch formula: (<= Config_b_value 10)', content)
                self.assertIn('Constraint provenance:', content)
                self.assertNotIn('Branch: c / c', content)
            self.assertEqual([b['router'] for b in owned['source_branches']], ['a'])
            self.assertFalse((folder/'c').exists())
            empty = json.loads((folder/'a/forwarding_subspecs.json').read_text())
            self.assertEqual(empty['fields'], [])

    def test_source_line_without_editable_arguments_is_metadata_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp);(work/'0_hostnames.txt').write_text('a\nb\n')
            seeds=work/'2_consistency_check';seeds.mkdir()
            raw=b'(declare-fun Config_b_h () Int)\n(assert (= Config_b_h 2))\n'
            (seeds/'seed.smt2').write_bytes(raw)
            item=dict(line_group='Config_b_policy',configs=[],constraint='true',
                unrestricted=True,constraint_ids=[],projection=dict(granularity='source-commands',
                source_fields=[],source={'command':'match community FIXED'}))
            branch=dict(router='a',candidate_id='a1',provenance_id='p',branch_name='a1',
                seed_file='seed.smt2',seed_sha256=hashlib.sha256(raw).hexdigest(),lines=[item])
            result=intersect_path_level(stage4.SymbolicIntersection(work),{'branches':[branch]},'line')
            self.assertEqual(result[0].config_owner,'b')
            self.assertEqual(result[0].configs,())
            self.assertEqual(result[0].sources[0].router,'a')
            item['constraint']='false'
            with self.assertRaisesRegex(ValueError,'empty configuration target'):
                intersect_path_level(stage4.SymbolicIntersection(work),{'branches':[branch]},'line')

    def test_only_selected_branches_intersect_and_group_by_config_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp);(work/'0_hostnames.txt').write_text('a\nb\nc\n')
            seeds=work/'2_consistency_check';seeds.mkdir()
            branches=[]
            for router,limit in [('a',10),('c',3),('b',2)]:
                raw=b'(declare-fun Config_b_value () Int)\n(assert (= Config_b_value 2))\n'
                (seeds/(router+'.smt2')).write_bytes(raw)
                branches.append(dict(router=router,candidate_id=router,provenance_id=router,
                    branch_name=router,seed_file=router+'.smt2',seed_sha256=hashlib.sha256(raw).hexdigest(),
                    fields=[dict(config='Config_b_value',released_configs=['Config_b_value'],
                        constraint=f'(<= Config_b_value {limit})',unrestricted=False,constraint_ids=[router])],lines=[]))
            engine=stage4.SymbolicIntersection(work)
            selected=engine._intersect_level({'branches':branches[:2]},'field')
            all_branches=engine._intersect_level({'branches':branches},'field')
            self.assertEqual(selected[0].config_owner,'b')
            self.assertEqual({x.candidate_id for x in selected[0].sources},{'a','c'})
            doc=SmtDocument.parse('(declare-fun Config_b_value () Int)')
            expected=parse_smt2_sexpr(tokenize_smt2_sexpr('(<= Config_b_value 3)'))
            self.assertTrue(SmtSolver().equivalent(doc,expected,selected[0].constraint)[0])
            self.assertNotEqual(selected[0].constraint,all_branches[0].constraint)

if __name__=='__main__':unittest.main()
