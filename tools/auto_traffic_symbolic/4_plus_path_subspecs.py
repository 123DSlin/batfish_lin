#!/usr/bin/env python3
"""Stage 4_plus: path-scoped configuration contracts and fault/route provenance."""
import argparse
import json
from pathlib import Path
import tempfile

from forwarding.paths import BranchPaths
from forwarding.output import write_path_subspecs
from forwarding.provenance import attach_stage4_provenance
from forwarding.path_intersection import write_path_intersections
from forwarding.contracts import write_contract_interface


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work_directory', type=Path)
    parser.add_argument('--k', required=True, type=int)
    parser.add_argument('--source', required=True)
    parser.add_argument('--destination', required=True)
    parser.add_argument('--final-node', required=True)
    parser.add_argument('--vrf', default='default')
    parser.add_argument('--flow-id', default='flow', help='Legacy query label; no traffic calculation')
    parser.add_argument('--output', required=True, type=Path, help='New or empty output directory')
    parser.add_argument('--z3', type=Path)
    parser.add_argument('--timeout', type=float, default=30.0)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error('--output must be new or empty; existing review artifacts are never overwritten')
    engine = BranchPaths(args.work_directory, k=args.k, z3=args.z3, timeout=args.timeout)
    result = engine.trace(flow_id=args.flow_id, source=args.source, vrf=args.vrf,
                          destination=args.destination, final_node=args.final_node)
    engine.attach_network_branches(result)
    attach_stage4_provenance(result, args.work_directory / '4_final_subspecs/final_subspecs.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    # Publish only after all intersections and fault-context checks complete.
    with tempfile.TemporaryDirectory(prefix='.stage4_plus-', dir=output.parent) as temp:
        staging = Path(temp) / 'output'
        staging.mkdir()
        (staging / 'forwarding_paths.json').write_text(json.dumps(result, indent=2) + '\n')
        write_path_subspecs(result, staging)
        write_path_intersections(args.work_directory, result, staging,
                                 z3_path=args.z3, timeout_seconds=args.timeout)
        write_contract_interface(engine, result, staging)
        if output.exists():
            output.rmdir()
        staging.rename(output)
    print(output / 'configuration_contracts.json')
    return 0 if result['association_complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
