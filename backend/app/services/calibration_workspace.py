from __future__ import annotations
import hashlib, secrets
from datetime import datetime, timedelta, timezone
from ..models import CalibrationWorkspace
from ..errors import ConflictError, DomainValidationError
from .calibration import CalibrationService, lock_session
from .common import audit


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def active(w):
    return bool(w.editor_token_hash and w.editor_expires_at and aware(w.editor_expires_at) > datetime.now(timezone.utc))


def workspace(db, session, create=False):
    w = db.get(CalibrationWorkspace, session.id)
    if w is None:
        from .calibration import latest_evidence
        evidence = latest_evidence(db, session.id, 'CALIBRATION_SELECTION')
        selected = evidence.json_data if evidence and evidence.json_data.get('revision') == session.revision else {}
        w = CalibrationWorkspace(session_id=session.id, version=1, dataset_id=selected.get('dataset_id'),
            frame_ids=selected.get('frame_ids', []), step='select' if selected else 'configure')
        if create:
            db.add(w); db.flush()
    return w


def public_workspace(db, session):
    w = workspace(db, session)
    from .calibration import latest_evidence
    e = latest_evidence(db, session.id, 'CALIBRATION_SELECTION')
    selection = e.json_data if e and e.json_data.get('revision') == session.revision else {}
    synced = selection.get('dataset_id') == w.dataset_id and sorted(selection.get('frame_ids', [])) == sorted(w.frame_ids)
    return dict(version=w.version, dataset_id=w.dataset_id, step=w.step, frame_ids=w.frame_ids,
        needs_sync=bool((w.dataset_id or selection.get('dataset_id')) and not synced), editor_kind=w.editor_kind if active(w) else None,
        editor_expires_at=aware(w.editor_expires_at).isoformat() if active(w) else None)


def validate_token(w, token):
    if not token:
        raise ConflictError('EDITOR_REQUIRED', '请使用新版 Web 或客户端领取编辑权后再操作')
    if not active(w) or not secrets.compare_digest(w.editor_token_hash or '', hashlib.sha256(token.encode()).hexdigest()):
        raise ConflictError('EDITOR_EXPIRED', '编辑权已释放或过期；本地草稿保留，请重新领取并载入服务器状态')


def require_editor(db, session, recheck=False):
    """HTTP mutation guard. Trusted worker calls have no browser/editor context."""
    request = db.info.get('http_request')
    if request is None: return
    w = workspace(db, session, True)
    validate_token(w, request.headers.get('X-Calibration-Editor'))
    key = f'calibration_guard_{session.id}'
    if key in db.info:
        if w.version != db.info[key]:
            raise ConflictError('WORKSPACE_CHANGED', '实验已在另一端更新，请刷新后重新操作')
        return
    try: version = int(request.headers.get('X-Calibration-Version', ''))
    except ValueError: version = -1
    if version != w.version:
        raise ConflictError('WORKSPACE_CHANGED', '实验已有更新；草稿未覆盖，请刷新后重新操作', {'version': w.version})
    w.version += 1
    db.info[key] = w.version
    response = db.info.get('http_response')
    if response is not None: response.headers['X-Calibration-Version'] = str(w.version)


def acquire(db, session, kind, user):
    w = workspace(db, session, True)
    if active(w):
        raise ConflictError('EDITOR_BUSY', '当前实验正在由另一端编辑，请在该端释放编辑权或等待到期', public_workspace(db, session))
    token = secrets.token_urlsafe(32)
    w.editor_kind, w.editor_token_hash = kind, hashlib.sha256(token.encode()).hexdigest()
    w.editor_expires_at = datetime.now(timezone.utc) + timedelta(seconds=60)
    audit(db, action='CALIBRATION_EDITOR_ACQUIRED', user_id=user.id, session_id=session.id, detail={'kind': kind})
    db.commit()
    return {**public_workspace(db, session), 'editor_token': token}


def renew_or_release(db, session, token, release, user):
    w = workspace(db, session, True)
    validate_token(w, token)
    if release:
        w.editor_token_hash = w.editor_kind = w.editor_expires_at = None
        audit(db, action='CALIBRATION_EDITOR_RELEASED', user_id=user.id, session_id=session.id)
    else: w.editor_expires_at = datetime.now(timezone.utc) + timedelta(seconds=60)
    db.commit()
    return public_workspace(db, session)


def save_workspace(db, session, data, service, user):
    service.idle(db, session)
    w = workspace(db, session, True)
    did, ids = data['dataset_id'], data['frame_ids']
    if len(set(ids)) != len(ids): raise DomainValidationError('DUPLICATE_FRAMES', '精选帧不可重复')
    if did:
        ds = service.dataset(db, session, did)
        frames = {f['id']: f for f in ds.inspection_json.get('frames', [])}
        if any(i not in frames or frames[i]['split'] != 'train' or not frames[i]['detected'] for i in ids):
            raise DomainValidationError('INVALID_TRAIN_FRAMES', '只能精选当前数据集有效训练帧')
        if len({frames[i]['sha256'] for i in ids}) != len(ids):
            raise DomainValidationError('DUPLICATE_FRAMES', '重复图像不能加入精选')
    elif ids: raise DomainValidationError('DATASET_REQUIRED', '请先选择数据集')
    w.dataset_id, w.frame_ids, w.step = did, sorted(ids), data['step']
    audit(db, action='CALIBRATION_DRAFT_SAVED', user_id=user.id, session_id=session.id,
          detail={'dataset_id': did, 'frame_count': len(ids), 'version': w.version})
    db.commit()
    return public_workspace(db, session)


def assert_synchronized(db, session):
    w = db.get(CalibrationWorkspace, session.id)
    if w is not None and public_workspace(db, session)['needs_sync']:
        raise ConflictError('DRAFT_NOT_SYNCED', '精选草稿或数据集已变化，请同步精选并重新标定后提交')
