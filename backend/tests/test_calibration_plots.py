import json
import math
from pathlib import Path

import numpy as np
import pytest

from app.errors import ConflictError
from app.models import CalibrationJob, User, Student
from app.security import hash_password
from app.services.calibration import file_hash
from app.services.calibration_plots import chart_statistics, histogram
from test_calibration import env, completed


def report_camera():
    return {'poses': [{'timestamp': 0}, {'timestamp': 1}],
            'reprojection': {'errors': [[1., 0.], [0., 2.], [3., 4.]], 'view_index': [0, 0, 1]},
            'polar_error': [[10., 1.], [20., 2.], [30., 5.]],
            'azimuthal_error': [[-180., 1.], [0., 2.], [180., 5.]]}


def validation():
    return {'frames': [{'frame_id': 40, 'success': True, 'corner_count': 2, 'residuals': [[0.3, 0.4], [0.6, 0.8]], 'rms': math.sqrt(.625)},
                       {'frame_id': 41, 'success': False, 'error': 'Pose initialization failed'}]}


def test_all_observations_counted_common_bins_and_rms():
    data = chart_statistics(report_camera(), validation())
    dist = data['distributions']
    assert dist['training']['edges'] == dist['validation']['edges']
    assert sum(dist['training']['counts']) == 3
    assert sum(dist['validation']['counts']) == 2
    assert dist['training_summary']['rms'] == pytest.approx(math.sqrt(10))
    assert dist['training_summary']['maximum'] == 5
    assert dist['validation_summary']['rms'] == pytest.approx(math.sqrt(.625))
    for key in ('polar', 'azimuthal'):
        hist = data[key]['histogram']
        assert len(hist['counts']) == 30 and len(hist['edges']) == 31
        assert sum(hist['counts']) == 3
        assert hist['counts'][0] == hist['counts'][-1] == 1


def test_sampling_spans_the_entire_report_and_preserves_worst_error():
    camera = report_camera()
    n = 7593
    camera['reprojection'] = {'errors': [[.3, .4]] * n, 'view_index': [0] * n}
    camera['reprojection']['errors'][7011] = [12., 0.]
    camera['polar_error'] = [[i / n * 60, .5] for i in range(n)]
    camera['polar_error'][7011][1] = 12.
    result = chart_statistics(camera, validation())
    assert len(result['residuals']) <= 3000 and [12., 0.] in result['residuals']
    assert sum(result['distributions']['training']['counts']) == n
    assert result['distributions']['training_summary']['maximum'] == 12
    assert sum(result['polar']['histogram']['counts']) == n
    assert max(row[1] for row in result['polar']['points']) == 12
    assert result['polar']['points'][-1] == camera['polar_error'][-1]
    assert result == chart_statistics(camera, validation())


def test_empty_constant_and_legacy_distributions_are_explicit():
    h = histogram(np.array([5.] * 9))
    assert sum(h['counts']) == 9 and h['edges'][-1] > h['edges'][0]
    camera = report_camera()
    del camera['polar_error']
    data = chart_statistics(camera, {'frames': [{'success': True, 'corner_count': 10, 'rms': .5}]})
    assert not data['polar']['available'] and data['polar']['reason']
    assert data['polar']['histogram']['sample_count'] == 0
    assert not data['distributions']['validation_available']
    assert data['distributions']['validation_summary']['rms'] is None
    camera['azimuthal_error'] = [[float('nan'), 1]]
    assert not chart_statistics(camera, validation())['azimuthal']['available']


@pytest.mark.parametrize('mutation', ['nonfinite', 'wrong_shape', 'mismatched_index', 'invalid_index'])
def test_invalid_residuals_cannot_be_plotted_as_valid(mutation):
    camera = report_camera()
    if mutation == 'nonfinite': camera['reprojection']['errors'][0][0] = float('inf')
    if mutation == 'wrong_shape': camera['reprojection']['errors'][0] = [1]
    if mutation == 'mismatched_index': camera['reprojection']['view_index'].pop()
    if mutation == 'invalid_index': camera['reprojection']['view_index'][0] = 42
    with pytest.raises(ConflictError): chart_statistics(camera, validation())


def test_plots_api_permissions_integrity_and_original_frame_mapping(env):
    client, app, settings, sid, headers, teacher = env
    base, _, jid = completed(env)
    with app.state.session_factory() as db:
        job = db.get(CalibrationJob, jid)
        result = dict(job.result_json)
        for key, content in [('report_data', {'cameras': [report_camera()]}), ('validation', validation())]:
            path = Path(result['artifacts'][key]); path.write_text(json.dumps(content))
        result['file_hashes'] = {path: file_hash(Path(path)) for path in result['artifacts'].values()}
        job.result_json = result
        user = User(username='plot-other', display_name='other', role='student', enabled=True, password_hash=hash_password('Other123!'))
        db.add(user); db.flush(); db.add(Student(user_id=user.id, student_no='plot-other')); db.commit()
    url = base + f'/jobs/{jid}/plots'
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert [row['frame_id'] for row in payload['training']] == [0, 1]
    assert payload['training'][1]['rms'] == 5
    assert payload['validation'][1]['error'] == 'Pose initialization failed'
    assert sum(payload['polar']['histogram']['counts']) == 3
    assert client.get(url, headers=teacher).json() == payload
    token = client.post('/api/v1/auth/login', json={'username':'plot-other', 'password':'Other123!'}).json()['access_token']
    assert client.get(url, headers={'Authorization':'Bearer ' + token}).status_code == 403
    assert client.get(url).status_code == 401
    Path(result['artifacts']['report_data']).write_text('{}')
    changed = client.get(url, headers=headers)
    assert changed.status_code == 422 and changed.json()['code'] == 'ARTIFACT_CHANGED'
