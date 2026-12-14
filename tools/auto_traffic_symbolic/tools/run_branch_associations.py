#!/usr/bin/env python3
"""Run stages 1-3 and F1 path association independently for both export cases."""
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
run = Path(sys.argv[1]).resolve()
failed = False
for q,k in [('q3',1),('q4',2)]:
    case=run/q
    work=case/'exports/smt_output_0001'
    stages=[('stage1',[sys.executable,str(ROOT/'1_smt_slicer.py'),str(work),'--k',str(k)]),
            ('stage2',[sys.executable,str(ROOT/'2_consistency_checker.py'),str(work),'--k',str(k)]),
            ('stage3',[sys.executable,str(ROOT/'3_branch_simplifier.py'),str(work),'--workers','4']),
            ('F1_paths',[sys.executable,str(ROOT/'6_guarded_forwarding.py'),str(work),'--k',str(k),
                         '--flow-id','F1','--source','x','--destination','5.5.5.5/32','--final-node','d',
                         '--output',str(work/'6_guarded_forwarding/F1_paths.json')])]
    results=[]
    for name,cmd in stages:
        print(q,name,'START',flush=True)
        started=time.monotonic()
        with (case/(name+'.log')).open('w') as log:
            result=subprocess.run(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        results.append(dict(stage=name,returncode=result.returncode,seconds=time.monotonic()-started,command=cmd))
        (case/'branch_run.json').write_text(json.dumps(results,indent=2))
        print(q,name,result.returncode,flush=True)
        if result.returncode:
            failed = True
            break

raise SystemExit(1 if failed else 0)
