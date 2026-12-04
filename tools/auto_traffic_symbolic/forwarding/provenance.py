"""Link original branch contracts to Stage 4 intersection provenance, without solving."""
import hashlib
import json
from pathlib import Path


def render_stage4_provenance(records):
    """Readable sibling of the lossless JSON, with both formula scopes clear."""
    lines = ['STAGE 4 CONTRACT PROVENANCE',
             'Original branch formula -> original whole-network Stage 4 intersection.',
             'The Stage 4 formula below is a reference, not the path-local intersection.', '']
    for record in records:
        lines.extend([
            f"Level: {record['level']}", f"Target: {record['target']}",
            f"Configuration owner: {record['config_owner']}",
            f"Source branch: {record['source_branch_name']}",
            f"Provenance ID: {record['source_provenance_id']}",
            'Original branch contract:', record['source_formula'],
            'Original Stage 4 intersection:', record['final_constraint'], '',
        ])
    return '\n'.join(lines) + '\n'


def attach_stage4_provenance(result, report_path):
    report_path=Path(report_path)
    raw=report_path.read_bytes()
    report=json.loads(raw)
    if report.get('status')!='PASS':
        raise ValueError('Stage 4 must have status PASS')
    if report.get('source_sha256')!=result['source_report_sha256']:
        raise ValueError('Stage 4 was not computed from the current Stage 3 report')
    stage3_raw=Path(result['source_report']).read_bytes()
    if hashlib.sha256(stage3_raw).hexdigest()!=result['source_report_sha256']:
        raise ValueError('Stage 3 changed during path organization')
    stage3=json.loads(stage3_raw)
    if report.get('scope')!=stage3.get('scope'):
        raise ValueError('Stage 3/4 scopes do not match')
    links={}
    for level,key in [('field','fields'),('line','lines')]:
        for item in report[key]:
            for source in item['sources']:
                identity=(source['router'],source['candidate_id'],level,item['target'])
                record=dict(level=level,target=item['target'],config_owner=item['config_owner'],
                    final_constraint=item['constraint'],source_formula=source['formula'],
                    source_branch_name=source['branch_name'],
                    source_provenance_id=source['provenance_id'])
                if identity in links and links[identity]!=record:
                    raise ValueError(f'Ambiguous Stage 4 provenance: {identity}')
                links[identity]=record
    for path in result['paths']:
        for context in path['network_device_contexts'].values():
            for branch in context['branches']:
                provenance=[]
                for level,key,target in [('field','fields','config'),('line','lines','line_group')]:
                    for item in branch[key]:
                        identity=(branch['router'],branch['candidate_id'],level,item[target])
                        source=links.get(identity)
                        if source is None or source['source_formula']!=item['constraint']:
                            raise ValueError(f'Missing or changed Stage 4 branch source: {identity}')
                        provenance.append(source)
                branch['stage4_provenance']=provenance
    result['source_stage4_report']=str(report_path.resolve())
    result['source_stage4_sha256']=hashlib.sha256(raw).hexdigest()
    result['operation']='reorganize-existing-branch-contracts-by-path'
    result['subspecs_recomputed']=False
    return result
