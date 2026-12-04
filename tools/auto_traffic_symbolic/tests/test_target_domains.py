"""Distinguish command syntax from extra branch-state obligations using Z3."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forwarding.target_domains import TargetDomains
from utils.util_symbolic import SmtSolver, SubspecificationError
from unittest.mock import patch


class TargetDomainTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        folder = self.work / '2_consistency_check'
        folder.mkdir()
        self.name = 'Config_b_prepend_count'
        raw = f'(declare-fun {self.name} () Int)\n(assert (= {self.name} 1))\n'.encode()
        self.seed = folder / 'seed.smt2'
        self.seed.write_bytes(raw)
        self.branch = dict(seed_file='seed.smt2', seed_sha256=hashlib.sha256(raw).hexdigest())
        self.solver = SmtSolver()
        self.domains = TargetDomains(SimpleNamespace(work=self.work, solver=self.solver))
        self.command = dict(source={'command': 'set as-path prepend 65105'},
                            source_fields=[dict(label='prepend_count', symbols=[self.name],
                                                original=1, repeated_asn=65105)],
                            compilation={self.name: self.name})

    def classify(self, formula, command=None):
        return self.domains.classify(dict(configs=[self.name], constraint=formula),
                                     self.command if command is None else command, self.branch)

    def test_domain_equivalent_but_not_text_identical(self):
        r = self.classify(f'(not (< {self.name} 1))')
        self.assertEqual(r['classification'], 'syntax_domain_only')
        self.assertEqual(r['domain_outside_contract_check'], 'UNSAT')
        self.assertFalse(r['deletion_supported'])

    def test_additional_restriction(self):
        self.assertEqual(self.classify(f'(= {self.name} 1)')['classification'],
                         'additional_state_restriction')

    def test_no_numeric_guess_for_unrecognized_or_transformed_mapping(self):
        c = deepcopy(self.command); c['source']['command'] = 'set metric 1'
        self.assertEqual(self.classify(f'(>= {self.name} 1)', c)['classification'], 'not_classified')
        c = deepcopy(self.command); c['compilation'][self.name] = f'(+ {self.name} 1)'
        self.assertEqual(self.classify(f'(>= {self.name} 1)', c)['classification'], 'not_classified')

    def test_invalid_domain_unsat_and_malformed_mapping_rejected(self):
        with self.assertRaisesRegex(ValueError, 'outside its syntax domain'):
            self.classify(f'(>= {self.name} 0)')
        with self.assertRaisesRegex(ValueError, 'unsatisfiable'):
            self.classify('false')
        c = deepcopy(self.command); c['source_fields'][0]['original'] = 2
        with self.assertRaisesRegex(ValueError, 'Malformed'):
            self.classify(f'(>= {self.name} 1)', c)

    def test_seed_revalidated_even_after_cache_warmed(self):
        self.classify(f'(>= {self.name} 1)')
        self.seed.write_text('; changed')
        with self.assertRaisesRegex(ValueError, 'changed after Stage 3'):
            self.classify(f'(>= {self.name} 1)')

    def test_solver_unknown_is_not_classified_as_equivalent(self):
        with patch.object(self.solver, 'satisfiable', side_effect=SubspecificationError('unknown')):
            with self.assertRaises(SubspecificationError):
                self.classify(f'(>= {self.name} 1)')


if __name__ == '__main__':
    unittest.main()
