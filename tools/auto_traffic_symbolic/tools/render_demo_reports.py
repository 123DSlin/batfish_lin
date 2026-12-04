#!/usr/bin/env python3
"""Render full device intersections and full per-path branch contracts as Markdown."""
import hashlib
import json
from pathlib import Path
import re
import sys

comparison=Path(sys.argv[1]).resolve()
manifest=json.loads((comparison/'manifest.json').read_text())
index=['# demo_config：k≤1 与 k≤2 子规约','',
       'X 起源 5.5.5.5/32；S 起源 6.6.6.6/32。检查前缀到 D 的传播，数据转发方向为 D→X。', '',
       '每组同时提供原 Stage 4 intersection，以及逐路径、逐设备 branch 的原始字段/行子规约。路径部分不再取交集。', '']
summary={}

def cell(text):
    return str(text).replace('|','&#124;').replace('\n',' ')

def table(items, branch=False):
    out=['| 配置目标 | 配置所属设备 | 子规约 |','| --- | --- | --- |']
    for x in items:
        target=x.get('target',x.get('config',x.get('line_group','')))
        match=re.match(r'Config_([^_]+)_',target)
        owner=x.get('config_owner',match.group(1) if match else '?')
        out.append('| '+cell(target)+' | '+cell(owner)+' | '+cell(x['constraint'])+' |')
    if not items:
        out.append('| 无该类配置目标 | — | — |')
    return out+['']

for k,record in sorted(manifest.items()):
    if record['returncode']:
        raise SystemExit(f'Cannot render failed k={k}')
    run=Path(record['run']);work=run/'exports/smt_output_0001'
    branches_path=work/'3_branch_subspecs/branch_subspecs.json'
    stage3=json.loads(branches_path.read_text())
    final=json.loads((work/'4_final_subspecs/final_subspecs.json').read_text())
    paths=json.loads((work/'6_guarded_forwarding/D_to_X_paths.json').read_text())
    assert stage3['status']==final['status']=='PASS' and paths['association_complete']
    assert paths['source_report_sha256']==hashlib.sha256(branches_path.read_bytes()).hexdigest()
    assert final['source_sha256']==hashlib.sha256(branches_path.read_bytes()).hexdigest()
    doc=[f'# demo_config：k≤{k} 完整子规约','',
         f"Stage 3：{stage3['branch_count']} branches；Stage 4：{final['field_count']} 字段、{final['line_count']} 配置行；路径数：{len(paths['paths'])}。",'',
         '字段契约与配置行契约分开呈现。true 表示对应目标在该分析粒度下不受额外限制；不是允许任意多字段同时修改。', '',
         '路径中的“设备”是该 branch 的验证设备；表中“配置所属设备”是实际可修改配置的 owner，两者可能不同。','',
         '## 每个设备的 intersection 子规约','',
         '以下直接呈现原 Stage 4 输出，保留其 verification router / config owner 分组。','']
    devices=sorted(set(final['scope']['routers']) | {x['router'] for key in ['fields','lines'] for x in final[key]})
    for device in devices:
        doc += [f'### 设备 {device.upper()}','', '#### 字段子规约','']
        doc += table([x for x in final['fields'] if x['router']==device])
        doc += ['#### 配置行子规约','']+table([x for x in final['lines'] if x['router']==device])
    doc += ['## 每条路径：设备 → branch → 子规约','']
    for i,path in enumerate(paths['paths'],1):
        doc += [f"### 路径 {i}：{' → '.join(p.upper() for p in path['path'])}",'',
                f"终止状态：{path['outcome']}。路径成立条件（包括故障预算）：",'',
                '```smt2',path['condition_smt'],'```','']
        for binding in path['branches']:
            name=binding.get('branch_name',Path(binding['seed_file']).stem.removeprefix('seed_'))
            doc += [f"#### 设备 {binding['router'].upper()} · branch `{name}`",'',
                    f"candidate ID：`{binding['candidate_id']}`",'',
                    'branch guard：','', '```smt2',binding['guard_smt'],'```','',
                    f"seed：`{binding['seed_file']}`；SHA-256：`{binding['seed_sha256']}`。",'',
                    '##### 字段子规约','']+table(binding['fields'])
            doc += ['##### 配置行子规约','']+table(binding['lines'])
    doc += ['## 原始结果与日志','',f'运行目录：`{run}`','',
            '[Stage 4 原始报告]('+str(work/'4_final_subspecs/final_subspecs.json')+')','',
            '[逐路径原始报告]('+str(work/'6_guarded_forwarding/D_to_X_paths.json')+')','']
    report=comparison/f'k{k}_subspecs.md';report.write_text('\n'.join(doc))
    summary[k]=dict(branches=stage3['branch_count'],fields=final['field_count'],lines=final['line_count'],
                    paths=[p['path'] for p in paths['paths']],report=str(report),run=str(run))
    index += [f'## k≤{k}','',f"{stage3['branch_count']} 个 branch；{len(paths['paths'])} 条 guarded 路径。",'',
              f'[完整设备与路径子规约报告]({report})','']
    for path in paths['paths']:
        index += ['- '+' → '.join(p.upper() for p in path['path'])]
    index += ['']
(comparison/'README.md').write_text('\n'.join(index))
(comparison/'report_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,ensure_ascii=False))
