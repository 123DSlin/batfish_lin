from importlib import import_module
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from utils.util_symbolic import SmtSolver
from utils.util_smt import parse_smt2_sexpr,tokenize_smt2_sexpr,subspec_string_to_smt2_and
module=import_module('3_branch_simplifier')

class PathGoalSemanticsTest(unittest.TestCase):
    def problem(self,depends):
        text='''
        (declare-fun Config_b_RouteFilterList_TARGET__Line1__action () Bool)
        (declare-fun off_path_choice () Bool)
        (declare-fun |LINK-UP-l| () Bool)
        (declare-fun |0_dst-ip| () (_ BitVec 32))
        (assert (= Config_b_RouteFilterList_TARGET__Line1__action true))
        (assert (=> off_path_choice Config_b_RouteFilterList_TARGET__Line1__action))
        (assert (=> Config_b_RouteFilterList_TARGET__Line1__action off_path_choice))
        (assert (! |LINK-UP-l| :named path_selection_guard))
        (assert (! true :named path_at_most_1_failures))
        '''+('(assert (! off_path_choice :named path_forwarding_property))' if depends
              else '(assert (! true :named path_forwarding_property))')
        doc=module._SmtDocument.parse(text);pins=doc.config_pins
        problem=doc.quantified_projection(pins,'5.5.5.5/32')
        solver=SmtSolver();answer=solver.project(doc,pins,problem.expression,'toy path projection')
        return doc,problem,solver,answer

    def test_off_path_branch_can_change_if_path_unaffected(self):
        doc,problem,solver,answer=self.problem(False)
        self.assertTrue(solver.equivalent(doc,problem.expression,'true')[0])

    def test_off_path_configuration_restricted_when_it_changes_path(self):
        doc,problem,solver,answer=self.problem(True)
        self.assertTrue(solver.equivalent(doc,problem.expression,
            'Config_b_RouteFilterList_TARGET__Line1__action')[0])
        self.assertFalse(solver.equivalent(doc,problem.expression,'true')[0])

if __name__=='__main__': unittest.main()
