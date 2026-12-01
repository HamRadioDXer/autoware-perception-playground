"""EXP08 server-owned evidence, immutable runs and versioned acceptance."""
import copy
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from ..models import Evidence, ExperimentSession, PerceptionDataset, PerceptionJob, PerceptionRun, StudentAnswer
from ..errors import ConflictError, DomainValidationError, NotFoundError
from ..fusion_course import NODES, defaults, validate_parameters
from ..fusion_metrics import quality_ratios
from ..calibration_runtime import sha256_file
from .perception import PerceptionService, job_out
from .calibration import frozen_course, public_course, latest_evidence, lock_session, safe_path
from .common import audit, sha256_json
from .evidence import EvidenceService


def run_out(r):
    x = r.snapshot_json
    return {"id": r.id, "job_id": r.job_id, "dataset_id": r.dataset_id, "revision": r.revision, "kind": r.kind,
        "created_at": (r.created_at.replace(tzinfo=timezone.utc) if r.created_at.tzinfo is None else r.created_at).isoformat(), "node": x["node"], "parameters": x["parameters"],
        "frame_ids": x["frame_ids"], "metrics": x.get("metrics"), "elapsed_sec": x.get("elapsed_sec"), "evidence_id": r.evidence_id}


class FusionService(PerceptionService):
    def session(self, db, sid, user, edit=False):
        from .experiment import ExperimentService
        if edit: lock_session(db, sid)
        s = ExperimentService.get(db, sid, user)
        if s.experiment_code != "EXP08": raise NotFoundError("该接口仅用于 EXP08")
        if edit: ExperimentService._ensure_editable(s)
        return s

    def revision(self, s, expected):
        if s.revision != expected: raise ConflictError("VERSION_CONFLICT", "页面参数已过期，请重新载入；未保存的草稿仍保留")

    def parameters(self, db, s): return self.evidence_data(db, s, "FUSION_PARAMETERS")

    def comparisons(self, db, s):
        return [{**e.json_data, "evidence_id": e.id} for e in db.scalars(select(Evidence).where(Evidence.session_id == s.id, Evidence.evidence_type == "FUSION_COMPARISON").order_by(Evidence.id))]

    def bind_preset(self, db, s, user):
        self.idle(db,s)
        if self.parameters(db,s): return self.overview(db,s)
        c = frozen_course(db,s,self.settings)
        path = self.root/"fusion/preset/manifest.json"
        if not path.is_file(): raise DomainValidationError("DATASET_NOT_READY", "课程数据尚在准备中")
        if c.get("manifest_sha256") != sha256_file(path): raise DomainValidationError("COURSE_DATA_CHANGED", "数据与领取时课程不一致，请领取新实验")
        manifest = json.loads(path.read_text()); self.hashes(manifest["file_hashes"])
        ds = PerceptionDataset(id=uuid.uuid4().hex, session_id=s.id, name="KITTI 连续融合片段 · 354 帧", source="fusion_preset", status="READY", manifest_json=manifest)
        db.add(ds); db.flush()
        value = {"dataset_id": ds.id, "values": defaults(c)}
        s.revision += 1
        ev = EvidenceService.create(db,session_id=s.id,evidence_type="FUSION_PARAMETERS",source="fusion_service",data={**value,"revision":s.revision})
        self.finish(db,s,"data",ev)
        audit(db,action="EXP08_DATA_BOUND",session_id=s.id,user_id=user.id,detail={"dataset_id":ds.id})
        db.commit()
        return self.overview(db,s)

    def configure(self, db, s, request, user):
        self.revision(s,request["revision"]); self.idle(db,s)
        current = self.parameters(db,s)
        if not current: raise DomainValidationError("DATASET_REQUIRED", "请先选择课程数据")
        try: value = validate_parameters(request["values"], frozen_course(db,s,self.settings))
        except ValueError as e: raise DomainValidationError("INVALID_PARAMETERS",str(e)) from e
        if current["values"] == value: return self.overview(db,s)
        changed = {k for k in NODES if current["values"][k] != value[k]}
        self.reset(s, changed | {"submit"})
        EvidenceService.create(db,session_id=s.id,evidence_type="FUSION_PARAMETERS",source="student",data={"dataset_id":current["dataset_id"],"values":value,"revision":s.revision})
        self.refresh_steps(db,s)
        audit(db,action="EXP08_PARAMETERS",session_id=s.id,user_id=user.id,detail={"nodes":sorted(changed),"revision":s.revision})
        db.commit(); return self.overview(db,s)

    def run(self, db, s, request, user):
        self.revision(s,request["revision"]); self.idle(db,s)
        p = self.parameters(db,s); c = frozen_course(db,s,self.settings)
        if not p: raise DomainValidationError("DATASET_REQUIRED","请先选择课程数据")
        ds = self.dataset(db,s,p["dataset_id"])
        assess = request["kind"] == "FUSION_ASSESS"
        values = defaults(c) if request["baseline"] else p["values"]
        if c.get("release"):
            from ..fusion_course import runtime_files
            if c["release"]["runtime_files"] != runtime_files(self.settings): raise DomainValidationError("ALGORITHM_CHANGED","算法或模型与冻结参考不同，请发布新课程版本并创建新实验")
        if assess and (not c.get("release") or request["baseline"] or request["node"] != "prediction" or request["mode"] != "clip" or request.get("frame_id") or values["prediction"]["horizon"] != 3):
            raise DomainValidationError("ASSESSMENT_NOT_READY","正式验收需要已发布实测参考、当前完整链路和 3 秒预测时长")
        if request["mode"] == "frame" and request["node"] in ("tracking","prediction"):
            raise DomainValidationError("CONTINUOUS_INPUT_REQUIRED","跟踪和预测必须使用完整连续片段")
        frames = [f for f in ds.manifest_json["frames"] if f["split"] == ("evaluation" if assess else "practice")]
        if request["mode"] == "frame": frames = [f for f in frames if f["id"] == request.get("frame_id")]
        elif request.get("frame_id"): raise DomainValidationError("UNEXPECTED_FRAME","完整片段不能指定单帧")
        if not frames: raise DomainValidationError("FRAME_NOT_FOUND","没有符合条件的帧")
        self.hashes(ds.manifest_json["file_hashes"])
        manifest = self.root/"fusion/preset/manifest.json"
        if sha256_file(manifest) != c["manifest_sha256"]: raise DomainValidationError("MATERIAL_CHANGED","课程清单变化")
        model_files = [self.settings.perception_model_root/f"{part}_centerpoint_tiny.onnx" for part in ("pts_voxel_encoder","pts_backbone_neck_head")]
        model_hashes = {path.name:sha256_file(path) for path in model_files}
        if c.get("release") and model_hashes != c["release"]["model_hashes"]: raise DomainValidationError("MODEL_CHANGED","CenterPoint 权重与冻结课程不一致")
        yolo = self.settings.vision_model_root/"yolo26n.pt"
        yolo_hash = sha256_file(yolo)
        if yolo_hash != "9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef": raise DomainValidationError("MODEL_CHANGED","YOLO26n 与固定课程权重不一致")
        source_manifest = Path(__file__).resolve().parents[3]/"fusion_ws/sources.json"
        if not source_manifest.is_file(): raise DomainValidationError("NATIVE_NOT_BUILT","请先构建 EXP08 原生教学节点")
        payload = {"kind":request["kind"],"experiment_code":"EXP08","node":request["node"],"source":"kitti_offline",
            "parameters":values,"course":c,"frames":frames,"dataset_digest":sha256_json(ds.manifest_json),
            "file_hashes":{**ds.manifest_json["file_hashes"],str(manifest):c["manifest_sha256"]},
            "truth_path":ds.manifest_json["truth_path"],"model_hashes":model_hashes,"yolo_model":str(yolo),"yolo_sha256":yolo_hash,
            "vision_python":self.settings.vision_python,"fusion_root":str(self.root/"fusion"),"source_manifest_sha256":sha256_file(source_manifest)}
        if assess:
            for step in s.steps:
                if step.step_code == "submit": step.status, step.evidence_id, step.completed_at = "PENDING",None,None
            s.status = "RUNNING"
        job = PerceptionJob(id=uuid.uuid4().hex,session_id=s.id,dataset_id=ds.id,kind=request["kind"],status="QUEUED",revision=s.revision,payload_json=payload,result_json={},stage="等待单任务计算队列",progress=0)
        db.add(job);db.flush()
        audit(db,action="EXP08_JOB_QUEUED",session_id=s.id,user_id=user.id,detail={"job_id":job.id,"node":request["node"]})
        db.commit();return job_out(job)

    def complete_job(self, db, j, result):
        lock_session(db,j.session_id); s = db.get(ExperimentSession,j.session_id)
        if s.submission or s.revision != j.revision or j.cancel_requested: raise DomainValidationError("STALE_JOB","任务已取消或输入版本失效")
        expected = [f["id"] for f in j.payload_json["frames"]]
        if not result.get("completed") or result.get("frame_ids") != expected or result.get("parameters") != j.payload_json["parameters"] or result.get("dataset_digest") != j.payload_json["dataset_digest"] or [f["id"] for f in result.get("frames",[])] != expected:
            raise DomainValidationError("INCOMPLETE_RESULT","算法输出缺帧或输入不一致，不能计分")
        self.hashes(result["file_hashes"])
        for record in result["frames"]:
            path = safe_path(self.root/"jobs"/j.id, record["path"])
            if result["file_hashes"].get(str(path)) != record["sha256"]: raise DomainValidationError("UNBOUND_FRAME","帧未绑定输出材料")
            data = json.loads(path.read_text())
            if data.get("frame_id") != record["id"] or any(key not in data for key in ("detections","boxes","fused","tracks","tracks_world","resources")):
                raise DomainValidationError("INCOMPLETE_FRAME","同步帧不完整")
        if j.kind == "FUSION_ASSESS":
            from ..fusion_metrics import evaluate
            # Independently compute metrics in the backend from saved outputs, not a caller's score.
            manifest = self.dataset(db,s,j.dataset_id).manifest_json
            metrics = evaluate(j.payload_json["frames"],[json.loads(Path(f["path"]).read_text()) for f in result["frames"]],json.loads(Path(manifest["truth_path"]).read_text()))
            result = {**result,"metrics":metrics}
        ev = EvidenceService.create(db,session_id=s.id,evidence_type="FUSION_RUN",source="fusion_worker",data={"job_id":j.id,"revision":j.revision,"result_sha256":sha256_json(result)})
        run = PerceptionRun(id=uuid.uuid4().hex,session_id=s.id,dataset_id=j.dataset_id,job_id=j.id,revision=j.revision,kind=j.kind,snapshot_json=result,sha256=sha256_json(result),evidence_id=ev.id)
        db.add(run);db.flush()
        j.status,j.progress,j.stage,j.result_json = "SUCCEEDED",100,"完整片段已核验", {"run_id":run.id,"frame_count":len(expected)}
        j.completed_at = datetime.now(timezone.utc)
        self.refresh_steps(db,s)
        audit(db,action="EXP08_JOB_COMPLETED",session_id=s.id,user_id=None,detail={"job_id":j.id,"run_id":run.id})
        db.commit()

    def compare(self, db, s, request, user):
        self.revision(s,request["revision"])
        a,b = [self.run_record(db,s,request[key]) for key in ("run_a","run_b")]
        x,y = a.snapshot_json,b.snapshot_json
        node = request["node"]; index = NODES.index(node)
        p = self.parameters(db,s)
        if a.id == b.id or a.kind != "FUSION_RUN" or b.kind != "FUSION_RUN" or a.dataset_id != b.dataset_id or a.dataset_id != p["dataset_id"] or x["dataset_digest"] != y["dataset_digest"] or x["frame_ids"] != y["frame_ids"] or request["frame_id"] not in x["frame_ids"]:
            raise DomainValidationError("COMPARISON_INPUT_MISMATCH","A/B 必须是相同数据、相同帧集合的两次完整练习运行")
        if min(NODES.index(x["node"]),NODES.index(y["node"])) < index or len(x["frame_ids"]) < 2:
            raise DomainValidationError("NODE_NOT_RUN","对比运行未完成当前节点的连续片段")
        if x["parameters"][node] == y["parameters"][node] or any(x["parameters"][n] != y["parameters"][n] for n in NODES[:index]):
            raise DomainValidationError("NO_ISOLATED_CHANGE","请只改变当前节点参数，保持上游参数相同以解释影响")
        self.hashes(x["file_hashes"]); self.hashes(y["file_hashes"])
        if not request["observation"].strip(): raise DomainValidationError("OBSERVATION_REQUIRED","请填写观察记录")
        ev = EvidenceService.create(db,session_id=s.id,evidence_type="FUSION_COMPARISON",source="student",data={**request,"dataset_id":a.dataset_id,"parameters_b":y["parameters"][node]})
        self.refresh_steps(db,s)
        audit(db,action="EXP08_COMPARISON",session_id=s.id,user_id=user.id,detail={"evidence_id":ev.id})
        db.commit();return self.overview(db,s)

    def process_evidence(self, db, s, node):
        p = self.parameters(db,s)
        if not p: return [],[],[]
        c = frozen_course(db,s,self.settings); default = defaults(c)
        runs = [r for r in self.runs(db,s) if r.kind == "FUSION_RUN" and r.dataset_id == p["dataset_id"] and len(r.snapshot_json["frame_ids"]) == 154 and NODES.index(r.snapshot_json["node"]) >= NODES.index(node)]
        base = [r for r in runs if r.snapshot_json["parameters"][node] == default[node]]
        variants = [r for r in runs if r.snapshot_json["parameters"][node] != default[node] and r.snapshot_json["parameters"][node] == p["values"][node]]
        comparisons = [e for e in self.comparisons(db,s) if e["node"] == node and e["dataset_id"] == p["dataset_id"] and e["run_a"] in {r.id for r in base} and e["run_b"] in {r.id for r in variants}]
        return base,variants,comparisons

    def current_assessment(self, db, s):
        j = db.scalar(select(PerceptionJob).where(PerceptionJob.session_id == s.id,PerceptionJob.kind == "FUSION_ASSESS",PerceptionJob.revision == s.revision).order_by(PerceptionJob.created_at.desc(),PerceptionJob.id.desc()).limit(1))
        if not j or j.status != "SUCCEEDED": return None
        return db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == j.id))

    def refresh_steps(self, db, s):
        for node in NODES:
            base,variant,comparison = self.process_evidence(db,s,node)
            step = next(x for x in s.steps if x.step_code == node)
            if base and variant and comparison: self.finish(db,s,node,db.get(Evidence,comparison[-1]["evidence_id"]))
            else: step.status,step.completed_at,step.evidence_id = "PENDING",None,None
        self.refresh_answers(db,s)
        s.score_preview = self.score(db,s)[0]["total"]

    def refresh_answers(self, db, s):
        c = frozen_course(db,s,self.settings)
        answers = {a.question_id:a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id==s.id))}
        ev = latest_evidence(db,s.id,"STUDENT_ANSWER")
        if ev and self.current_assessment(db,s) and all(answers.get(q["id"],"").strip() for q in c["answers"] if q.get("required")):
            self.finish(db,s,"submit",ev)

    def score(self, db, s):
        if s.submission: return s.submission.snapshot_json["score"],s.submission.snapshot_json["fusion"]["acceptance"]
        c = frozen_course(db,s,self.settings); p = self.parameters(db,s); assess = self.current_assessment(db,s)
        items,reasons = [],[]
        def add(key,name,fraction,reason,eids,value=None):
            items.append({"id":key,"name":name,"score":round(c["weights"][key]*max(0,min(1,fraction)),2),"max_score":c["weights"][key],"reason":reason,"evidence_ids":eids,"value":value})
        add("data","同步材料",bool(p),"图像、点云、标定、位姿和哈希已核验" if p else "尚未选择课程数据",[p["evidence_id"]] if p else [])
        for node,name in zip(NODES,("双模态检测","融合关联","多目标跟踪","轨迹预测")):
            base,variant,comparisons = self.process_evidence(db,s,node)
            fraction = .3*bool(base)+.4*bool(variant)+.3*bool(comparisons)
            reason = f"默认运行 {'✓' if base else '待完成'}；当前参数变更 {'✓' if variant else '待完成'}；同帧对比 {'✓' if comparisons else '待完成'}"
            add(node,name,fraction,reason,[r.evidence_id for r in base[-1:]+variant[-1:]]+[x["evidence_id"] for x in comparisons[-1:]])
            if fraction < 1: reasons.append(name+"操作证据不足")
        metrics = assess.snapshot_json.get("metrics") if assess else None
        refs = (c.get("release") or {}).get("metrics")
        ratios = quality_ratios(metrics,refs) if metrics and refs else {k:0 for k in ("detection_quality","tracking_quality","prediction_quality")}
        for key,name in (("detection_quality","检测与融合质量"),("tracking_quality","跟踪 IDF1"),("prediction_quality","预测误差与覆盖率")):
            value = ratios[key]
            add(key,name,value,f"相对实测参考 {value:.1%}；达标 ≥80%" if metrics else "尚未完成正式验收",[assess.evidence_id] if assess else [],value)
            if value < c["reference_fraction"]: reasons.append(name+"未达参考的 80%")
        answers = {a.question_id:a.answer_text for a in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id==s.id))}
        questions = [q for q in c["answers"] if q["kind"] == "choice"]
        correct = sum(answers.get(q["id"]) == q["correct"] for q in questions)
        ev = latest_evidence(db,s.id,"STUDENT_ANSWER")
        add("questions","实验理解",correct/5,f"{correct}/5 题正确",[ev.id] if ev else [])
        total = round(sum(i["score"] for i in items),2)
        if total < c["pass_score"]: reasons.append(f"总分 {total} < {c['pass_score']}")
        if not metrics: reasons.insert(0,"验收未完成；实时预览不能作为正式成绩")
        return {"total":total,"max_score":100,"items":items},{"completed":bool(metrics),"passed":bool(metrics) and not reasons,"reasons":reasons}

    def preflight(self, db, s):
        self.idle(db,s); self.refresh_steps(db,s)
        score,acceptance = self.score(db,s)
        if not acceptance["completed"] or any(step.status != "COMPLETED" for step in s.steps): raise DomainValidationError("FUSION_INCOMPLETE","请完成四项操作、正式验收及答题；质量不合格但材料完整可以留档")
        p = self.parameters(db,s); a = self.current_assessment(db,s); ds = self.dataset(db,s,p["dataset_id"])
        if a.snapshot_json["parameters"] != p["values"] or a.snapshot_json["dataset_digest"] != sha256_json(ds.manifest_json): raise DomainValidationError("STALE_RESULT","当前参数或数据已变化，请重新验收")
        self.hashes(ds.manifest_json["file_hashes"])
        for r in self.runs(db,s):
            if sha256_json(r.snapshot_json) != r.sha256: raise DomainValidationError("RUN_CHANGED","运行记录变化")
            self.hashes(r.snapshot_json["file_hashes"])
        from ..fusion_report import representatives
        return {"course":public_course(frozen_course(db,s,self.settings)),"parameters":p,"score":score,"acceptance":acceptance,
            "assessment":run_out(a),"algorithm_identity":a.snapshot_json.get("identity",{}),
            "runs":[run_out(r) for r in self.runs(db,s)],"comparisons":self.comparisons(db,s),
            "representatives":representatives(a.snapshot_json),
            "dataset":{"name":ds.name,"version":ds.manifest_json["version"],"source":ds.manifest_json["source"],"time_basis":ds.manifest_json["time_basis"]}},list(db.scalars(select(StudentAnswer).where(StudentAnswer.session_id==s.id)))

    def overview(self, db, s):
        score,acceptance = self.score(db,s)
        return {"session_id":s.id,"session_status":s.status,"revision":s.revision,"course":public_course(frozen_course(db,s,self.settings)),
            "datasets":[{"id":d.id,"name":d.name,"status":d.status,"frames":[{k:f[k] for k in ("id","scene","index","timestamp_ns","relative_time_sec","width","height","point_count","split")} for f in d.manifest_json["frames"] if f["split"] == "practice" or s.submission]} for d in self.datasets(db,s)],
            "parameters":self.parameters(db,s),"jobs":[job_out(j) for j in db.scalars(select(PerceptionJob).where(PerceptionJob.session_id==s.id).order_by(PerceptionJob.created_at.desc()))],
            "runs":[run_out(r) for r in self.runs(db,s)],"comparisons":self.comparisons(db,s),"score":score,"acceptance":acceptance,
            "capabilities":{"offline_streaming":True,"ros2_online":False,"source_interface":"FrameSource","preview_scorable":False}}
