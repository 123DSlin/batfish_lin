"""Associate guarded paths with existing Stage-3 branch-local contracts.

Uses the existing seed adapter's direct eBGP/interface forwarding convention.
Unsupported recursive/SR forwarding is explicit, never guessed from provenance.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
from pathlib import Path

from consistency.branch_loader import SymbolicRib
from consistency.guard_encoder import GuardEncoder
from utils.util_symbolic import SmtDocument, SmtSolver


class PathAssociationError(ValueError):
    pass


def conjunction(*parts: str) -> str:
    parts = tuple(dict.fromkeys(p for p in parts if p != 'true'))
    return f"(and {' '.join(parts)})" if parts else 'true'


class BranchPaths:
    def __init__(self, work: Path, *, k: int, z3=None, timeout=30.0):
        if k < 0:
            raise PathAssociationError('k must be non-negative')
        self.work = Path(work).resolve()
        self.rib = SymbolicRib.from_work_directory(self.work)
        self.encoder = GuardEncoder(self.rib.guard_variables)
        self.budget = self.encoder.at_most_k_expression(k)
        self.document = SmtDocument.parse('\n'.join(self.encoder.declarations()))
        self.solver = SmtSolver(z3_path=z3, timeout_seconds=timeout)
        self.cache = {}
        self.report_path = self.work / '3_branch_subspecs/branch_subspecs.json'
        raw = self.report_path.read_bytes()
        self.report_hash = hashlib.sha256(raw).hexdigest()
        self.report = json.loads(raw)
        if self.report.get('status') != 'PASS':
            raise PathAssociationError('Stage 3 must have status PASS')
        if self.report.get('scope', {}).get('k') != k:
            raise PathAssociationError('Stage 3 failure budget does not match request')
        self.catalog = {}
        for branch in self.report['branches']:
            entry = self.rib.entry_index.get(branch['candidate_id'])
            if entry is None or entry.router != branch['router']:
                raise PathAssociationError('branch candidate missing or device mismatched')
            key = (entry.router, entry.vrf, str(ipaddress.ip_network(branch['destination'], strict=False)), entry.candidate_id)
            if key in self.catalog:
                raise PathAssociationError('duplicate branch context')
            seed = (self.work / '2_consistency_check' / branch['seed_file']).resolve()
            if not seed.is_relative_to((self.work / '2_consistency_check').resolve()):
                raise PathAssociationError('seed escapes consistency directory')
            if hashlib.sha256(seed.read_bytes()).hexdigest() != branch['seed_sha256']:
                raise PathAssociationError(f'stale seed: {seed}')
            guard = self.encoder.encode(entry.selection_guard)
            if self.sat(conjunction(self.budget, f'(not (= {guard} {branch["selection_guard_smt"]}))')):
                raise PathAssociationError('branch selection guard differs from RIB')
            if self.sat(f'(not (= {self.budget} {branch["failure_budget_smt"]}))'):
                raise PathAssociationError('branch failure domain differs from request')
            self.catalog[key] = branch

    def sat(self, guard):
        if guard not in self.cache:
            self.cache[guard] = self.solver.satisfiable(self.document, guard)
        return self.cache[guard]

    def association(self, entry, destination):
        key = (entry.router, entry.vrf, str(ipaddress.ip_network(destination, strict=False)), entry.candidate_id)
        branch = self.catalog.get(key)
        if branch is None:
            raise PathAssociationError(f'missing Stage-3 branch: {key}')
        action, peer, interface = self.next_hop(entry)
        return {
            'router': entry.router, 'vrf': entry.vrf,
            'destination': destination, 'candidate_id': entry.candidate_id,
            'guard_smt': self.encoder.encode(entry.selection_guard),
            'provenance_id': branch['provenance_id'],
            'branch_name': branch.get('branch_name', Path(branch['seed_file']).stem),
            'seed_file': branch['seed_file'], 'seed_sha256': branch['seed_sha256'],
            'fields': branch['fields'], 'lines': branch['lines'],
            'selection': {
                'protocol': entry.protocol, 'prefix': entry.prefix,
                'selected_peer': entry.selected_peer,
                'forwarding_action': action, 'next_hop_device': peer,
                'outgoing_interface': interface,
                'reference_route_attributes': dict(entry.attributes),
                'route_contributions': [dict(c) for c in entry.contributions],
                'attribute_semantics': 'reference snapshot; not all attributes are pinned by each projection',
                'provenance_semantics': 'route propagation provenance is not the data forwarding path',
            },
        }

    def next_hop(self, entry):
        attrs = entry.attributes
        interface = attrs.get('nextHopInterface')
        if interface == 'null_interface':
            return 'DISCARD', None, None
        if entry.protocol in {'CONNECTED', 'LOCAL'}:
            return 'LOCAL', None, None
        if interface not in {None, '', 'dynamic', 'unset'}:
            links = [l for l in self.rib.topology.links(entry.router)
                     if l.local.interface == interface]
            if len(links) == 1:
                return 'FORWARD', links[0].remote.router, interface
            return 'UNSUPPORTED_INTERFACE', None, interface
        # Direct eBGP only: same boundary used by the current consistency adapter.
        if (entry.protocol == 'BGP' and attrs.get('administrativeCost') == 20
                and attrs.get('nextHopIp') not in {None, '', 'AUTO/NONE(-1l)', '0.0.0.0'}
                and attrs.get('nextHopIp') == attrs.get('receivedFromIp')
                and entry.selected_peer is not None):
            link = self.rib.topology.resolve_unique(entry.router, entry.selected_peer)
            return 'FORWARD', link.remote.router, link.local.interface
        return 'UNSUPPORTED_RECURSIVE_FORWARDING', None, None

    def forwarding_guards(self, router, vrf, destination, condition):
        """Refine per-prefix RIB selection into packet longest-prefix lookup.

        Keep the original entry/guard for Stage3 contract identity. A shorter
        prefix forwards only while no selected longer prefix covers the query.
        Mixed lookup regions inside a network query require address partitioning,
        which this path-only interface cannot represent; reject them explicitly.
        """
        query = ipaddress.ip_network(destination, strict=False)
        entries = self.rib.forwarding_entries(
            router=router, vrf=vrf, destination=destination)
        selected = self.rib.entries(router=router, vrf=vrf, plane='MAIN')
        prefixes = [(e, ipaddress.ip_network(e.prefix, strict=False)) for e in selected]
        for entry, prefix in prefixes:
            if (prefix.version == query.version and prefix != query
                    and prefix.subnet_of(query)
                    and self.sat(conjunction(condition, self.encoder.encode(entry.selection_guard)))):
                raise PathAssociationError(
                    f'Query {query} spans multiple forwarding lookup regions at {router}; '
                    f'selected more-specific prefix {prefix} requires address partitioning')
        result = []
        for entry in entries:
            prefix = ipaddress.ip_network(entry.prefix, strict=False)
            blockers = [self.encoder.encode(other.selection_guard)
                        for other, network in prefixes
                        if network.version == prefix.version
                        and network.prefixlen > prefix.prefixlen
                        and query.subnet_of(network)]
            guard = self.encoder.encode(entry.selection_guard)
            if blockers:
                guard = conjunction(guard, '(not (or ' + ' '.join(blockers) + '))')
            result.append((entry, guard))
        return result

    def attach_network_branches(self, result):
        """Attach every device's branches compatible with each path condition.

        Individual compatibility does not assert that all attached branches
        hold simultaneously. Their guards remain explicit, without intersection.
        """
        destination = result['destination']
        query = str(ipaddress.ip_network(destination, strict=False))
        routers = self.report['scope'].get('routers', [])
        for path in result['paths']:
            contexts = {}
            for router in routers:
                branches = []
                # Enumerate the current RIB, not just contracts already present.
                # Guard-domain coverage cannot detect a missing overlapping branch.
                for entry in self.rib.forwarding_entries(
                        router=router, vrf=result.get('vrf', 'default'), destination=query):
                    guard = conjunction(path['condition_smt'], self.encoder.encode(entry.selection_guard))
                    if self.sat(guard):
                        binding = self.association(entry, destination)
                        binding['path_context_guard_smt'] = guard
                        branches.append(binding)
                union = '(or ' + ' '.join(b['guard_smt'] for b in branches) + ')' if branches else 'false'
                gap = conjunction(path['condition_smt'], f'(not {union})')
                contexts[router] = dict(branches=branches,
                    uncovered_guard_smt=gap if self.sat(gap) else None)
            path['network_device_contexts'] = contexts
        result['device_scope'] = list(routers)
        result['contract_semantics'] = 'Original branch contracts, selected by path/branch guard compatibility; not intersected or recomputed.'
        return result

    def trace(self, *, flow_id, source, destination, final_node, vrf='default',
              forwarding='IP', max_paths=10000):
        if forwarding != 'IP':
            raise PathAssociationError('SR requires actual lookup/label-stack provenance; not supported by this adapter')
        if max_paths < 1:
            raise PathAssociationError('max_paths must be positive')
        ipaddress.ip_network(destination, strict=False)
        paths, diagnostics = [], []

        def visit(router, condition, devices, bindings, edges):
            if len(paths) >= max_paths:
                raise PathAssociationError('path limit reached; no complete result produced')
            if router in devices:
                paths.append(dict(path=devices + [router], condition_smt=condition,
                                  branches=bindings, edges=edges, outcome='LOOP'))
                return
            guards = []
            for entry, guard in self.forwarding_guards(router, vrf, destination, condition):
                guards.append(guard)
                current = conjunction(condition, guard)
                if not self.sat(current):
                    continue
                binding = self.association(entry, destination)
                binding['forwarding_guard_smt'] = guard
                action, peer, interface = self.next_hop(entry)
                node_path = devices + [router]
                selected = bindings + [binding]
                if action == 'FORWARD':
                    visit(peer, current, node_path, selected,
                          edges + [dict(source=router, target=peer, interface=interface)])
                else:
                    outcome = ('DELIVERED' if action == 'LOCAL' and router == final_node
                               else 'LOCAL_OTHER' if action == 'LOCAL' else action)
                    paths.append(dict(path=node_path, condition_smt=current,
                                      branches=selected, edges=edges, outcome=outcome))
            # Diagnose a gap without inventing NO_ROUTE branches or contracts.
            union = f"(or {' '.join(guards)})" if guards else 'false'
            gap = conjunction(condition, f'(not {union})')
            if self.sat(gap):
                diagnostics.append(dict(router=router, path=devices + [router],
                                        condition_smt=gap, kind='NO_EXISTING_BRANCH'))

        visit(source, self.budget, [], [], [])
        return dict(schema_name='guarded-branch-paths', schema_version=1,
                    flow_id=flow_id, source=source, vrf=vrf,
                    destination=destination, final_node=final_node,
                    failure_budget_smt=self.budget,
                    semantics='path associations; guards may overlap across split paths',
                    forwarding_adapter='existing-direct-ebgp-and-interface',
                    source_report=str(self.report_path), source_report_sha256=self.report_hash,
                    source_consistency_directory=str((self.work / '2_consistency_check').resolve()),
                    symbolic_route_sha256=hashlib.sha256((self.work / 'symbolic_route.json').read_bytes()).hexdigest(),
                    paths=paths, diagnostics=diagnostics,
                    association_complete=not diagnostics and all(
                        not p['outcome'].startswith('UNSUPPORTED') for p in paths))
