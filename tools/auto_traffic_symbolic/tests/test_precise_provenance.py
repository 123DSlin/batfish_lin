"""Structural lineage for numeric, Boolean, prefix and bit-vector contracts."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utils.constraint_provenance import atom_provenance
from utils.util_symbolic import SmtDocument
from forwarding.lineage import attach_lineage


def source(name, formula, ids):
    return SimpleNamespace(provenance_id=name, branch_name=name, router=name,
                           candidate_id=name, formula=formula, constraint_ids=ids, unrestricted=False)


class PreciseProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.doc = SmtDocument.parse('(declare-fun x () Int) (declare-fun y () Int)')

    def trace(self, formula, sources, doc=None):
        return atom_provenance(doc or self.doc, 'field', 'x', formula, sources, ['result'])[0]

    def test_individual_bound_does_not_inherit_other_bound(self):
        item = self.trace('(<= x 200)', [source('a', '(>= x 0) AND (<= x 200)', ['lower', 'upper'])])
        self.assertEqual(item['sources'][0]['source_constraint_ids'], ['upper'])
        self.assertEqual(item['derivation']['attribution_scope'], 'matched_atoms')

    def test_integer_normalization_keeps_origin(self):
        item = self.trace('(< x 201)', [source('a', '(>= 200 x)', ['upper'])])
        self.assertEqual(item['sources'][0]['source_constraint_ids'], ['upper'])

    def test_generic_simplification_retains_inputs_without_claiming_minimal_support(self):
        item = self.trace('(<= x 5)', [source('a', '(<= x y)', ['relation']),
                                      source('b', '(<= y 5)', ['ceiling']),
                                      source('c', '(>= x 0)', ['other'])])
        self.assertEqual({s['branch_name'] for s in item['sources']}, {'a', 'b', 'c'})
        self.assertEqual(item['derivation']['attribution_scope'], 'whole_target_conjunction')
        self.assertNotIn('support_groups', item)

    def test_boolean_prefix_and_bitvector_identity(self):
        for formula in ('Config_a_action', '(not Config_a_enable)',
                        '(= (bvand Config_a_ip #xffffff00) #x05050500)',
                        '(not (= ((_ extract 0 0) Config_a_community) #b0))'):
            item = self.trace(formula, [source('a', formula, ['origin'])])
            self.assertEqual(item['sources'][0]['source_constraint_ids'], ['origin'])
            self.assertEqual(item['derivation']['operation'], 'expression_identity')

    def test_true_has_no_constraint_atoms(self):
        self.assertEqual(atom_provenance(self.doc, 'field', 'x', 'true', [], []), ())

    def test_no_solver_queries_and_rejects_invalid_identifiers(self):
        with patch('utils.util_symbolic.SmtSolver._invoke', side_effect=AssertionError('extra query')):
            self.trace('(<= x 5)', [source('a', '(<= x 5)', ['a1'])])
        with self.assertRaises(ValueError):
            self.trace('(<= x 5)', [source('a', '(<= x 5)', [])])

    def test_joins_existing_model_source_and_selection_records_without_solving(self):
        doc = SmtDocument.parse('(declare-fun Config_a_x () Int) (declare-fun Config_a_y () Int) '
            '(declare-fun ax () Int) (declare-fun ay () Int) '
            '(assert (= Config_a_x 1)) (assert (= Config_a_y 200)) '
            '(assert (and (= ax Config_a_x) true)) (assert (and (= ay Config_a_y) true)) (assert (<= ax ay))')
        original = dict(config='Config_a_x', released_configs=['Config_a_x'], constraint='(<= Config_a_x 200)',
            constraint_ids=['c'], projection=dict(dependent_route_attribute_symbols=['ax'],
                source={'command':'set local-preference 1','line':7}))
        other = dict(config='Config_a_y', released_configs=['Config_a_y'], projection=dict(
            source={'command':'set local-preference 200','line':4}))
        branch = dict(router='a', branch_name='a-x', candidate_id='cid', seed_file='seed', seed_sha256='hash', fields=[original,other])
        src = source('p', original['constraint'], ['c'])
        atom = self.trace(original['constraint'], [src], doc)
        item = dict(target='Config_a_x', sources=[dict(provenance_id='p', formula=original['constraint'])], constraint_provenance=[atom])
        payload = dict(fields=[item], lines=[])
        engine = SimpleNamespace(_document_for=lambda b:doc, solver=Mock())
        attach_lineage(engine,payload,{'p':branch},{'p':dict(selection={'selected_peer':'x'})})
        lineage = item['branch_lineage']['p']
        self.assertEqual(lineage['selection']['selected_peer'], 'x')
        model = next(m for m in lineage['model_context'] if m['expression']=='(<= ax ay)')
        self.assertEqual({r['symbol'] for r in model['configuration_references']},{'Config_a_x','Config_a_y'})
        self.assertEqual(lineage['source_command']['source']['line'],7)
        engine.solver.assert_not_called()


if __name__=='__main__':unittest.main()
