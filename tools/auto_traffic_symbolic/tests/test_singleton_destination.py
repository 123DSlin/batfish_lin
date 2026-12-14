"""Check host-domain specialization against the original quantified definition."""
from importlib import import_module
import ipaddress
import unittest
from utils.util_symbolic import SmtDocument, SmtSolver, substitute_symbols
from utils.util_smt import serialize_smt2_sexpr

class SingletonDestinationTest(unittest.TestCase):
    def test_equivalent_even_with_symbolic_failure_and_existential_state(self):
        doc=SmtDocument.parse('(declare-fun dst () (_ BitVec 32))\n'
                              '(declare-fun up () Bool)\n(declare-fun cfg () Bool)')
        body=['forall',[['up','Bool']],['exists',[['state','Bool']],
              ['and',['=', 'state',['=','dst','#x05050505']],['=>','up',['=','cfg','state']]]]]
        original=['forall',[['dst',['_','BitVec','32']]],['=>',['=','dst','#x05050505'],body]]
        specialized=substitute_symbols(body,{'dst':['_','bv84215045','32']})
        self.assertTrue(SmtSolver().equivalent(doc,original,serialize_smt2_sexpr(specialized))[0])

    def test_binary_bridge_substitution_is_equivalent(self):
        doc=SmtDocument.parse('(declare-fun up () Bool) (declare-fun i () Int)')
        original=['and',['>=','i','0'],['<=','i','1'],['=','up',['=','i','0']]]
        exact=['=','i',['ite','up','0','1']]
        self.assertTrue(SmtSolver().equivalent(doc,original,serialize_smt2_sexpr(exact))[0])

    def test_real_seed_specializes_only_singleton_domain(self):
        from pathlib import Path
        module=import_module('3_branch_simplifier')
        seeds=list((Path(__file__).resolve().parents[1]/'symbolic_output_0010/2_consistency_check/seeds').rglob('*.smt2'))
        doc=next(d for p in seeds if (d := module._SmtDocument.parse(p.read_text())).config_pins)
        pins=(doc.config_pins[0],)
        host=doc.quantified_projection(pins,'5.5.5.5/32')
        prefix=doc.quantified_projection(pins,'5.5.5.0/24')
        self.assertFalse(host.destination_quantified)
        self.assertTrue(prefix.destination_quantified)
        self.assertNotIn(host.destination_symbol,host.universal_names)
        self.assertIn(prefix.destination_symbol,prefix.universal_names)

if __name__=='__main__': unittest.main()
