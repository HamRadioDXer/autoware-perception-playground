from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from ..config import Settings
from ..dependencies import get_app_settings, get_current_user, get_db, require_roles
from ..enums import Role
from ..models import User, Submission
from ..sensor_config_schemas import WorkspaceUpdate, OperationRequest, AssessmentRequest, Empty
from ..services.sensor_config import SensorConfigurationService, operation_out
from ..services.common import audit
from ..errors import NotFoundError, ConflictError
from .serializers import session_out

router = APIRouter(prefix="/sessions/{session_id}/sensor-config", tags=["sensor-config"])
student = require_roles(Role.STUDENT)

def context(sid, db, user, settings, edit=False):
    service = SensorConfigurationService(settings)
    return service, service.session(db, sid, user, edit)

@router.get("", response_model=dict)
def overview(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    result = svc.overview(db, s)
    result["can_edit"] = result["can_edit"] and user.role == "student"
    return result

@router.put("/workspace", response_model=dict)
def workspace(session_id: int, payload: WorkspaceUpdate, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.save_workspace(db, s, payload.model_dump(), user)

def enqueue(action):
    def endpoint(session_id: int, payload: OperationRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
        svc, s = context(session_id, db, user, settings, True)
        return svc.queue_operation(db, s, payload.sensor, action, payload.version, user)
    endpoint.__name__ = "sensor_config_" + action
    return endpoint

for action in ("baseline", "apply", "restore"):
    router.add_api_route("/" + action, enqueue(action), methods=["POST"], response_model=dict)

@router.get("/operations", response_model=list[dict])
def operations(session_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return [operation_out(o) for o in svc.operations(db, s)]

@router.get("/operations/{operation_id}", response_model=dict)
def operation(session_id: int, operation_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    return operation_out(svc.operation(db, s, operation_id))

@router.post("/operations/{operation_id}/cancel", response_model=dict)
def cancel(session_id: int, operation_id: str, payload: Empty, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.cancel(db, s, operation_id, user)

@router.post("/assessment", response_model=dict)
def assess(session_id: int, payload: AssessmentRequest, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings, True)
    return svc.assess(db, s, payload.version, user)

@router.get("/artifacts", response_model=list[dict])
def artifacts(session_id: int, operation_id: str | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    rows = [svc.operation(db, s, operation_id)] if operation_id else svc.operations(db, s)
    return [{**{k: v for k, v in item.items() if k != "path"}, "operation_id": o.id,
             "url": f"/api/v1/sessions/{session_id}/sensor-config/operations/{o.id}/artifacts/{item['id']}"}
            for o in rows for item in o.result_json.get("artifacts", [])]

@router.get("/operations/{operation_id}/artifacts/{artifact_id}")
def artifact(session_id: int, operation_id: str, artifact_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user), settings: Settings = Depends(get_app_settings)):
    svc, s = context(session_id, db, user, settings)
    o = svc.operation(db, s, operation_id)
    item = next((x for x in o.result_json.get("artifacts", []) if x["id"] == artifact_id), None)
    if item is None: raise NotFoundError("材料不存在")
    path, digest = svc._artifact(o, item)
    if digest != item["sha256"]: raise ConflictError("MATERIAL_CHANGED", "材料哈希发生变化")
    return FileResponse(path, filename=path.name, headers={"Cache-Control": "private, no-store"})

@router.post("/retry", response_model=dict)
def retry(session_id: int, payload: Empty, db: Session = Depends(get_db), user: User = Depends(student), settings: Settings = Depends(get_app_settings)):
    svc, previous = context(session_id, db, user, settings)
    from ..services.experiment import ExperimentService
    from sqlalchemy import select
    existing = list(db.scalars(select(Submission).where(Submission.session_id == previous.id)))
    if not existing: raise ConflictError("SUBMISSION_REQUIRED", "当前实验尚未提交，请继续当前实验")
    new = ExperimentService(settings).create_or_continue(db, experiment_code="EXP02", vehicle_code=previous.vehicle.code if previous.vehicle else None, user=user, retry_of_session_id=previous.id, enrollment_id=previous.enrollment_id)
    from ..services.calibration import latest_evidence
    from ..services.evidence import EvidenceService
    if latest_evidence(db, new.id, "SENSOR_CONFIG_RETRY") is None:
        EvidenceService.create(db, session_id=new.id, evidence_type="SENSOR_CONFIG_RETRY", source="platform", data={"previous_session_id": previous.id})
        audit(db, action="SENSOR_CONFIG_RETRY", user_id=user.id, session_id=new.id, detail={"previous_session_id": previous.id})
        db.commit()
    return session_out(new)
