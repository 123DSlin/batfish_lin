#!/usr/bin/env python3
"""Recompute path-preserving contracts from the full network SMT."""
import argparse
import json
from pathlib import Path
from forwarding.path_solver import PathGoalSolver
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('work',type=Path);p.add_argument('--paths',required=True,type=Path)
p.add_argument('--output',required=True,type=Path);p.add_argument('--k',required=True,type=int)
p.add_argument('--timeout',default=60,type=float);p.add_argument('--workers',default=4,type=int)
a=p.parse_args()
r=json.loads(a.paths.read_text())
raise SystemExit(0 if PathGoalSolver(a.work,k=a.k,timeout=a.timeout,workers=a.workers).solve(r,a.output) else 1)
