#!/usr/bin/env python3
"""Stage 4_plus using only branches on each forwarding path."""
import argparse
import json
from pathlib import Path
import tempfile

from forwarding.paths import BranchPaths
from forwarding.output import write_path_subspecs
from forwarding.path_intersection import write_forwarding_subspecs, prepare_forwarding_subspecs
from forwarding.provenance import attach_stage4_provenance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work_directory', type=Path)
    parser.add_argument('--k', required=True, type=int)
    parser.add_argument('--source', required=True)
    parser.add_argument('--destination', required=True)
    parser.add_argument('--final-node', required=True)
    parser.add_argument('--vrf', default='default')
    parser.add_argument('--output', type=Path,
                        help='Output directory (default: WORK/4_plus_forwarding)')
    parser.add_argument('--z3', type=Path)
    parser.add_argument('--timeout', type=float, default=30.0)
    args = parser.parse_args()
    output = (args.output or args.work_directory / '4_plus_forwarding').resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error('--output must be new or empty')
    engine = BranchPaths(args.work_directory, k=args.k, z3=args.z3, timeout=args.timeout)
    result = engine.trace(flow_id='flow', source=args.source, destination=args.destination,
                          final_node=args.final_node, vrf=args.vrf)
    engine.attach_network_branches(result)
    result['branch_scope'] = 'forwarding-step-branches-plus-off-path-empty'
    attach_stage4_provenance(result, args.work_directory / '4_final_subspecs/final_subspecs.json')
    payloads = prepare_forwarding_subspecs(args.work_directory, result,
        z3_path=args.z3, timeout_seconds=args.timeout)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.forwarding-subspecs-', dir=output.parent) as temp:
        staging = Path(temp) / 'output'
        staging.mkdir()
        (staging / 'forwarding_paths.json').write_text(json.dumps(result, indent=2) + '\n')
        write_path_subspecs(result, staging)
        write_forwarding_subspecs(args.work_directory, result, staging,
                                 z3_path=args.z3, timeout_seconds=args.timeout, payloads=payloads)
        if output.exists():
            output.rmdir()
        staging.rename(output)
    print(output)
    return 0 if result['association_complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
