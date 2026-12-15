#!/usr/bin/env python3
"""Stage 4_plus: priority-ordered path and per-device configuration subspecs."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

from forwarding.paths import BranchPaths
from forwarding.priority_subspecs import (
    build_priority_subspecs,
    write_priority_subspecs,
)
from forwarding.provenance import attach_stage4_provenance


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work_directory", type=Path)
    parser.add_argument("--k", required=True, type=int)
    parser.add_argument("--source", required=True)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--final-node", required=True)
    parser.add_argument("--vrf", default="default")
    parser.add_argument(
        "--output",
        type=Path,
        help="Output directory (default: WORK/4_plus_priority)",
    )
    parser.add_argument("--z3", type=Path)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    output = (args.output or args.work_directory / "4_plus_priority").resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error("--output must be new or empty")

    engine = BranchPaths(
        args.work_directory, k=args.k, z3=args.z3, timeout=args.timeout
    )
    result = engine.trace(
        flow_id="flow",
        source=args.source,
        destination=args.destination,
        final_node=args.final_node,
        vrf=args.vrf,
    )
    engine.attach_network_branches(result)
    attach_stage4_provenance(
        result, args.work_directory / "4_final_subspecs/final_subspecs.json"
    )
    payload = build_priority_subspecs(
        args.work_directory,
        engine,
        result,
        z3_path=args.z3,
        timeout_seconds=args.timeout,
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".priority-subspecs-", dir=output.parent
    ) as temp:
        staging = Path(temp) / "output"
        write_priority_subspecs(payload, staging)
        if output.exists():
            output.rmdir()
        staging.rename(output)
    print(output)
    return 0 if result["association_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
