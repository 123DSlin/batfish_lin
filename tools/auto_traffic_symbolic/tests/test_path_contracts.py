"""Semantic checks for fault/selection provenance in the path contract API."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from consistency.branch_loader import GuardVariable
from consistency.guard_encoder import GuardEncoder
from forwarding.contracts import FaultContexts, _target_view, write_contract_interface
from utils.util_symbolic import SmtDocument, SmtSolver
from utils.util_smt import parse_smt2_sexpr, tokenize_smt2_sexpr


def engine():
    encoder = GuardEncoder([
        GuardVariable('a_b', 'LINK', 'a', 'b', 'UP'),
        GuardVariable('b_c', 'LINK', 'b', 'c', 'DOWN'),
    ])
    doc = SmtDocument.parse('\n'.join(encoder.declarations()))
    solver = SmtSolver()
    return SimpleNamespace(encoder=encoder, document=doc, solver=solver,
                           sat=lambda expr: solver.satisfiable(doc, expr))


class FaultContextTest(unittest.TestCase):
    def test_correlated_failures_are_not_independent_and_down_polarity(self):
        e = engine()
        # Exactly one failed link. Both links vary, but they cannot fail together.
        guard = '(= |LINK-UP-a_b| |LINK-DOWN-b_c|)'
        result = FaultContexts(e).describe(guard)
        self.assertEqual(result['link_states']['variable'], ['a_b', 'b_c'])
        self.assertFalse(result['includes_no_failure'])
        self.assertTrue(e.solver.equivalent(e.document,
            parse_smt2_sexpr(tokenize_smt2_sexpr(guard)), result['condition_smt'])[0])
        forced = FaultContexts(e).describe('(and |LINK-UP-a_b| |LINK-DOWN-b_c|)')
        self.assertEqual(forced['link_states']['required_up'], ['a_b'])
        self.assertEqual(forced['link_states']['required_down'], ['b_c'])

    def test_impossible_context_rejected_and_no_failure_recognized(self):
        with self.assertRaisesRegex(ValueError, 'unsatisfiable'):
            FaultContexts(engine()).describe('false')
        self.assertTrue(FaultContexts(engine()).describe('true')['includes_no_failure'])

    def test_compact_fault_condition_removes_budget_implied_up_links(self):
        e = engine()
        e.budget = e.encoder.at_most_k_expression(1)
        guard = f'(and {e.budget} (not |LINK-UP-a_b|))'
        result = FaultContexts(e).describe(guard)
        # b-c is forced up by the budget but need not be displayed again.
        self.assertEqual(result['link_states']['required_up'], ['b_c'])
        display = result['display_condition']
        self.assertEqual(display['required_failed'], ['a_b'])
        self.assertEqual(display['required_up'], [])
        self.assertTrue(e.solver.equivalent(e.document,
            parse_smt2_sexpr(tokenize_smt2_sexpr(guard)), display['condition_smt'])[0])

    def test_correlated_context_is_not_replaced_by_necessary_literals(self):
        result = FaultContexts(engine()).describe('(= |LINK-UP-a_b| |LINK-DOWN-b_c|)')
        self.assertEqual(result['display_condition']['kind'], 'combined_condition')

    def test_new_int_to_bv_spelling_with_old_solver(self):
        doc = SmtDocument.parse('(declare-fun h () Int)')
        solver = SmtSolver()
        self.assertTrue(solver.satisfiable(doc,
            '(and (= h 257) (= ((_ int_to_bv 8) h) #x01))'))
        self.assertFalse(solver.satisfiable(doc,
            '(and (= h 257) (= ((_ int_to_bv 8) h) #x02))'))
        quoted = SmtDocument.parse('(declare-fun |(_ int_to_bv 8)| () Bool)')
        self.assertTrue(solver.satisfiable(quoted, '|(_ int_to_bv 8)|'))


class ContractInterfaceTest(unittest.TestCase):
    def setUp(self):
        self.command = {'source': {'command': 'set local-preference 100', 'line': 3}}
        self.original = dict(config='Config_b_h', constraint='(<= Config_b_h 10)',
                             source_command=self.command, projection={'released': ['value']})
        self.item = dict(target='Config_b_h', config_owner='b',
                         constraint='(<= Config_b_h 10)', unrestricted=False,
                         sources=[dict(provenance_id='p', router='a', candidate_id='a1',
                                       formula='(<= Config_b_h 10)', unrestricted=False,
                                       constraint_ids=['atom'])], constraint_provenance=[])
        self.context = {'p': dict(verification_device='a', candidate_id='a1')}
        self.originals = {'p': {'fields': [self.original], 'lines': []}}

    def test_cross_device_source_mapping_preserved_without_mutation(self):
        before = deepcopy(self.item)
        view = _target_view(self.item, 'fields', self.context, self.originals)
        self.assertEqual(view['config_owner'], 'b')
        self.assertEqual(view['contributions'][0]['context_id'], 'p')
        self.assertEqual(view['source_command'], self.command)
        self.assertEqual(view['availability'], 'constrained')
        self.assertEqual(self.item, before)
        self.item['sources'][0]['formula'] = 'true'
        with self.assertRaisesRegex(ValueError, 'formula mismatch'):
            _target_view(self.item, 'fields', self.context, self.originals)

    def test_non_editable_is_distinct_from_unrestricted(self):
        self.item.update(configs=[], constraint='true', unrestricted=True)
        self.item['sources'][0].update(formula='true', unrestricted=True, constraint_ids=[])
        self.original['constraint']='true'
        view = _target_view(self.item, 'fields', self.context, self.originals)
        self.assertEqual(view['availability'], 'not_editable')

    def test_interface_retains_off_path_gaps_and_scope_not_reprojection(self):
        e = engine()
        e.report = dict(scope={'k': 1}, branches=[dict(
            provenance_id='p', **self.originals['p'])])
        branch = dict(provenance_id='p', router='a', candidate_id='a1', branch_name='a',
                      selection={'selected_peer': None}, guard_smt='true',
                      path_context_guard_smt='true', seed_sha256='seed')
        result = dict(source='a', destination='1.1.1.1/32', final_node='a', vrf='default',
                      source_report_sha256='s3', source_stage4_sha256='s4',
                      symbolic_route_sha256='rib', association_complete=True, diagnostics=[],
                      failure_budget_smt=e.encoder.at_most_k_expression(1),
                      paths=[dict(path=['a'], outcome='DELIVERED', condition_smt='true',
                                  branches=[branch], network_device_contexts={
                                      'a': dict(branches=[branch], uncovered_guard_smt=None),
                                      'b': dict(branches=[], uncovered_guard_smt='true')})])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp); folder = out / 'path_001_a'; folder.mkdir()
            (folder / 'intersection.json').write_text(json.dumps(dict(
                status='PASS', path=['a'], path_guard_smt='true', source_stage3_sha256='s3',
                source_stage4_sha256='s4', fields=[self.item], lines=[],
                branch_coverage_complete=False)))
            manifest = write_contract_interface(e, result, out)
            payload = json.loads((out / manifest['paths'][0]['contract_file']).read_text())
            self.assertFalse(payload['branch_coverage_complete'])
            self.assertFalse(payload['devices']['b']['on_path'])
            self.assertIsNotNone(payload['devices']['b']['uncovered_fault_context'])
            self.assertIn('Config_b_h', payload['devices']['b']['fields'])
            self.assertEqual(payload['devices']['a']['fields'], {})
            self.assertIn('NOT reprojected', payload['selection_contexts']['p']['contract_domain'])
            self.assertFalse(payload['reachability_proved'])
            data = json.loads((folder / 'intersection.json').read_text())
            data['path'] = ['other-device']
            (folder / 'intersection.json').write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'node sequence mismatch'):
                write_contract_interface(e, result, out)
            data['path'] = ['a']
            (folder / 'intersection.json').write_text(json.dumps(data))
            # A stale intersection cannot yield a new manifest.
            data = json.loads((folder / 'intersection.json').read_text())
            data['source_stage3_sha256'] = 'stale'
            (folder / 'intersection.json').write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'Stale'):
                write_contract_interface(e, result, out)


if __name__ == '__main__':
    unittest.main()
