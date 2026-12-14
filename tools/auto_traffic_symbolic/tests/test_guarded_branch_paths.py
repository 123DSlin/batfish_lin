"""Semantic checks for symbolic branch/path association (requires Z3)."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from consistency.branch_loader import (GuardVariable, NeighborEndpoint, NeighborLink,
                                       NeighborTopology, RouteEntry, SymbolicRib)
from consistency.guard_encoder import GuardEncoder
from forwarding.paths import BranchPaths, PathAssociationError


TRUE = {'ast': {'operator': 'TRUE'}}
UP = {'ast': {'operator': 'VARIABLE', 'variableId': 's_d'}}
DOWN = {'ast': {'operator': 'NOT', 'children': [UP['ast']]}}


def candidate(cid, router, peer, guard):
    attrs = dict(network='10.0.0.0/24', administrativeCost=20,
                 nextHopInterface='dynamic', nextHopIp='192.0.2.2', receivedFromIp='192.0.2.2')
    if peer is None:
        attrs.update(nextHopInterface='Loopback0')
    return RouteEntry.from_json(dict(candidateId=cid, router=router, vrf='default',
        plane='MAIN', prefix='10.0.0.0/24', protocol='BGP' if peer else 'CONNECTED',
        selectionGuard=guard, availabilityGuard=guard,
        route=dict(routeType='test', attributes=attrs),
        contributions=[dict(provenance=dict(previousRouter=peer))] if peer else []), 0)


class BranchPathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        entries = [candidate('s-direct', 's', 'd', UP),
                   candidate('s-backup', 's', 'a', DOWN),
                   candidate('a-impossible', 'a', 'd', UP),
                   candidate('a-backup', 'a', 'd', DOWN),
                   candidate('d-local', 'd', None, TRUE)]
        topology = NeighborTopology([NeighborLink(NeighborEndpoint(a, f'{a}-{b}'),
                                                   NeighborEndpoint(b, f'{b}-{a}'))
                                    for a, b in [('s', 'd'), ('s', 'a'), ('a', 'd')]])
        self.rib = SymbolicRib([GuardVariable('s_d', 'LINK', 's', 'd', 'UP')], entries, topology)
        encoder = GuardEncoder(self.rib.guard_variables)
        report = dict(status='PASS', scope=dict(k=1, routers=['s','a','d']), branches=[])
        for entry in entries:
            seed_name = f'seeds/{entry.candidate_id}.smt2'
            seed = self.work / '2_consistency_check' / seed_name
            seed.parent.mkdir(parents=True, exist_ok=True)
            seed.write_text('; synthetic provenance fixture\n')
            report['branches'].append(dict(candidate_id=entry.candidate_id,
                router=entry.router, destination='10.0.0.0/24',
                seed_file=seed_name, seed_sha256=hashlib.sha256(seed.read_bytes()).hexdigest(),
                selection_guard_smt=encoder.encode(entry.selection_guard),
                failure_budget_smt=encoder.at_most_k_expression(1),
                provenance_id=entry.candidate_id,
                fields=[dict(target=f'{entry.router}.field', constraint=entry.candidate_id)], lines=[]))
        self.report = self.work / '3_branch_subspecs/branch_subspecs.json'
        self.report.parent.mkdir()
        self.report.write_text(json.dumps(report))
        (self.work / 'symbolic_route.json').write_text('{}')
        self.patch = patch.object(SymbolicRib, 'from_work_directory', return_value=self.rib)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def trace(self):
        return BranchPaths(self.work, k=1).trace(flow_id='F1', source='s',
            destination='10.0.0.0/24', final_node='d')

    def test_same_failure_condition_prunes_incompatible_branch(self):
        result = self.trace()
        self.assertTrue(result['association_complete'])
        self.assertEqual(sorted(p['path'] for p in result['paths']), [['s','a','d'], ['s','d']])
        backup = next(p for p in result['paths'] if 'a' in p['path'])
        self.assertEqual([b['candidate_id'] for b in backup['branches']],
                         ['s-backup','a-backup','d-local'])
        self.assertEqual(backup['branches'][1]['fields'][0]['constraint'], 'a-backup')
        self.assertNotIn('a-impossible', str(result['paths']))
        self.assertEqual({p['outcome'] for p in result['paths']}, {'DELIVERED'})

    def set_lookup_entries(self, primary_guard):
        """Both prefixes may be in the RIB; packet lookup must prefer /24."""
        entries = []
        for entry in self.rib.entries_all:
            if entry.candidate_id == 'a-impossible':
                continue
            guard = primary_guard if entry.candidate_id == 's-backup' else TRUE
            if entry.candidate_id == 's-direct':
                entry = replace(entry, prefix='0.0.0.0/0',
                                attributes=dict(entry.attributes, network='0.0.0.0/0'))
            entries.append(replace(entry, selection_guard=guard, availability_guard=guard))
        self.rib.entries_all = tuple(entries)
        self.rib.entry_index = {e.candidate_id: e for e in entries}
        report = json.loads(self.report.read_text())
        report['branches'] = [b for b in report['branches']
                              if b['candidate_id'] in self.rib.entry_index]
        encoder = GuardEncoder(self.rib.guard_variables)
        for branch in report['branches']:
            branch['selection_guard_smt'] = encoder.encode(
                self.rib.entry_index[branch['candidate_id']].selection_guard)
        self.report.write_text(json.dumps(report))

    def test_more_specific_route_suppresses_default_path(self):
        self.set_lookup_entries(TRUE)
        result = self.trace()
        self.assertEqual([p['path'] for p in result['paths']], [['s', 'a', 'd']])
        self.assertTrue(result['association_complete'])

    def test_default_path_returns_only_when_more_specific_is_absent(self):
        self.set_lookup_entries(UP)
        engine = BranchPaths(self.work, k=1)
        result = engine.trace(flow_id='F1', source='s', destination='10.0.0.0/24', final_node='d')
        self.assertEqual(len(result['paths']), 2)
        for path in result['paths']:
            primary = path['path'] == ['s', 'a', 'd']
            forbidden = '(not |LINK-UP-s_d|)' if primary else '|LINK-UP-s_d|'
            self.assertFalse(engine.sat(f'(and {path["condition_smt"]} {forbidden})'))
            self.assertTrue(engine.sat(path['condition_smt']))
        default = next(p for p in result['paths'] if p['path'] == ['s', 'd'])
        self.assertEqual(default['branches'][0]['guard_smt'], 'true')
        self.assertIn('not', default['branches'][0]['forwarding_guard_smt'])
        # RIB contracts remain whole-branch obligations even off the data path.
        engine.attach_network_branches(result)
        self.assertEqual({b['candidate_id'] for b in
                         result['paths'][0]['network_device_contexts']['s']['branches']},
                         {'s-direct', 's-backup'})

    def test_network_query_with_mixed_lookup_regions_is_rejected(self):
        self.set_lookup_entries(TRUE)
        entry = self.rib.entry_index['s-backup']
        narrower = replace(entry, prefix='10.0.0.0/25',
                           attributes=dict(entry.attributes, network='10.0.0.0/25'))
        self.rib.entries_all = tuple(narrower if e == entry else e for e in self.rib.entries_all)
        self.rib.entry_index = {e.candidate_id: e for e in self.rib.entries_all}
        with self.assertRaisesRegex(PathAssociationError, 'requires address partitioning'):
            self.trace()

    def test_default_is_blocked_by_any_selected_longer_prefix(self):
        self.set_lookup_entries(UP)
        default = self.rib.entry_index['s-direct']
        extra = replace(default, candidate_id='s-extra', prefix='10.0.0.0/16',
                        selection_guard=DOWN)
        self.rib.entries_all = (*self.rib.entries_all, extra)
        engine = BranchPaths(self.work, k=1)
        guards = dict((e.candidate_id, g) for e, g in engine.forwarding_guards(
            's', 'default', '10.0.0.0/24', engine.budget))
        self.assertFalse(engine.sat(guards['s-direct']))
        self.assertFalse(engine.sat(f'(and {guards["s-extra"]} |LINK-UP-s_d|)'))
        self.assertTrue(engine.sat(guards['s-extra']))

    def test_missing_overlapping_off_path_contract_is_rejected(self):
        unchecked = replace(self.rib.entry_index['s-backup'],
                            candidate_id='s-new-unchecked', selection_guard=UP)
        self.rib.entries_all = (*self.rib.entries_all, unchecked)
        self.rib.entry_index = {e.candidate_id: e for e in self.rib.entries_all}
        engine = BranchPaths(self.work, k=1)
        result = engine.trace(flow_id='F1', source='d', destination='10.0.0.0/24', final_node='d')
        with self.assertRaisesRegex(PathAssociationError, 'missing Stage-3 branch'):
            engine.attach_network_branches(result)

    def test_missing_off_path_contract_outside_path_condition_is_ignored(self):
        report = json.loads(self.report.read_text())
        report['branches'] = [b for b in report['branches']
                              if b['candidate_id'] != 'a-backup']
        self.report.write_text(json.dumps(report))
        engine = BranchPaths(self.work, k=1)
        # Restrict a delivered path to the UP scenario, with which the absent
        # off-path DOWN branch is incompatible.
        result = engine.trace(flow_id='F1', source='d', destination='10.0.0.0/24', final_node='d')
        result['paths'][0]['condition_smt'] = '|LINK-UP-s_d|'
        engine.attach_network_branches(result)
        self.assertEqual([b['candidate_id'] for b in
                         result['paths'][0]['network_device_contexts']['a']['branches']],
                         ['a-impossible'])

    def test_gap_is_diagnostic_without_invented_branch(self):
        self.rib.entries_all = tuple(e for e in self.rib.entries_all if e.candidate_id != 'a-backup')
        result = self.trace()
        self.assertFalse(result['association_complete'])
        self.assertEqual(result['diagnostics'][0]['kind'], 'NO_EXISTING_BRANCH')
        self.assertEqual(result['diagnostics'][0]['path'], ['s', 'a'])

    def test_recursive_next_hop_is_not_inferred_from_route_provenance(self):
        entry = candidate('recursive', 's', 'a', TRUE)
        from dataclasses import replace
        entry = replace(entry, attributes=dict(entry.attributes, nextHopIp='198.51.100.1'))
        action, peer, _ = BranchPaths(self.work, k=1).next_hop(entry)
        self.assertEqual(action, 'UNSUPPORTED_RECURSIVE_FORWARDING')
        self.assertIsNone(peer)

    def test_traffic_topology_adds_isis_only_adjacency(self):
        self.patch.stop()
        self.addCleanup(self.patch.start)
        (self.work / '0_traffic.json').write_text(json.dumps({'links': [
            {'endpoint1': {'node': 'a', 'interface': 'a-s'},
             'endpoint2': {'node': 's', 'interface': 's-a'}}]}))
        with patch.object(SymbolicRib, 'load', return_value=self.rib):
            loaded = SymbolicRib.from_work_directory(self.work)
        self.assertEqual(loaded.topology.resolve_unique('a', 's').local.interface, 'a-s')
        self.assertEqual(loaded.topology.resolve_unique('s', 'a').local.interface, 's-a')
        self.assertEqual(len(loaded.topology.links('s', 'a')), 1)
        self.assertFalse(loaded.bgp_topology.links('a', 's'))

    def test_host_and_host_prefix_share_contract_context(self):
        report = json.loads(self.report.read_text())
        for branch in report['branches']:
            branch['destination'] = '10.0.0.8'
        self.report.write_text(json.dumps(report))
        result = BranchPaths(self.work, k=1).trace(flow_id='F1', source='s',
            destination='10.0.0.8/32', final_node='d')
        self.assertTrue(result['association_complete'])
        self.assertEqual(len(result['paths']), 2)

    def test_every_path_attaches_off_path_device_compatible_branches(self):
        engine=BranchPaths(self.work,k=1)
        result=engine.trace(flow_id='F1',source='s',destination='10.0.0.0/24',final_node='d')
        engine.attach_network_branches(result)
        direct=next(p for p in result['paths'] if p['path']==['s','d'])
        backup=next(p for p in result['paths'] if 'a' in p['path'])
        self.assertEqual(set(direct['network_device_contexts']), {'s','a','d'})
        self.assertEqual([b['candidate_id'] for b in direct['network_device_contexts']['a']['branches']],
                         ['a-impossible'])
        self.assertEqual([b['candidate_id'] for b in backup['network_device_contexts']['a']['branches']],
                         ['a-backup'])
        self.assertNotIn('a',direct['path'])

    def test_stale_seed_is_rejected(self):
        (self.work / '2_consistency_check/seeds/s-direct.smt2').write_text('changed')
        with self.assertRaisesRegex(PathAssociationError, 'stale seed'):
            self.trace()

    def test_missing_contract_does_not_become_unrestricted(self):
        report = json.loads(self.report.read_text())
        report['branches'] = [b for b in report['branches'] if b['candidate_id'] != 'a-backup']
        self.report.write_text(json.dumps(report))
        with self.assertRaisesRegex(PathAssociationError, 'missing Stage-3 branch'):
            self.trace()

    def test_failure_budget_mismatch_is_rejected(self):
        with self.assertRaisesRegex(PathAssociationError, 'failure budget'):
            BranchPaths(self.work, k=0)

    def test_sr_is_explicitly_unsupported_not_guessed(self):
        with self.assertRaisesRegex(PathAssociationError, 'SR requires'):
            BranchPaths(self.work, k=1).trace(flow_id='F2', source='s',
                destination='10.0.0.0/24', final_node='d', forwarding='SR_POLICY')


if __name__ == '__main__':
    unittest.main()
