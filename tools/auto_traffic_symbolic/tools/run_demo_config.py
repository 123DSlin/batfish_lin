#!/usr/bin/env python3
"""Run the BGP-only demo, with X as the unique 5.5.5.5/32 origin."""
from datetime import datetime
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--k', type=int, default=1)
parser.add_argument('--timeout', type=float, default=180.0)
args=parser.parse_args()
if args.k < 0: parser.error('--k must be non-negative')
k=args.k
root=Path(__file__).resolve().parents[1]
run=root/'runs'/(f'demo_config_k{k}_'+datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d_%H%M%S'))
(run/'input').mkdir(parents=True)
source=root.parent/'batfish/networks/demo_config'
shutil.copytree(source,run/'input/configs')
(run/'exports').mkdir()
env=dict(SMT_DIRECTORY_PREFIX=str(run/'exports'),SMT_CONFIG_DIRECTORY=str(run/'input'),
    SMT_SYMBOLIC='false',SMT_PROTOCOLS='BGP',SMT_INGRESS='d',SMT_FINAL='x',SMT_DST='5.5.5.5/32',
    SMT_FAILURES=str(k),SMT_ENUMERATE_FAILURES='false',SMT_SKIP_SYMBOLIC_ROUTES='false',
    JAVABIN='/opt/homebrew/opt/openjdk@23/libexec/openjdk.jdk/Contents/Home/bin/java',
    JAVA_TOOL_OPTIONS='-Djava.library.path=/Users/linyaxuan/Library/Java/Extensions --add-opens=java.base/java.lang=ALL-UNNAMED')
cmd=['bazel','test','//projects/allinone:smt_tests','--nocache_test_results','--test_output=all',
    '--test_filter=org.batfish.minesweeper.smt.SmtReachabilityTest#testReachability',
    '--strategy=TestRunner=standalone','--spawn_strategy=local',*(f'--test_env={k}={v}' for k,v in env.items())]
manifest=dict(source=str(source),run=str(run),k=k,
    interpretation='X-origin 5.5.5.5/32 propagation to D; trace D to prefix origin X. S separately originates 6.6.6.6/32.',
    input_hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.glob('*.cfg')},commands=[])
print('RUN_DIRECTORY='+str(run),flush=True)
work=run/'exports/smt_output_0001'
stages=[('generation',cmd,root.parent/'batfish'),
 ('stage1',[sys.executable,str(root/'1_smt_slicer.py'),str(work),'--k',str(k)],root),
 ('stage2',[sys.executable,str(root/'2_consistency_checker.py'),str(work),'--k',str(k)],root),
 ('stage3',[sys.executable,str(root/'3_branch_simplifier.py'),str(work),'--workers','4','--timeout',str(args.timeout)],root),
 ('stage4',[sys.executable,str(root/'4_branch_intersection.py'),str(work)],root),
 ('stage4_plus',[sys.executable,str(root/'4_plus_path_subspecs.py'),str(work),'--k',str(k),'--flow-id','D-to-X-origin',
    '--source','d','--destination','5.5.5.5/32','--final-node','x','--output',str(run/'stage4_plus')],root)]
for name,command,cwd in stages:
 print(name+' START',flush=True)
 with (run/(name+'.log')).open('w') as log:
  result=subprocess.run(command,cwd=cwd,stdout=log,stderr=subprocess.STDOUT)
 manifest['commands'].append(dict(stage=name,command=command,returncode=result.returncode))
 (run/'manifest.json').write_text(json.dumps(manifest,indent=2))
 print(name+' '+str(result.returncode),flush=True)
 if result.returncode: sys.exit(result.returncode)
 if name == 'generation':
  for stage, legacy in [('stage1','1_sliced_device_smt_encoding'),
                        ('stage2','2_consistency_check'),('stage3','3_branch_subspecs'),
                        ('stage4','4_final_subspecs')]:
   target = run / stage
   target.mkdir()
   (work / legacy).symlink_to(target, target_is_directory=True)
