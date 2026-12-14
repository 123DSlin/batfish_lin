"""Install the validated Q2 snapshot, retaining the former question and shared files."""
import hashlib
import json
from pathlib import Path
import shutil

RUN = Path(__file__).resolve().parent
STAGE = RUN/'study'
LIVE = Path('/Users/linyaxuan/codes/Traffic/Userstudy /userstudy_1')
BACKUP = LIVE/'q2_encoded_fields_backup_20261214'
SOURCE = LIVE/'sources/q2_encoded_fields_20261214/q1'
SHARED = ('refresh_data.py', 'key_subspec_english.py', 'q2_english_ui.js', 'data.js',
          'q2_path_data.js', 'questions/registry.json', 'questions/q2.json')
assert json.loads((RUN/'validation.json').read_text())['status'] == 'PASS'
assert not BACKUP.exists() and not SOURCE.exists()
old_data = json.loads((LIVE/'data.js').read_text().removeprefix('window.STUDY_DATA=').strip().removesuffix(';'))
new_data = json.loads((STAGE/'data.js').read_text().removeprefix('window.STUDY_DATA=').strip().removesuffix(';'))
assert {k:v for k,v in old_data['cases'].items() if k != 'q2'} == {k:v for k,v in new_data['cases'].items() if k != 'q2'}
old_registry = json.loads((LIVE/'questions/registry.json').read_text())
new_registry = json.loads((STAGE/'questions/registry.json').read_text())
assert [x for x in old_registry['questions'] if x['id'] != 'q2'] == [x for x in new_registry['questions'] if x['id'] != 'q2']
BACKUP.mkdir()
hashes = {}
for name in SHARED:
    p = LIVE/name
    hashes[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    (BACKUP/name).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, BACKUP/name)
(BACKUP/'original_hashes.json').write_text(json.dumps(hashes, indent=2)+'\n')
shutil.copytree(RUN/'work', SOURCE)
(LIVE/'questions/q2').rename(BACKUP/'q2_content')
try:
    shutil.copytree(STAGE/'questions/q2', LIVE/'questions/q2')
    for name in SHARED:
        shutil.copy2(STAGE/name, LIVE/name)
except Exception:
    # Keep any partial result for inspection and restore the active question.
    if (LIVE/'questions/q2').exists():
        (LIVE/'questions/q2').rename(BACKUP/'partial_install')
    (BACKUP/'q2_content').rename(LIVE/'questions/q2')
    for name in SHARED:
        shutil.copy2(BACKUP/name, LIVE/name)
    raise
result = dict(status='PASS', live=str(LIVE), source=str(SOURCE), backup=str(BACKUP),
              granularity='encoded-fields', installed_files={name:hashlib.sha256((LIVE/name).read_bytes()).hexdigest() for name in SHARED})
(RUN/'installation.json').write_text(json.dumps(result, indent=2)+'\n')
print(json.dumps(result, indent=2))
