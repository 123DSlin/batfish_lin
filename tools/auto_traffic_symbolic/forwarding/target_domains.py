"""Classify preserved prepend command contracts relative to their syntax domain.

Only the source-command representation supported by the current compiler is
recognized. Other targets stay unclassified: numeric lower bounds alone are
never evidence of a syntax restriction.
"""
import hashlib

from utils.util_symbolic import SmtDocument
from utils.util_smt import subspec_string_to_smt2_and


class TargetDomains:
    def __init__(self, engine):
        self.engine = engine
        self.documents = {}

    def _document(self, branch):
        root = (self.engine.work / '2_consistency_check').resolve()
        path = (root / branch['seed_file']).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Target domain seed escapes consistency directory')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != branch['seed_sha256']:
            raise ValueError('Target domain seed changed after Stage 3')
        key = hashlib.sha256(raw).hexdigest()
        if key not in self.documents:
            self.documents[key] = SmtDocument.parse(raw.decode())
        return self.documents[key]

    def classify(self, item, command, branch):
        """Return optional, solver-checked explanation without changing formulas."""
        unknown = dict(classification='not_classified', syntax_domain_smt=None)
        configs = item.get('configs')
        if configs == []:
            return dict(classification='not_editable', syntax_domain_smt=None)
        if not command or not isinstance(configs, list) or len(configs) != 1:
            return unknown
        words = command.get('source', {}).get('command', '').split()
        fields = command.get('source_fields', [])
        if (words[:3] != ['set', 'as-path', 'prepend'] or len(words) < 4
                or len(fields) != 1 or fields[0].get('label') != 'prepend_count'
                or fields[0].get('symbols') != configs):
            return unknown
        name = configs[0]
        # A substituted command compiler would need its own domain pullback.
        if command.get('compilation', {}).get(name) != name:
            return unknown
        asns = words[3:]
        if (not all(x.isdigit() for x in asns) or len(set(asns)) != 1
                or fields[0].get('original') != len(asns)
                or fields[0].get('repeated_asn') != int(asns[0])):
            raise ValueError('Malformed prepend source-command domain mapping')
        document = self._document(branch)
        if document.declarations.get(name) != 'Int':
            raise ValueError('Prepend count must have Int sort')
        domain = f'(>= {name} 1)'
        formula = subspec_string_to_smt2_and(item['constraint']) or 'true'
        solver = self.engine.solver
        # SAT/UNKNOWN/errors must not be silently interpreted as equivalence.
        if solver.satisfiable(document, f'(and {formula} (not {domain}))'):
            raise ValueError('Source prepend contract admits values outside its syntax domain')
        if not solver.satisfiable(document, formula):
            raise ValueError('Cannot classify an unsatisfiable target contract')
        extra = solver.satisfiable(document, f'(and {domain} (not {formula}))')
        return dict(
            classification='additional_state_restriction' if extra else 'syntax_domain_only',
            syntax_domain_smt=domain,
            contract_implies_domain_check='UNSAT',
            domain_outside_contract_check='SAT' if extra else 'UNSAT',
            edit_operation='change repetition count while preserving the command and original ASN',
            deletion_supported=False,
            semantics='classification of the original contract; not a necessity claim under a particular failure',
        )
