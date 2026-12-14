#!/usr/bin/env python3
"""Export Q3/Q4 independently; retain exact inputs, command, and complete logs."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
BATFISH = ROOT.parent / 'batfish'
SOURCE = Path('/Users/linyaxuan/codes/Traffic/Userstudy /userstudy_1/questions')


def main():
    run = ROOT / 'runs' / ('userstudy_' + datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d_%H%M%S'))
    run.mkdir(parents=True)
    print(f'RUN_DIRECTORY={run}', flush=True)
    failed = False
    for q, k, ingress, required in [('q3', 1, 'x|s', ['F1', 'F2']), ('q4', 2, 'x', ['F1'])]:
        case = run / q
        snapshot = case / 'input'
        snapshot.mkdir(parents=True)
        shutil.copytree(SOURCE / q / 'configs', snapshot / 'configs')
        traffic = json.loads((SOURCE / q / 'traffic.json').read_text())
        traffic['property']['reachabilityFlows'] = required
        (snapshot / 'traffic.json').write_text(json.dumps(traffic, indent=2) + '\n')
        output = case / 'exports'
        output.mkdir()
        env = dict(SMT_DIRECTORY_PREFIX=str(output), SMT_CONFIG_DIRECTORY=str(snapshot),
                   SMT_SYMBOLIC='false', SMT_PROTOCOLS='BGP',
                   JAVABIN='/opt/homebrew/opt/openjdk@23/libexec/openjdk.jdk/Contents/Home/bin/java',
                   JAVA_TOOL_OPTIONS='-Djava.library.path=/Users/linyaxuan/Library/Java/Extensions --add-opens=java.base/java.lang=ALL-UNNAMED',
                   SMT_ENUMERATE_FAILURES='false', SMT_SKIP_SYMBOLIC_ROUTES='false',
                   SMT_INGRESS=ingress, SMT_FINAL='d', SMT_DST='5.5.5.5/32',
                   SMT_FAILURES=str(k), SMT_PROFILE_GENERATION='true')
        command = ['bazel', 'test', '//projects/allinone:smt_tests', '--nocache_test_results',
                   '--test_output=all', '--test_filter=org.batfish.minesweeper.smt.SmtReachabilityTest#testReachability',
                   '--strategy=TestRunner=standalone', '--spawn_strategy=local', '--test_timeout=3600',
                   *(f'--test_env={a}={b}' for a, b in env.items())]
        record = dict(question=q, k=k, required_flows=required, ingress_regex=ingress,
                      command=command, input_hashes={str(p.relative_to(snapshot)): hashlib.sha256(p.read_bytes()).hexdigest()
                                                    for p in snapshot.rglob('*') if p.is_file()},
                      status='RUNNING', note='Export only. Metadata reachabilityFlows is not itself a verification result.')
        manifest = case / 'manifest.json'
        manifest.write_text(json.dumps(record, indent=2))
        print(f'{q}: starting export k={k}, required={required}', flush=True)
        started = time.monotonic()
        with (case / 'generation.log').open('w') as log:
            result = subprocess.run(command, cwd=BATFISH, stdout=log, stderr=subprocess.STDOUT)
        failed |= result.returncode != 0
        record.update(returncode=result.returncode, elapsed_seconds=time.monotonic()-started,
                      status='EXPORTED' if result.returncode == 0 else 'FAILED')
        log = (case / 'generation.log').read_text()
        record['output_directories'] = re.findall(r'^SMT_OUTPUT_DIRECTORY=(.+)$', log, re.M)
        record['artifacts'] = {str(p.relative_to(output)): p.stat().st_size for p in output.rglob('*') if p.is_file()}
        manifest.write_text(json.dumps(record, indent=2))
        print(f'{q}: {record["status"]}, artifacts={len(record["artifacts"])}; log={case / "generation.log"}', flush=True)

    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
