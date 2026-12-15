"""SpecLens line-to-field specialization must preserve the full covering region."""
from importlib import import_module
import ipaddress
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from utils.util_symbolic import SmtSolver, SubspecificationError

m = import_module('3_branch_simplifier')
BASE = 'Config_x_RouteFilterList_PL__Line1__5_5_5_5'


class PrefixLineSpecializationTest(unittest.TestCase):
    def setUp(self):
        forms = ['(declare-fun |0_dst-ip| () (_ BitVec 32))']
        values = dict(ip=('#x05050505', '(_ BitVec 32)'), mask=('#xffffffff', '(_ BitVec 32)'),
                      length=('32', 'Int'), prefix_range_start=('32', 'Int'),
                      prefix_range_end=('32', 'Int'), action=('true', 'Bool'), enable=('true', 'Bool'))
        for suffix, (value, sort) in values.items():
            forms += [f'(declare-fun {BASE}__{suffix} () {sort})',
                      f'(assert (= {BASE}__{suffix} {value}))']
        self.match = f'(= (bvand |0_dst-ip| {BASE}__mask) (bvand {BASE}__ip {BASE}__mask))'
        forms += ['(assert (! true :named branch_x_selection_guard))',
                  '(assert (! true :named faults_at_most_2))',
                  f'(assert {self.match})', f'(assert {BASE}__action)', f'(assert {BASE}__enable)',
                  f'(assert (>= {BASE}__prefix_range_start {BASE}__length))',
                  f'(assert (>= {BASE}__prefix_range_end {BASE}__length))',
                  f'(assert (<= {BASE}__prefix_range_start 32))',
                  f'(assert (>= {BASE}__prefix_range_end 32))']
        self.doc = m._SmtDocument.parse('\n'.join(forms))
        self.forms = forms
        _, self.pair = next(t for t in m._field_targets(self.doc.config_pins) if t[0].endswith('__ip'))
        self.engine = m.SymbolicSubspecifier.__new__(m.SymbolicSubspecifier)
        self.engine.solver = SmtSolver()
        self.engine.target_dst_ip = '5.5.5.5/32'
        self.problem = self.doc.quantified_projection(self.pair, '5.5.5.5/32')
        self.cover = self.match.replace('|0_dst-ip|', '#x05050505')
        self.line = SimpleNamespace(name='Config_x_RouteFilterList_PL__Line1',
            pins=self.doc.config_pins, constraint=self.cover + f' AND {BASE}__action AND {BASE}__enable')

    def test_joint_pair_keeps_all_33_canonical_covering_prefixes(self):
        candidate = self.engine._specialize_line_target(self.doc, self.problem, self.line)
        self.assertIsNotNone(candidate)
        self.assertTrue(self.engine._is_exact_projection(self.doc, self.problem, candidate))
        for length in range(33):
            net = ipaddress.ip_network(f'5.5.5.5/{length}', strict=False)
            pins = f' AND (= {BASE}__ip #x{int(net.network_address):08x}) AND (= {BASE}__mask #x{int(net.netmask):08x})'
            self.assertTrue(self.engine.solver.satisfiable(self.doc, candidate + pins), str(net))
        wrong = f' AND (= {BASE}__ip #x06060600) AND (= {BASE}__mask #xffffff00)'
        self.assertFalse(self.engine.solver.satisfiable(self.doc, candidate + wrong))

    def test_overly_strict_original_equalities_are_rejected(self):
        self.line.constraint = f'(= {BASE}__ip #x05050505) AND (= {BASE}__mask #xffffffff)'
        self.assertIsNone(self.engine._specialize_line_target(self.doc, self.problem, self.line))

    def test_overly_broad_line_result_is_rejected(self):
        self.line.constraint = 'true'
        self.assertIsNone(self.engine._specialize_line_target(self.doc, self.problem, self.line))

    def test_sibling_length_is_fixed_when_specializing_ge(self):
        pins = tuple(p for p in self.doc.config_pins if p.name.endswith('__prefix_range_start'))
        problem = self.doc.quantified_projection(pins, '5.5.5.5/32')
        self.line.constraint = self.cover + f' AND (>= {BASE}__prefix_range_start {BASE}__length) AND (<= {BASE}__prefix_range_start 32)'
        candidate = self.engine._specialize_line_target(self.doc, problem, self.line)
        self.assertIsNotNone(candidate)
        self.assertFalse(self.engine.solver.satisfiable(self.doc, candidate + f' AND (= {pins[0].name} 24)'))

    def test_project_uses_joint_line_result_and_records_provenance(self):
        result, method, _, audit = self.engine._project(self.doc, self.pair, device='x',
            destination='5.5.5.5/32', identifier=self.pair[0].name, level='field', is_pair=True,
            line_target=self.line)
        self.assertEqual(method, 'symbolic-line-specialization')
        self.assertEqual(set(audit['line_specialization']['joint_target_symbols']), {p.name for p in self.pair})
        self.assertTrue(self.engine._is_exact_projection(self.doc, self.problem, result))

    def test_project_falls_back_to_exact_seed_instead_of_original_values(self):
        self.line.constraint = f'(= {BASE}__ip #x05050505) AND (= {BASE}__mask #xffffffff)'
        result, method, _, _ = self.engine._project(self.doc, self.pair, device='x',
            destination='5.5.5.5/32', identifier=self.pair[0].name, level='field', is_pair=True,
            line_target=self.line)
        self.assertNotEqual(method, 'symbolic-line-specialization')
        self.assertTrue(self.engine.solver.satisfiable(self.doc, result + f' AND (= {BASE}__ip #x05050500) AND (= {BASE}__mask #xffffff00)'))

    def test_specialization_failure_retains_direct_symbolic_solver(self):
        with patch.object(self.engine, '_specialize_line_target', side_effect=SubspecificationError('timeout')):
            result, method, _, _ = self.engine._project(self.doc, self.pair, device='x',
                destination='5.5.5.5/32', identifier=self.pair[0].name, level='field', is_pair=True,
                line_target=self.line)
        self.assertNotEqual(method, 'symbolic-line-specialization')
        self.assertTrue(self.engine._is_exact_projection(self.doc, self.problem, result))

    def test_line_failure_does_not_suppress_independent_field_projection(self):
        candidate = 'candidate-test-1234567890abcdef'
        token = self.engine._short_id(candidate)
        with tempfile.TemporaryDirectory() as directory:
            seed = Path(directory)/'seed.smt2'
            seed.write_text(f'(assert (! true :named branch_{token}_selection_guard))\n'
                            f'(assert (! true :named branch_{token}_at_most_2_failures))\n')
            branch = dict(candidate_id=candidate, router='x', destination='5.5.5.5/32',
                          prefix='5.5.5.5/32', protocol='BGP', selection_guard={}, seed_file='seed.smt2')
            with patch.object(self.engine, '_resolve_seed_path', return_value=seed), patch.object(
                self.engine, '_project_targets', side_effect=[m._TargetBatch((), 1, 0, 'line failed'), m._TargetBatch((), 0, 0)]
            ) as project:
                result = self.engine._project_branch({'scope': {'k': 2}}, branch)
            self.assertEqual([call.kwargs['level'] for call in project.call_args_list], ['line', 'field'])
            self.assertEqual(result.errors, ('line failed',))

    def test_non_host_destination_requires_covering_the_entire_network(self):
        problem = self.doc.quantified_projection(self.pair, '5.5.5.0/24')
        self.assertTrue(problem.destination_quantified)
        self.line.constraint = (f'(= (bvand #x05050500 {BASE}__mask) (bvand {BASE}__ip {BASE}__mask))'
                                f' AND (= (bvand #x000000ff {BASE}__mask) #x00000000)')
        candidate = self.engine._specialize_line_target(self.doc, problem, self.line)
        self.assertIsNotNone(candidate)
        for ip, mask, expected in [('#x05050000', '#xffff0000', True),
                                   ('#x05050500', '#xffffff00', True),
                                   ('#x05050500', '#xffffff80', False)]:
            self.assertEqual(self.engine.solver.satisfiable(self.doc, candidate +
                f' AND (= {BASE}__ip {ip}) AND (= {BASE}__mask {mask})'), expected)

    def test_symbolic_failure_is_universal_and_not_a_single_witness(self):
        forms = [f.replace(f'(assert {self.match})', f'(assert (=> |LINK-UP-x_y| {self.match}))') for f in self.forms]
        doc = m._SmtDocument.parse('(declare-fun |LINK-UP-x_y| () Bool)\n' + '\n'.join(forms))
        problem = doc.quantified_projection(self.pair, '5.5.5.5/32')
        self.assertIn('|LINK-UP-x_y|', problem.universal_names)
        candidate = self.engine._specialize_line_target(doc, problem, self.line)
        self.assertIsNotNone(candidate)
        self.line.constraint = 'true'
        self.assertIsNone(self.engine._specialize_line_target(doc, problem, self.line))

    def test_boolean_field_uses_ordinary_upstream_provenance(self):
        pins = tuple(p for p in self.doc.config_pins if p.name.endswith('__action'))
        result, method, _, audit = self.engine._project(self.doc, pins, device='x',
            destination='5.5.5.5/32', identifier=pins[0].name, level='field', is_pair=False,
            line_target=self.line)
        self.assertEqual(method, 'symbolic-line-specialization')
        self.assertTrue(audit['line_specialization']['upstream'].endswith('_compute_subspec_field_level_from_line_level'))
        self.assertFalse(self.engine.solver.satisfiable(self.doc, result + f' AND (not {pins[0].name})'))

    def test_internal_symbols_in_parent_line_are_rejected_before_solving(self):
        self.line.constraint += ' AND (= |0_dst-ip| #x05050505)'
        with patch.object(self.engine, '_is_exact_projection', side_effect=AssertionError('unexpected solve')):
            self.assertIsNone(self.engine._specialize_line_target(self.doc, self.problem, self.line))

    def test_missing_joint_target_in_parent_is_rejected(self):
        self.line.pins = tuple(p for p in self.line.pins if not p.name.endswith('__mask'))
        self.assertIsNone(self.engine._specialize_line_target(self.doc, self.problem, self.line))

    def test_unknown_equivalence_cannot_accept_a_line_candidate(self):
        with patch.object(self.engine.solver, 'equivalent', return_value=(False, 0.0)):
            self.assertIsNone(self.engine._specialize_line_target(self.doc, self.problem, self.line))

    def test_failed_or_filtered_consistency_gate_cannot_publish_stage3(self):
        for status, mode in [('FAIL', 'global'), ('PASS', 'debug')]:
            with self.subTest(status=status, mode=mode), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.engine.report_path = root/'consistency_report.json'
                self.engine.report_path.write_text(json.dumps(dict(
                    schema_name='tolerance-symbolic-consistency-report', status=status,
                    scope=dict(mode=mode, plane='MAIN', k=2))))
                with patch.object(self.engine.solver, '_invoke', side_effect=AssertionError('gate bypassed')):
                    with self.assertRaises(SubspecificationError):
                        self.engine.run(output_directory=root/'output')
                self.assertFalse((root/'output').exists())

    def test_boolean_policy_switch_releases_only_current_device_route_snapshots(self):
        seed = """
(declare-fun Config_b_RoutingPolicy_FROM_S__Seq10__Line2__prepend_aspath_enable () Bool)
(declare-fun Config_b_RoutingPolicy_FROM_S__Seq10__Line2__prepend_aspath_cost () Int)
(declare-fun |0_b_OVERALL_BEST_None_permitted| () Bool)
(declare-fun |0_b_OVERALL_BEST_None_metric| () Int)
(declare-fun |0_b_BGP_IMPORT_eth0_permitted| () Bool)
(declare-fun |0_b_BGP_IMPORT_eth0_metric| () Int)
(declare-fun |0_s_OVERALL_BEST_None_metric| () Int)
(declare-fun |LINK-UP-b_s| () Bool)
(assert (= Config_b_RoutingPolicy_FROM_S__Seq10__Line2__prepend_aspath_enable true))
(assert (= Config_b_RoutingPolicy_FROM_S__Seq10__Line2__prepend_aspath_cost 1))
(assert (= |0_b_BGP_IMPORT_eth0_metric|
           (+ |0_s_OVERALL_BEST_None_metric|
              (ite Config_b_RoutingPolicy_FROM_S__Seq10__Line2__prepend_aspath_enable
                   Config_b_RoutingPolicy_FROM_S__Seq10__Line2__prepend_aspath_cost
                   0))))
(assert (= |0_b_OVERALL_BEST_None_metric| |0_b_BGP_IMPORT_eth0_metric|))
(assert (! |LINK-UP-b_s| :named branch_x_selection_guard))
(assert (! (<= (ite (not |LINK-UP-b_s|) 1 0) 1) :named branch_x_at_most_1_failures))
(assert (! (= |0_b_OVERALL_BEST_None_permitted| true) :named branch_x_current_best_permitted))
(assert (! (= |0_b_OVERALL_BEST_None_metric| 2) :named branch_x_current_best_metric))
(assert (! (= |0_b_BGP_IMPORT_eth0_permitted| true) :named branch_x_selected_import_permitted))
(assert (! (= |0_b_BGP_IMPORT_eth0_metric| 2) :named branch_x_selected_import_metric))
(assert (! (= |0_s_OVERALL_BEST_None_metric| 1) :named branch_x_selected_peer_s_predecessor_candidate_0_metric))
"""
        doc = m._SmtDocument.parse(seed)
        target = 'Config_b_RoutingPolicy_FROM_S__Seq10__Line2__prepend_aspath_enable'
        _, released_names, _ = doc._target_dependent_route_snapshots(frozenset({target}))
        self.assertEqual(
            released_names,
            ('branch_x_current_best_metric', 'branch_x_selected_import_metric'),
        )
        pin = next(p for p in doc.config_pins if p.name == target)
        constraint, _, _, _ = self.engine._project(
            doc, (pin,), device='b', destination='5.5.5.5/32',
            identifier=target, level='field', is_pair=False,
        )
        self.assertEqual(constraint, 'true')


if __name__ == '__main__':
    unittest.main()
