import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forwarding.output import write_path_subspecs
from utils.util_file import load_field_level_subspecs_from_file, load_line_level_subspecs_from_file


class PathFilesTest(unittest.TestCase):
    def test_repeated_device_branches_are_separate_and_native_format_roundtrips(self):
        def branch(name, constraint):
            return dict(router='d', branch_name=name, candidate_id=name, guard_smt='true',
                seed_file='seed.smt2', seed_sha256='hash', fields=[dict(config='Config_x_action',
                constraint=constraint, unrestricted=constraint=='true')], lines=[])
        result=dict(flow_id='F', destination='5.5.5.5/32', source_report='stage3',
            source_report_sha256='hash', association_complete=True, paths=[
            dict(path=['d','d'], outcome='LOOP', condition_smt='true',
                 branches=[branch('first','Config_x_action'),branch('second','true')])])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            write_path_subspecs(result,root)
            index=json.loads((root/'index.json').read_text())
            devices=index['paths'][0]['devices']
            self.assertNotEqual(devices[0]['branch_file'],devices[1]['branch_file'])
            self.assertEqual(load_field_level_subspecs_from_file(root/devices[0]['field_subspecs']),
                             {'Config_x_action':['Config_x_action']})
            self.assertEqual(load_field_level_subspecs_from_file(root/devices[1]['field_subspecs']),
                             {'Config_x_action':['empty']})
            self.assertEqual(load_line_level_subspecs_from_file(root/devices[0]['line_subspecs']),{})
            self.assertEqual(json.loads((root/devices[1]['branch_file']).read_text())['candidate_id'],'second')

    def test_actual_seed_is_copied_and_stale_seed_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); seeds=root/'stage2'; seeds.mkdir()
            content=b'; actual seed\n(assert true)\n'
            (seeds/'seed.smt2').write_bytes(content)
            branch=dict(router='x',branch_name='x',candidate_id='x',guard_smt='true',
                seed_file='seed.smt2',seed_sha256=hashlib.sha256(content).hexdigest(),fields=[],lines=[])
            result=dict(flow_id='F',destination='5.5.5.5/32',source_report='stage3',
                source_report_sha256='hash',association_complete=True,
                source_consistency_directory=str(seeds),paths=[dict(path=['x'],
                condition_smt='true',outcome='DELIVERED',branches=[branch])])
            write_path_subspecs(result,root/'stage4_plus')
            index=json.loads((root/'stage4_plus/index.json').read_text())
            ref=index['paths'][0]['devices'][0]
            self.assertEqual((root/'stage4_plus'/ref['seed_file']).read_bytes(),content)
            self.assertTrue((root/'stage4_plus'/index['paths'][0]['path_file']).is_file())
            (seeds/'seed.smt2').write_text('changed')
            with self.assertRaisesRegex(ValueError,'stale seed'):
                write_path_subspecs(result,root/'other_output')

if __name__=='__main__': unittest.main()
