#!/usr/bin/env python3
"""Generate independent demo outputs for k<=1 and k<=2."""
from pathlib import Path
import json
import re
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
root=Path(__file__).resolve().parents[1]
comparison=root/'runs'/('demo_comparison_'+datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d_%H%M%S'))
comparison.mkdir()
summary={}
print('COMPARISON_DIRECTORY='+str(comparison),flush=True)
for k in (1,2):
    with (comparison/f'k{k}.log').open('w') as log:
        result=subprocess.run([sys.executable,str(root/'tools/run_demo_config.py'),'--k',str(k)],stdout=log,stderr=subprocess.STDOUT)
    text=(comparison/f'k{k}.log').read_text()
    runs=re.findall(r'^RUN_DIRECTORY=(.+)$',text,re.M)
    summary[str(k)]=dict(returncode=result.returncode,run=runs[-1] if runs else None)
    (comparison/'manifest.json').write_text(json.dumps(summary,indent=2))
    print(f'k={k} returncode={result.returncode} run={runs}',flush=True)
raise SystemExit(any(v['returncode'] for v in summary.values()))
