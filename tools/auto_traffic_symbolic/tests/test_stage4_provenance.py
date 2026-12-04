from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from forwarding.provenance import attach_stage4_provenance, render_stage4_provenance

class Stage4ProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        stage3=self.root/'stage3.json';stage3.write_text(json.dumps({'scope':{'k':1}}))
        self.sha=hashlib.sha256(stage3.read_bytes()).hexdigest()
        field=dict(config='Config_b_flag',constraint='Config_b_flag',unrestricted=False)
        branch=dict(router='b',candidate_id='b1',fields=[field],lines=[])
        self.result=dict(source_report=str(stage3),source_report_sha256=self.sha,
                         paths=[dict(network_device_contexts={'b':dict(branches=[branch])})])
        self.report=dict(status='PASS',source_sha256=self.sha,scope={'k':1},lines=[],fields=[dict(
            target='Config_b_flag',config_owner='b',constraint='Config_b_flag',sources=[dict(
                router='b',candidate_id='b1',formula='Config_b_flag',branch_name='b-x',provenance_id='p1')])])
        self.file=self.root/'stage4.json'

    def test_original_contract_is_preserved_and_linked(self):
        self.file.write_text(json.dumps(self.report));before=deepcopy(self.result)
        attach_stage4_provenance(self.result,self.file)
        b=self.result['paths'][0]['network_device_contexts']['b']['branches'][0]
        self.assertEqual(b['fields'],before['paths'][0]['network_device_contexts']['b']['branches'][0]['fields'])
        self.assertEqual(b['stage4_provenance'][0]['source_branch_name'],'b-x')
        self.assertFalse(self.result['subspecs_recomputed'])
        text=render_stage4_provenance(b['stage4_provenance'])
        self.assertIn('Source branch: b-x',text)
        self.assertIn('Original branch contract:\nConfig_b_flag',text)
        self.assertIn('not the path-local intersection',text)

    def test_stale_intersection_is_rejected(self):
        self.report['source_sha256']='old';self.file.write_text(json.dumps(self.report))
        with self.assertRaisesRegex(ValueError,'current Stage 3'):
            attach_stage4_provenance(self.result,self.file)

    def test_changed_branch_formula_is_rejected(self):
        self.report['fields'][0]['sources'][0]['formula']='true'
        self.file.write_text(json.dumps(self.report))
        with self.assertRaisesRegex(ValueError,'changed Stage 4 branch source'):
            attach_stage4_provenance(self.result,self.file)

if __name__=='__main__':unittest.main()
