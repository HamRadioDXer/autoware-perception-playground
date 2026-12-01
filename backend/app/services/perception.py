"""EXP06 evidence policy. Student input describes choices, never claimed metrics."""

from __future__ import annotations
import copy, json, math, shutil, uuid
from pathlib import Path
from datetime import timezone
from sqlalchemy import select
from ..config import load_yaml
from ..models import PerceptionDataset, PerceptionJob, PerceptionRun, StudentAnswer
from ..errors import ConflictError, DomainValidationError, NotFoundError
from .calibration import (
    CalibrationService,
    file_hash,
    frozen_course,
    latest_evidence,
    public_course,
    lock_session,
    safe_path,
)
from .common import audit, sha256_json
from .evidence import EvidenceService

ACTIVE = ("QUEUED", "RUNNING")


def validate_course(c):
    if (
        c.get("model") != "centerpoint_tiny"
        or sum(c.get("weights", {}).values()) != 100
        or c.get("experiment_code") != "EXP06"
    ):
        raise ValueError("Invalid EXP06 configuration")
    for group in c["parameters"].values():
        for p in group.values():
            if not p["min"] <= p["default"] <= p["max"]:
                raise ValueError("Invalid EXP06 parameter range")
    if not 0 < c["iou_threshold"] <= 1:
        raise ValueError("Invalid EXP06 IoU")


def prepare_course(settings):
    c = load_yaml(settings.rule_file("EXP06"))
    validate_course(c)
    release = settings.data_root / "perception" / "preset" / "release.json"
    c["release"] = json.loads(release.read_text()) if release.is_file() else None
    if c["release"]:
        r = c["release"]
        if r.get("course_configuration_sha256") and r[
            "course_configuration_sha256"
        ] != sha256_json({k: v for k, v in c.items() if k != "release"}):
            raise ValueError(
                "EXP06 course configuration changed; publish a matching version and baseline"
            )
        if (
            r.get("version") != c["version"]
            or not r.get("manifest_name")
            or Path(r.get("manifest_name", "")).name != r.get("manifest_name")
            or not r.get("manifest_sha256")
            or any(
                not isinstance(r.get("references", {}).get(k), (int, float))
                or not 0 < r["references"][k] <= 1
                for k in ("cluster_f1", "centerpoint_f1", "class_f1")
            )
        ):
            raise ValueError(
                "EXP06 release needs the matching course version, a verified manifest and nonzero measured references"
            )
    return c


def job_out(j):
    value = {
        k: getattr(j, k)
        for k in (
            "id",
            "kind",
            "status",
            "revision",
            "stage",
            "progress",
            "error",
            "created_at",
        )
    }
    value["created_at"] = (
        j.created_at.replace(tzinfo=timezone.utc)
        if j.created_at.tzinfo is None
        else j.created_at
    )
    return value


def run_out(r, reveal=False):
    s = copy.deepcopy(r.snapshot_json)
    s.pop("file_hashes", None)
    s.pop("result_path", None)
    s.pop("frames", None)
    if r.kind == "ASSESS" and not reveal:
        s.pop("representative_views", None)
        for metric in s.get("metrics", {}).values():
            metric.pop("frames", None)
    return {
        "id": r.id,
        "dataset_id": r.dataset_id,
        "kind": r.kind,
        "revision": r.revision,
        "evidence_id": r.evidence_id,
        "snapshot": s,
        "created_at": (
            r.created_at.replace(tzinfo=timezone.utc)
            if r.created_at.tzinfo is None
            else r.created_at
        ),
    }


def dataset_out(ds):
    m = ds.manifest_json
    return {
        "id": ds.id,
        "name": ds.name,
        "source": ds.source,
        "status": ds.status,
        "error": ds.error,
        "frame_count": len(m.get("frames", [])),
        "practice_count": sum(
            f.get("split") == "practice" for f in m.get("frames", [])
        ),
        "evaluation_count": sum(
            f.get("split") == "evaluation" for f in m.get("frames", [])
        ),
        "streams": m.get("streams", []),
        "labelled": m.get("labelled", False),
        "coordinate_frame": m.get("coordinate_frame"),
        "dataset_version": m.get("version"),
    }


class PerceptionService:
    finish = staticmethod(CalibrationService.finish)
    reset = staticmethod(CalibrationService.reset)
    evidence_data = staticmethod(CalibrationService.evidence_data)

    def __init__(self, settings):
        self.settings = settings
        self.root = (settings.data_root / "perception").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def session(self, db, sid, user, edit=False):
        from .experiment import ExperimentService

        if edit:
            lock_session(db, sid)
        s = ExperimentService.get(db, sid, user)
        if s.experiment_code != "EXP06":
            raise NotFoundError("该接口仅用于 EXP06")
        if edit:
            ExperimentService._ensure_editable(s)
        return s

    def idle(self, db, s):
        if db.scalar(
            select(PerceptionJob.id)
            .where(PerceptionJob.session_id == s.id, PerceptionJob.status.in_(ACTIVE))
            .limit(1)
        ):
            raise ConflictError("PERCEPTION_BUSY", "任务尚未结束，请等待或取消")

    def dataset(self, db, s, did):
        ds = db.get(PerceptionDataset, did)
        if not ds or ds.session_id != s.id:
            raise NotFoundError("数据集不存在")
        return ds

    def job(self, db, s, jid):
        j = db.get(PerceptionJob, jid)
        if not j or j.session_id != s.id:
            raise NotFoundError("任务不存在")
        return j

    def run_record(self, db, s, rid):
        r = db.get(PerceptionRun, rid)
        if not r or r.session_id != s.id:
            raise NotFoundError("运行记录不存在")
        return r

    def hashes(self, hashes):
        if not hashes:
            raise DomainValidationError("MATERIAL_MISSING", "材料哈希清单缺失")
        for raw, digest in hashes.items():
            p = safe_path(self.root, raw)
            if not p.is_file() or file_hash(p) != digest:
                raise DomainValidationError(
                    "MATERIAL_CHANGED", "材料已变化，必须重新导入或运行"
                )

    def parameters(self, db, s):
        return self.evidence_data(db, s, "PERCEPTION_PARAMETERS")

    def datasets(self, db, s):
        return list(
            db.scalars(
                select(PerceptionDataset)
                .where(PerceptionDataset.session_id == s.id)
                .order_by(PerceptionDataset.created_at.desc())
            )
        )

    def runs(self, db, s):
        return list(
            db.scalars(
                select(PerceptionRun)
                .where(
                    PerceptionRun.session_id == s.id, PerceptionRun.kind != "PREPROCESS"
                )
                .order_by(PerceptionRun.created_at)
            )
        )

    def capabilities(self):
        from datetime import datetime, timezone

        try:
            h = json.loads((self.root / "worker.json").read_text())
            age = (
                datetime.now(timezone.utc) - datetime.fromisoformat(h["heartbeat_at"])
            ).total_seconds()
            online = h.get("status") == "running" and 0 <= age < 15
        except (OSError, ValueError, KeyError):
            online = False
        return {
            "offline": True,
            "worker_online": online,
            "preset_ready": (self.root / "preset" / "release.json").is_file(),
            "model_available": all(
                (
                    self.settings.perception_model_root
                    / f"{part}_centerpoint_tiny.onnx"
                ).is_file()
                for part in ("pts_voxel_encoder", "pts_backbone_neck_head")
            ),
            "message": "正式课程需完成数据准备与双算法基准实测；自带 Bag 仅作练习。",
        }

    def bind_preset(self, db, s, user):
        self.idle(db, s)
        course = frozen_course(db, s, self.settings)
        rel = course.get("release")
        if not rel:
            raise DomainValidationError(
                "COURSE_NOT_RELEASED",
                "课程真实数据与基准尚未准备完成，请先完成部署准备",
            )
        manifest = self.root / "preset" / rel["manifest_name"]
        self.hashes({str(manifest): rel["manifest_sha256"]})
        m = json.loads(manifest.read_text())
        if m.get("version") != course["dataset_version"]:
            raise DomainValidationError(
                "DATASET_VERSION_MISMATCH", "课程数据版本不匹配"
            )
        ds = next((d for d in self.datasets(db, s) if d.source == "preset"), None)
        if ds is None:
            ds = PerceptionDataset(
                id=uuid.uuid4().hex,
                session_id=s.id,
                name=m["name"],
                source="preset",
                status="READY",
                manifest_json=m,
            )
            db.add(ds)
            db.flush()
        self.configure(
            db,
            s,
            {
                "dataset_id": ds.id,
                **{
                    a: {k: v["default"] for k, v in spec.items()}
                    for a, spec in course["parameters"].items()
                },
            },
            user,
        )
        return dataset_out(ds)

    def configure(self, db, s, value, user):
        self.idle(db, s)
        ds = self.dataset(db, s, value["dataset_id"])
        c = frozen_course(db, s, self.settings)
        if ds.status != "READY":
            raise DomainValidationError("DATASET_NOT_READY", "请先完成点云解析")
        for a, spec in c["parameters"].items():
            if set(value[a]) != set(spec):
                raise DomainValidationError(
                    "INVALID_PARAMETERS", "参数列表与课程不一致"
                )
            for k, v in value[a].items():
                if (
                    not math.isfinite(v)
                    or not spec[k]["min"] <= v <= spec[k]["max"]
                    or (k == "min_points" and int(v) != v)
                ):
                    raise DomainValidationError(
                        "INVALID_PARAMETERS", f"{k} 超出允许范围"
                    )
        previous = self.parameters(db, s)
        if previous and all(previous[k] == value[k] for k in value):
            return previous
        self.reset(s, {"data", "cluster", "centerpoint", "compare", "submit"})
        ev = EvidenceService.create(
            db,
            session_id=s.id,
            evidence_type="PERCEPTION_PARAMETERS",
            source="student",
            data={**value, "revision": s.revision},
        )
        self.finish(db, s, "data", ev)
        self.refresh_steps(db, s)
        audit(
            db,
            action="EXP06_PARAMETERS",
            session_id=s.id,
            user_id=user.id,
            detail={"revision": s.revision, "dataset_id": ds.id},
        )
        db.commit()
        return self.parameters(db, s)

    def frame(self, ds, fid, allow_evaluation=False):
        f = next(
            (f for f in ds.manifest_json.get("frames", []) if f["id"] == fid), None
        )
        if not f or (f["split"] == "evaluation" and not allow_evaluation):
            raise NotFoundError("该帧不在可访问的练习样本中")
        return f

    def enqueue(self, db, s, ds, kind, payload, user):
        self.idle(db, s)
        j = PerceptionJob(
            id=uuid.uuid4().hex,
            session_id=s.id,
            dataset_id=ds.id,
            kind=kind,
            status="QUEUED",
            revision=s.revision,
            payload_json=payload,
            result_json={},
        )
        db.add(j)
        db.flush()
        if kind == "ASSESS":
            # A new formal attempt replaces the current attempt, including when
            # it later fails technically. Do not silently fall back to an older pass.
            for step in s.steps:
                if step.step_code == "submit":
                    step.status, step.completed_at, step.evidence_id = (
                        "PENDING",
                        None,
                        None,
                    )
            s.status = "RUNNING"
            s.score_preview = self.score(db, s)[0]["total"]
        audit(
            db,
            action="EXP06_JOB_QUEUED",
            session_id=s.id,
            user_id=user.id,
            detail={"job_id": j.id, "kind": kind},
        )
        db.commit()
        return job_out(j)

    def run(self, db, s, value, user):
        p = self.parameters(db, s)
        c = frozen_course(db, s, self.settings)
        if not p:
            raise DomainValidationError(
                "PARAMETERS_REQUIRED", "请先选择课程数据或完成 Bag 解析"
            )
        ds = self.dataset(db, s, p["dataset_id"])
        kind = value["kind"]
        algorithm = value.get("algorithm")
        if kind == "ASSESS":
            if algorithm or value.get("frame_id"):
                raise DomainValidationError(
                    "INVALID_ASSESSMENT", "正式验收统一运行两种算法及全部保留帧"
                )
            rel = c.get("release")
            if (
                ds.source != "preset"
                or not ds.manifest_json.get("labelled")
                or not rel
                or any(
                    not 0 < float(rel.get("references", {}).get(k, 0)) <= 1
                    for k in ("cluster_f1", "centerpoint_f1", "class_f1")
                )
            ):
                raise DomainValidationError(
                    "LABELLED_COURSE_REQUIRED", "正式验收需要已发布的标注课程及实测基准"
                )
            frames = [
                f for f in ds.manifest_json["frames"] if f["split"] == "evaluation"
            ]
        elif algorithm not in ("cluster", "centerpoint"):
            raise DomainValidationError("ALGORITHM_REQUIRED", "请选择算法")
        elif kind == "PREVIEW":
            frames = [self.frame(ds, value.get("frame_id"))]
        else:
            if value.get("frame_id"):
                raise DomainValidationError(
                    "FIXED_PRACTICE", "练习对比使用统一片段，不能挑帧计算结果"
                )
            frames = [
                f for f in ds.manifest_json["frames"] if f["split"] == "practice"
            ][: c["practice_frame_limit"]]
        if not frames:
            raise DomainValidationError("EMPTY_DATA", "没有可运行点云帧")
        # Verify originals before launch; the runtime verifies them again and hashes every output.
        hashes = {str(safe_path(self.root, f["path"])): f["sha256"] for f in frames}
        if ds.source == "preset":
            release = c.get("release") or {}
            hashes[str(self.root / "preset" / release["manifest_name"])] = release[
                "manifest_sha256"
            ]
        self.hashes(hashes)
        return self.enqueue(
            db,
            s,
            ds,
            kind,
            {
                "kind": kind,
                "algorithm": algorithm,
                "parameters": {a: p[a] for a in ("cluster", "centerpoint")},
                "course": c,
                "frames": frames,
                "labelled": ds.manifest_json.get("labelled", False),
                "file_hashes": hashes,
                "dataset_digest": sha256_json(ds.manifest_json),
            },
            user,
        )

    def complete_job(self, db, j, result):
        from .common import get_session_or_404

        lock_session(db, j.session_id)
        s = get_session_or_404(db, j.session_id)
        if s.submission or s.revision != j.revision:
            raise DomainValidationError("STALE_JOB", "本次输入已失效，不能覆盖当前结果")
        ds = self.dataset(db, s, j.dataset_id)
        self.hashes(result["file_hashes"])
        if j.kind in ("INSPECT", "IMPORT"):
            ds.manifest_json = {**ds.manifest_json, **result["manifest"]}
            ds.status = "INSPECTED" if j.kind == "INSPECT" else "READY"
            ds.error = None
        else:
            # No student route can call this callback or provide a result file.
            if (
                result["dataset_digest"] != j.payload_json["dataset_digest"]
                or result["parameters"] != j.payload_json["parameters"]
                or result["frame_ids"] != [f["id"] for f in j.payload_json["frames"]]
            ):
                raise DomainValidationError(
                    "RESULT_INPUT_MISMATCH", "算法结果与任务输入不一致"
                )
            expected_algorithms = (
                {"cluster", "centerpoint"}
                if j.kind == "ASSESS"
                else {j.payload_json["algorithm"]}
            )
            frame_ids = result["frame_ids"]
            if (
                set(result.get("metrics", {})) != expected_algorithms
                or set(result.get("frames", {})) != set(frame_ids)
                or any(
                    set(result["frames"][fid]) != expected_algorithms
                    for fid in frame_ids
                )
                or any(
                    m.get("frame_count") != len(frame_ids)
                    for m in result["metrics"].values()
                )
            ):
                raise DomainValidationError(
                    "RESULT_INCOMPLETE", "算法结果缺帧或缺少指标，验收未完成"
                )
            if j.kind == "PREPROCESS":
                from .perception_preprocessing import validate_result

                validate_result(j, result)
            ev = EvidenceService.create(
                db,
                session_id=s.id,
                evidence_type="PERCEPTION_RUN",
                source="perception_worker",
                data={
                    "job_id": j.id,
                    "kind": j.kind,
                    "revision": j.revision,
                    "metrics": {
                        a: {k: v for k, v in m.items() if k != "frames"}
                        for a, m in result.get("metrics", {}).items()
                    },
                    "result_sha256": sha256_json(result),
                },
            )
            r = PerceptionRun(
                id=uuid.uuid4().hex,
                session_id=s.id,
                dataset_id=ds.id,
                job_id=j.id,
                revision=j.revision,
                kind=j.kind,
                snapshot_json=result,
                sha256=sha256_json(result),
                evidence_id=ev.id,
            )
            db.add(r)
            db.flush()
        j.status = "SUCCEEDED"
        j.result_json = result
        j.progress = 100
        j.stage = "已完成"
        self.refresh_steps(db, s)
        audit(
            db,
            action="EXP06_JOB_COMPLETED",
            session_id=s.id,
            user_id=None,
            detail={"job_id": j.id},
        )
        db.commit()

    def practice_runs(self, db, s):
        p = self.parameters(db, s)
        return [
            r
            for r in self.runs(db, s)
            if p and r.dataset_id == p["dataset_id"] and r.kind == "PRACTICE"
        ]

    def process_evidence(self, db, s, algorithm):
        c = frozen_course(db, s, self.settings)
        runs = [
            r
            for r in self.practice_runs(db, s)
            if r.snapshot_json.get("algorithm") == algorithm
        ]
        default = {k: v["default"] for k, v in c["parameters"][algorithm].items()}
        base = [r for r in runs if r.snapshot_json["parameters"][algorithm] == default]
        variant = [
            r for r in runs if r.snapshot_json["parameters"][algorithm] != default
        ]
        return base, variant

    def compare(self, db, s, value, user):
        self.idle(db, s)
        p = self.parameters(db, s)
        if not p:
            raise DomainValidationError("DATASET_REQUIRED", "请先准备数据")
        a, b = [
            self.run_record(db, s, value[k])
            for k in ("cluster_run_id", "centerpoint_run_id")
        ]
        if (
            any(r.kind != "PRACTICE" or r.dataset_id != p["dataset_id"] for r in (a, b))
            or a.snapshot_json.get("algorithm") != "cluster"
            or b.snapshot_json.get("algorithm") != "centerpoint"
            or a.snapshot_json["frame_ids"] != b.snapshot_json["frame_ids"]
        ):
            raise DomainValidationError(
                "COMPARISON_MISMATCH", "请选择同一数据、同一片段的两种算法练习运行"
            )
        obs = value["observations"]
        if len({o["frame_id"] for o in obs}) < 2 or any(
            o["frame_id"] not in a.snapshot_json["frame_ids"] for o in obs
        ):
            raise DomainValidationError(
                "OBSERVATIONS_REQUIRED", "至少标记两张实际运行过的不同帧"
            )
        ev = EvidenceService.create(
            db,
            session_id=s.id,
            evidence_type="PERCEPTION_COMPARISON",
            source="student",
            data={**value, "revision": s.revision, "dataset_id": p["dataset_id"]},
        )
        self.finish(db, s, "compare", ev)
        s.score_preview = self.score(db, s)[0]["total"]
        audit(
            db,
            action="EXP06_COMPARISON",
            session_id=s.id,
            user_id=user.id,
            detail={"evidence_id": ev.id},
        )
        db.commit()
        return self.evidence_data(db, s, "PERCEPTION_COMPARISON")

    def current_assessment(self, db, s):
        job = db.scalar(
            select(PerceptionJob)
            .where(
                PerceptionJob.session_id == s.id,
                PerceptionJob.kind == "ASSESS",
                PerceptionJob.revision == s.revision,
            )
            .order_by(PerceptionJob.created_at.desc(), PerceptionJob.id.desc())
            .limit(1)
        )
        if job is None or job.status != "SUCCEEDED":
            return None
        return db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == job.id))

    def refresh_steps(self, db, s):
        for a in ("cluster", "centerpoint"):
            base, variant = self.process_evidence(db, s, a)
            if base and variant:
                from ..models import Evidence

                self.finish(db, s, a, db.get(Evidence, variant[-1].evidence_id))
        self.refresh_answers(db, s)
        s.score_preview = self.score(db, s)[0]["total"]

    def refresh_answers(self, db, s):
        c = frozen_course(db, s, self.settings)
        answers = list(
            db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id))
        )
        ev = latest_evidence(db, s.id, "STUDENT_ANSWER")
        if (
            ev
            and self.current_assessment(db, s)
            and {q["id"] for q in c["answers"] if q.get("required")}.issubset(
                {a.question_id for a in answers if a.answer_text.strip()}
            )
        ):
            self.finish(db, s, "submit", ev)

    def score(self, db, s):
        if s.submission:
            return (
                s.submission.snapshot_json["score"],
                s.submission.snapshot_json["perception"]["acceptance"],
            )
        c = frozen_course(db, s, self.settings)
        p = self.parameters(db, s)
        assess = self.current_assessment(db, s)
        comp = self.evidence_data(db, s, "PERCEPTION_COMPARISON")
        items = []
        reasons = []

        def add(k, label, fraction, reason, evid, value=None, threshold=None):
            items.append(
                {
                    "id": k,
                    "name": label,
                    "score": round(c["weights"][k] * max(0, min(1, fraction)), 2),
                    "max_score": c["weights"][k],
                    "reason": reason,
                    "evidence_ids": evid,
                    "value": value,
                    "threshold": threshold,
                }
            )

        add(
            "data",
            "数据与参数",
            int(bool(p)),
            "数据已解析并固定参数" if p else "尚未准备数据",
            [p["evidence_id"]] if p else [],
        )
        process = True
        for a, label in [("cluster", "传统聚类"), ("centerpoint", "模型感知")]:
            base, variant = self.process_evidence(db, s, a)
            ok = bool(base and variant)
            process &= ok
            add(
                a,
                label + "过程",
                (int(bool(base)) + int(bool(variant))) / 2,
                (
                    "基线与参数变更运行已完成"
                    if ok
                    else "需完成默认参数基线和至少一次变更参数的练习运行"
                ),
                [r.evidence_id for r in (base[-1:] + variant[-1:])],
            )
            if not ok:
                reasons.append(label + "缺少基线或参数变更运行")
        comparison = bool(comp and comp.get("revision") == s.revision)
        add(
            "compare",
            "对比与观察",
            int(comparison),
            (
                "已保存同帧双算法对比及至少两帧观察"
                if comparison
                else "请保存双算法对比与至少两帧观察"
            ),
            [comp["evidence_id"]] if comparison else [],
        )
        if not comparison:
            reasons.append("对比分析尚未完成或参数变更后需要更新")
        m = assess.snapshot_json.get("metrics", {}) if assess else {}
        refs = (c.get("release") or {}).get("references", {})
        for k, a, field, label in [
            ("cluster_f1", "cluster", "geometry", "聚类几何 F1"),
            ("centerpoint_f1", "centerpoint", "geometry", "模型几何 F1"),
            ("class_f1", "centerpoint", "class_macro_f1", "模型类别 Macro F1"),
        ]:
            v = m.get(a, {}).get(field)
            v = v.get("f1") if isinstance(v, dict) else v
            ref = refs.get(k)
            valid = isinstance(v, (float, int)) and math.isfinite(v) and ref and ref > 0
            add(
                k,
                label,
                v / ref if valid else 0,
                (
                    f'实测 {v:.4f} / 课程基准 {ref:.4f}；达标 ≥{ref*c["reference_fraction"]:.4f}'
                    if valid
                    else "尚无有效正式验收指标"
                ),
                [assess.evidence_id] if assess else [],
                v,
                ref * c["reference_fraction"] if ref else None,
            )
            if not valid or v < ref * c["reference_fraction"]:
                reasons.append(label + "未达课程基准的 80%")
        ans = {
            a.question_id: a.answer_text
            for a in db.scalars(
                select(StudentAnswer).where(StudentAnswer.session_id == s.id)
            )
        }
        qs = [q for q in c["answers"] if q.get("kind") == "choice"]
        correct = sum(ans.get(q["id"]) == q["correct"] for q in qs)
        ev = latest_evidence(db, s.id, "STUDENT_ANSWER")
        add(
            "questions",
            "实验理解",
            correct / len(qs),
            f"{correct}/{len(qs)} 题正确",
            [ev.id] if ev else [],
        )
        total = round(sum(i["score"] for i in items), 2)
        if total < c["pass_score"]:
            reasons.append(f'总分 {total} < {c["pass_score"]}')
        completed = bool(assess and m.get("cluster") and m.get("centerpoint"))
        if not completed:
            reasons.insert(0, "正式验收尚未完成；技术异常和缺失材料不计为已完成")
        return {"total": total, "max_score": 100, "items": items}, {
            "completed": completed,
            "passed": completed and not reasons,
            "reasons": reasons,
        }

    def preflight(self, db, s):
        self.idle(db, s)
        self.refresh_steps(db, s)
        score, acceptance = self.score(db, s)
        if not acceptance["completed"]:
            raise DomainValidationError(
                "PERCEPTION_INCOMPLETE", "正式验收尚未完成，不能提交"
            )
        if any(step.status != "COMPLETED" for step in s.steps):
            raise DomainValidationError(
                "REQUIRED_STEPS_INCOMPLETE",
                "请完成两种算法的基线/调参、对比分析与所有题目",
            )
        p = self.parameters(db, s)
        ds = self.dataset(db, s, p["dataset_id"])
        assessment = self.current_assessment(db, s)
        if assessment.snapshot_json["dataset_digest"] != sha256_json(
            ds.manifest_json
        ) or assessment.snapshot_json["parameters"] != {
            a: p[a] for a in ("cluster", "centerpoint")
        }:
            raise DomainValidationError(
                "RESULT_INPUT_MISMATCH", "正式结果与当前数据或参数不一致"
            )
        from .perception_preprocessing import records as preprocessing_records

        preprocessing = [
            r for r in preprocessing_records(self, db, s) if r.dataset_id == ds.id
        ]
        for r in [*self.runs(db, s), *preprocessing]:
            if r.dataset_id == ds.id:
                if sha256_json(r.snapshot_json) != r.sha256:
                    raise DomainValidationError("RUN_CHANGED", "运行记录哈希不一致")
                self.hashes(r.snapshot_json["file_hashes"])
        self.hashes({f["path"]: f["sha256"] for f in ds.manifest_json["frames"]})
        if ds.source == "preset":
            release = frozen_course(db, s, self.settings)["release"]
            self.hashes(
                {
                    str(self.root / "preset" / release["manifest_name"]): release[
                        "manifest_sha256"
                    ]
                }
            )
        snap = {
            "course": public_course(frozen_course(db, s, self.settings)),
            "dataset": dataset_out(ds),
            "parameters": p,
            "comparison": self.evidence_data(db, s, "PERCEPTION_COMPARISON"),
            "assessment": run_out(assessment, True),
            "runs": [run_out(r, True) for r in self.runs(db, s)],
            "preprocessing": [run_out(r, True) for r in preprocessing],
            "score": score,
            "acceptance": acceptance,
        }
        from fastapi.encoders import jsonable_encoder

        return jsonable_encoder(snap), list(
            db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id))
        )

    def overview(self, db, s):
        from .perception_preprocessing import overview as preprocessing_overview

        score, acceptance = self.score(db, s)
        return {
            "session_id": s.id,
            "session_status": s.status,
            "revision": s.revision,
            "course": public_course(frozen_course(db, s, self.settings)),
            "capabilities": self.capabilities(),
            "datasets": [dataset_out(d) for d in self.datasets(db, s)],
            "parameters": self.parameters(db, s),
            "comparison": self.evidence_data(db, s, "PERCEPTION_COMPARISON"),
            "jobs": [
                job_out(j)
                for j in db.scalars(
                    select(PerceptionJob)
                    .where(PerceptionJob.session_id == s.id)
                    .order_by(PerceptionJob.created_at.desc())
                )
            ],
            "runs": [run_out(r, bool(s.submission)) for r in self.runs(db, s)],
            "score": score,
            "acceptance": acceptance,
            "preprocessing": preprocessing_overview(self, db, s),
        }
