#!/usr/bin/env python3
"""Trace an IP flow through existing device branches and attach Stage-3 contracts."""
import argparse
import json
from pathlib import Path
import sys

from forwarding.paths import BranchPaths
from forwarding.output import write_path_subspecs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('work_directory', type=Path)
    p.add_argument('--k', required=True, type=int)
    p.add_argument('--flow-id', required=True)
    p.add_argument('--source', required=True)
    p.add_argument('--destination', required=True)
    p.add_argument('--final-node', required=True)
    p.add_argument('--vrf', default='default')
    p.add_argument('--z3', type=Path)
    p.add_argument('--timeout', type=float, default=30.0)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    try:
        result = BranchPaths(args.work_directory, k=args.k, z3=args.z3, timeout=args.timeout).trace(
            flow_id=args.flow_id, source=args.source, destination=args.destination,
            final_node=args.final_node, vrf=args.vrf)
    except (ValueError, RuntimeError, OSError) as error:
        print(f'Guarded forwarding failed: {error}', file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    index = write_path_subspecs(result, args.output.with_suffix(''))
    print(f'Path/device/branch subspec files: {index}')
    print(f'{len(result["paths"])} guarded paths; association_complete={result["association_complete"]}; {args.output}')
    return 0 if result['association_complete'] else 1


if __name__ == '__main__':
    sys.exit(main())
