"""Prepare Q2's encoded contracts and viewer data without touching the live study."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

RUN = Path(__file__).resolve().parent
WORK = RUN / 'work'
LIVE = Path('/Users/linyaxuan/codes/Traffic/Userstudy /userstudy_1')
STAGE = RUN / 'study'
VERSION = 'q2_encoded_fields_20261214'
SOURCE = 'sources/' + VERSION + '/q1'

def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')

STAGE.mkdir(exist_ok=True)
old_question = json.loads((LIVE / 'questions/q2.json').read_text())
old_report = json.loads((LIVE / old_question['source'] / '4_final_subspecs/final_subspecs.json').read_text())
report = json.loads((WORK / '4_final_subspecs/final_subspecs.json').read_text())
fields = {item['target']: item for item in report['fields']}
lines = {item['target']: item for item in report['lines']}
aliases, mappings = {}, {}
for old_line in old_report['lines']:
    key = old_line['target']
    assert key in lines
    command = old_line['source_command']
    mapping = {'source': copy.deepcopy(command['source']), 'fields': []}
    cfg = WORK / 'configs' / Path(mapping['source']['file']).name
    assert hashlib.sha256(cfg.read_bytes()).hexdigest() == mapping['source']['sha256']
    assert cfg.read_text().splitlines()[mapping['source']['line'] - 1].strip() == mapping['source']['command']
    for field in command['source_fields']:
        # Display anchors only: no source compiler or source-domain restriction is applied.
        coordinate = next(n for n in field['symbols'] if n.endswith('__ip')) if field['label'] == 'prefix' else field['symbols'][0]
        assert coordinate in fields, coordinate
        aliases[field['id']] = coordinate
        anchor = copy.deepcopy(field)
        anchor['id'] = coordinate
        mapping['fields'].append(anchor)
    mappings[key] = mapping
view = dict(field_level=fields, line_level=lines, source_mapping=mappings,
            granularity='encoded-fields', annotation_semantics='display anchors only; formulas are unchanged encoded-coordinate contracts')
dump(WORK / 'encoded_view.json', view)
dump(WORK / 'manifest.json', dict(granularity='encoded-fields', pipeline='auto_traffic_symbolic',
    files={str(p.relative_to(WORK)): hashlib.sha256(p.read_bytes()).hexdigest()
           for p in [WORK/'smt_encoding.smt2', WORK/'symbolic_route.json', WORK/'encoded_view.json',
                     WORK/'3_branch_subspecs/branch_subspecs.json', WORK/'4_final_subspecs/final_subspecs.json']}))
source_stage = STAGE / SOURCE
source_stage.parent.mkdir(parents=True, exist_ok=True)
if not source_stage.exists():
    source_stage.symlink_to(WORK, target_is_directory=True)
qdir = STAGE / 'questions/q2'
qdir.mkdir(parents=True, exist_ok=True)
shutil.copytree(LIVE/'questions/q2/configs', qdir/'configs', dirs_exist_ok=True)
shutil.copy2(LIVE/'questions/q2/options.json', qdir/'options.json')
for path in (qdir/'configs').glob('*.txt'):
    text = path.read_text()
    for old, new in aliases.items():
        text = text.replace('(' + old + ')', '(' + new + ')')
    path.write_text(text)
options = json.loads((qdir/'options.json').read_text())
text = json.dumps(options, ensure_ascii=False)
for old, new in aliases.items():
    text = text.replace('(' + old + ')', '(' + new + ')')
dump(qdir/'options.json', json.loads(text))
subspecs = qdir/'subspecs'
subspecs.mkdir(exist_ok=True)
for p in WORK.iterdir():
    if p.is_file():
        shutil.copy2(p, subspecs/p.name)
for name in ('configs', '1_sliced_device_smt_encoding', '2_consistency_check', '3_branch_subspecs'):
    shutil.copytree(WORK/name, subspecs/name, dirs_exist_ok=True)
for name in ('stage4_plus', '4_plus_forwarding'):
    shutil.copytree(WORK/name, subspecs/name, dirs_exist_ok=True)
shutil.copytree(WORK/'4_final_subspecs', subspecs/'4_final_subspecs', dirs_exist_ok=True)
shutil.copy2(WORK/'symbolic_route.json', subspecs/'symbolic_route.json')

# Keep the regular refresh command reproducible, including all other questions.
refresh = (LIVE/'refresh_data.py').read_text()
needle = "    if 'field_level' not in report:\n"
assert needle in refresh
refresh = refresh.replace(needle,
    "    if entry.get('granularity') == 'encoded-fields':\n"
    "        report = {**report, **json.loads((source / 'encoded_view.json').read_text())}\n"
    + needle, 1)
(STAGE/'refresh_data.py').write_text(refresh)
registry = json.loads((LIVE/'questions/registry.json').read_text())
entry = next(x for x in registry['questions'] if x['id'] == 'q2')
entry.update(source=SOURCE, sourceVersion=VERSION, granularity='encoded-fields')
dump(STAGE/'questions/registry.json', registry)
spec = importlib.util.spec_from_file_location('encoded_refresh', STAGE/'refresh_data.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
question = module.build_question(entry)
data_text = (LIVE/'data.js').read_text()
data = json.loads(data_text.removeprefix('window.STUDY_DATA=').strip().removesuffix(';'))
data['cases']['q2'] = question
(STAGE/'data.js').write_text('window.STUDY_DATA=' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n')
for name in ('build_q2_data.py', 'key_subspec_english.py'):
    shutil.copy2(LIVE/name, STAGE/name)
english_reader = STAGE/'key_subspec_english.py'
english_reader.write_text(english_reader.read_text().replace(
    "(?=^Editability:|^Branch provenance:|^Constraint provenance:|",
    "(?=^Origin:|^Empty:|^Analysis scope:|^Editability:|^Branch provenance:|^Constraint provenance:|"))
subprocess.run([sys.executable, str(STAGE/'build_q2_data.py')], check=True)
english = (LIVE/'q2_english_ui.js').read_text()
assert 'speclens:q2:key-english:v1:' in english
(STAGE/'q2_english_ui.js').write_text(english.replace('speclens:q2:key-english:v1:', 'speclens:q2:key-english:encoded-20261214:'))
print('Prepared', STAGE, question['fieldCount'], 'fields', question['lineCount'], 'lines')
