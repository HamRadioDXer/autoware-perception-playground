from fastapi import APIRouter, Depends
from fastapi.responses import Response, FileResponse
from sqlalchemy.orm import Session
from ..config import Settings
from ..dependencies import get_app_settings, get_current_user, get_db, require_roles
from ..enums import Role
from ..models import User
from ..fusion_schemas import Empty, Parameters, RunRequest, Comparison, Overview
from ..services.fusion import FusionService
from ..services.perception import job_out
from ..services.common import audit
from ..fusion_stream import live_index, frame_packet

router = APIRouter(prefix="/sessions/{session_id}/fusion",tags=["fusion"])
student = require_roles(Role.STUDENT)


@router.post("/retry")
def retry(session_id:int,payload:Empty,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    from ..services.experiment import ExperimentService
    from ..errors import DomainValidationError
    from .serializers import session_out
    svc,s=context(session_id,db,user,settings)
    if not s.submission: raise DomainValidationError("SUBMISSION_REQUIRED","提交后才能创建关联补做")
    # Repeated requests return the already-created unfinished attempt.
    result=ExperimentService(settings).create_or_continue(db,user=user,experiment_code="EXP08",vehicle_code=s.vehicle.code if s.vehicle else None,retry_of_session_id=s.id, enrollment_id=s.enrollment_id)
    return session_out(result)


def context(sid,db,user,settings,edit=False):
    svc = FusionService(settings)
    return svc,svc.session(db,sid,user,edit=edit)


@router.get("",response_model=Overview)
def overview(session_id:int,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings);return svc.overview(db,s)


@router.post("/preset",response_model=Overview)
def preset(session_id:int,payload:Empty,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings,True);return svc.bind_preset(db,s,user)


@router.put("/parameters",response_model=Overview)
def parameters(session_id:int,payload:Parameters,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings,True);return svc.configure(db,s,payload.model_dump(),user)


@router.post("/runs",response_model=dict)
def run(session_id:int,payload:RunRequest,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings,True);return svc.run(db,s,payload.model_dump(),user)


@router.put("/comparison",response_model=Overview)
def comparison(session_id:int,payload:Comparison,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings,True);return svc.compare(db,s,payload.model_dump(),user)


@router.post("/jobs/{job_id}/cancel",response_model=dict)
def cancel(session_id:int,job_id:str,payload:Empty,db:Session=Depends(get_db),user:User=Depends(student),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings,True);j = svc.job(db,s,job_id)
    if j.status in ("QUEUED","RUNNING"):
        j.cancel_requested=True
        if j.status == "QUEUED":
            from ..perception_worker import PerceptionWorker
            PerceptionWorker(settings).fail(db,j,"CANCELLED","任务在开始前取消")
        audit(db,action="EXP08_JOB_CANCELLED",session_id=s.id,user_id=user.id,detail={"job_id":j.id});db.commit()
    return job_out(j)


@router.get("/jobs/{job_id}/frames",response_model=dict)
def index(session_id:int,job_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings);j = svc.job(db,s,job_id);live=live_index(settings,j)
    return {"status":j.status,"completed_frames":live["completed_frames"],"total_frames":live["total_frames"],"frames":[{k:f[k] for k in ("id","index","timestamp_ns")} for f in live["frames"]]}


@router.get("/jobs/{job_id}/log")
def job_log(session_id:int,job_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    svc,s=context(session_id,db,user,settings);j=svc.job(db,s,job_id)
    path=svc.root/"jobs"/j.id/"runtime.log"
    if path.is_file():
        with path.open("rb") as handle:
            handle.seek(max(0,path.stat().st_size-65536))
            text=handle.read(65536).decode("utf-8",errors="replace")
    else:
        text=j.error or "任务尚未产生运行日志"
    return Response(text,media_type="text/plain",headers={"Cache-Control":"private, no-store"})


@router.get("/jobs/{job_id}/frames/{frame_id}")
def frame(session_id:int,job_id:str,frame_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    svc,s = context(session_id,db,user,settings);j = svc.job(db,s,job_id)
    return Response(frame_packet(settings,j,frame_id),media_type="application/octet-stream",headers={"Cache-Control":"private, no-store"})


@router.get("/runs/{run_id}/download")
def download(session_id:int,run_id:str,db:Session=Depends(get_db),user:User=Depends(get_current_user),settings:Settings=Depends(get_app_settings)):
    import json
    from pathlib import Path
    svc,s=context(session_id,db,user,settings);r=svc.run_record(db,s,run_id)
    svc.hashes(r.snapshot_json["file_hashes"])
    from ..services.fusion import run_out
    frames=[]
    for item in r.snapshot_json["frames"]:
        value=json.loads(Path(item["path"]).read_text())
        # Binary assets stay behind authenticated frame endpoints. Do not expose server paths.
        value.pop("resources",None)
        frames.append(value)
    result={"run":run_out(r),"algorithm_identity":r.snapshot_json.get("identity",{}),"frames":frames}
    return Response(json.dumps(result,ensure_ascii=False,indent=2),media_type="application/json",headers={"Content-Disposition":f'attachment; filename="EXP08-{r.id}.json"'})
