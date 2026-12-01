"""EXP03 evidence policy. Shared durable storage, independent course and grades."""

from __future__ import annotations
import copy, json, uuid, math
from datetime import timezone
from pathlib import Path
from sqlalchemy import select
from ..models import (
    PerceptionDataset,
    PerceptionJob,
    PerceptionRun,
    StudentAnswer,
    ExperimentSession,
)
from ..errors import DomainValidationError, NotFoundError, ConflictError
from ..pointcloud_course import (
    defaults,
    validate_parameters,
    effective,
    EXERCISES,
    REQUIRED,
)
from .perception import PerceptionService, job_out, dataset_out, ACTIVE
from .calibration import (
    frozen_course,
    public_course,
    lock_session,
    latest_evidence,
    safe_path,
)
from .evidence import EvidenceService
from .common import audit, sha256_json


def digest(e, p):
    return sha256_json(effective(e, p))


def run_out(r):
    v = copy.deepcopy(r.snapshot_json)
    for k in ("file_hashes", "result_path", "frames"):
        v.pop(k, None)
    return dict(
        id=r.id,
        dataset_id=r.dataset_id,
        kind=r.kind,
        evidence_id=r.evidence_id,
        snapshot=v,
        created_at=r.created_at.replace(tzinfo=r.created_at.tzinfo or timezone.utc).isoformat(),
    )


class PointCloudService(PerceptionService):
    def session(self, db, sid, user, edit=False):
        from .experiment import ExperimentService

        if edit:
            lock_session(db, sid)
        s = ExperimentService.get(db, sid, user)
        if s.experiment_code != "EXP03":
            raise NotFoundError("该接口仅用于 EXP03")
        if edit:
            ExperimentService._ensure_editable(s)
        return s

    def parameters(self, db, s):
        return self.evidence_data(db, s, "POINTCLOUD_STATE")

    def capabilities(self):
        v = super().capabilities()
        v.update(
            preset_ready=(self.root / "exp03/release.json").is_file(),
            message="T4 课程数据用于实操与验收；本地 PCD 用于自由练习。",
        )
        v.pop("model_available", None)
        return v

    def configure(self, db, s, value, user):
        self.idle(db, s)
        ds = self.dataset(db, s, value["dataset_id"])
        c = frozen_course(db, s, self.settings)
        if ds.status != "READY":
            raise DomainValidationError("DATASET_NOT_READY", "请先完成数据解析")
        previous = self.parameters(db, s)
        state = (
            copy.deepcopy(previous)
            if previous and previous["dataset_id"] == ds.id
            else {
                "dataset_id": ds.id,
                "binding_id": uuid.uuid4().hex,
                "exercises": {e: defaults(c, e) for e in EXERCISES},
            }
        )
        state.pop("evidence_id", None)
        if value.get("exercise"):
            state["exercises"][value["exercise"]] = validate_parameters(
                c, value["exercise"], value["parameters"]
            )
        if previous and all(previous.get(k) == v for k, v in state.items()):
            return previous
        self.reset(s, {"submit"})
        ev = EvidenceService.create(
            db,
            session_id=s.id,
            evidence_type="POINTCLOUD_STATE",
            source="student",
            data=state,
        )
        audit(
            db,
            action="EXP03_PARAMETERS",
            session_id=s.id,
            user_id=user.id,
            detail={"evidence_id": ev.id, "exercise": value.get("exercise")},
        )
        self.refresh_steps(db, s)
        db.commit()
        return self.parameters(db, s)

    def bind_preset(self, db, s, user):
        self.idle(db, s)
        c = frozen_course(db, s, self.settings)
        rel = c.get("release")
        if not rel:
            raise DomainValidationError(
                "COURSE_NOT_RELEASED", "课程基准未发布，请完成准备后创建新的实验记录"
            )
        path = safe_path(self.root, self.root / rel["manifest_name"])
        self.hashes({str(path): rel["manifest_sha256"]})
        m = json.loads(path.read_text())
        self.hashes({f["path"]: f["sha256"] for f in m["frames"]})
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
        self.configure(db, s, {"dataset_id": ds.id}, user)
        return dataset_out(ds)

    def enqueue(self, db, s, ds, kind, payload, user):
        self.idle(db, s)
        payload = {**payload, "kind": kind, "experiment_code": "EXP03"}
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
        if kind == "PC_ASSESS":
            self.refresh_steps(db, s)
        audit(
            db,
            action="EXP03_JOB_QUEUED",
            session_id=s.id,
            user_id=user.id,
            detail={"job_id": j.id, "kind": kind, "exercise": payload.get("exercise")},
        )
        db.commit()
        return job_out(j)

    def run(self, db, s, value, user):
        state = self.parameters(db, s)
        c = frozen_course(db, s, self.settings)
        if not state:
            raise DomainValidationError("DATA_REQUIRED", "请先选择数据")
        ds = self.dataset(db, s, state["dataset_id"])
        e = value["exercise"]
        p = state["exercises"][e]
        if (
            ds.status != "READY"
            or ds.manifest_json.get("coordinate_frame") != "base_link"
        ):
            raise DomainValidationError(
                "INVALID_COORDINATES", "需要有效的 base_link 米制点云及可信变换"
            )
        scope = value["scope"]
        rel = c.get("release")
        hashes = {}
        if scope == "assessment":
            if e not in REQUIRED or ds.source != "preset" or not rel:
                raise DomainValidationError(
                    "COURSE_REQUIRED", "正式验收仅用于已发布课程的必修实验"
                )
            path = self.root / rel["standards_name"]
            self.hashes({str(path): rel["standards_sha256"]})
            hashes[str(path)] = rel["standards_sha256"]
            frames = json.loads(path.read_text())["frames"]
        elif scope == "frame":
            frames = [self.frame(ds, value.get("frame_id"))]
        else:
            frames = [
                f for f in ds.manifest_json["frames"] if f["split"] == "practice"
            ][: c["practice_frame_limit"]]
        if not frames:
            raise DomainValidationError("EMPTY_DATA", "没有可运行的帧")
        for f in frames:
            hashes[f["path"]] = f["sha256"]
            if f.get("labels_path"):
                hashes[f["labels_path"]] = f["labels_sha256"]
        if ds.source == "preset":
            hashes[str(self.root / rel["manifest_name"])] = rel["manifest_sha256"]
        self.hashes(hashes)
        return self.enqueue(
            db,
            s,
            ds,
            "PC_ASSESS" if scope == "assessment" else "PC_RUN",
            dict(
                exercise=e,
                scope=scope,
                parameters=p,
                parameter_digest=digest(e, p),
                configuration_sha256=sha256_json(
                    {k: v for k, v in c.items() if k != "release"}
                ),
                course=c,
                frames=frames,
                file_hashes=hashes,
                dataset_digest=sha256_json(ds.manifest_json),
                binding_id=state.get("binding_id"),
            ),
            user,
        )

    def complete_job(self, db, j, result):
        import numpy as np
        from ..pointcloud_quality import quality, subset_mask
        from ..perception_metrics import validate_box

        lock_session(db, j.session_id)
        s = db.get(ExperimentSession, j.session_id)
        if s.submission or s.revision != j.revision:
            raise DomainValidationError("STALE_JOB", "任务输入已失效")
        ds = self.dataset(db, s, j.dataset_id)
        self.hashes(result["file_hashes"])
        if j.kind in ("INSPECT", "IMPORT", "PCD_IMPORT"):
            ds.manifest_json = {**ds.manifest_json, **result["manifest"]}
            ds.status = "INSPECTED" if j.kind == "INSPECT" else "READY"
            ds.error = None
        else:
            req = j.payload_json
            self.hashes(req["file_hashes"])
            if any(
                result["file_hashes"].get(path) != value
                for path, value in req["file_hashes"].items()
            ):
                raise DomainValidationError(
                    "MATERIAL_CHANGED", "运行缺少完整输入哈希或材料发生变化"
                )
            for k in (
                "exercise",
                "scope",
                "parameters",
                "parameter_digest",
                "dataset_digest",
                "configuration_sha256",
            ):
                if result.get(k) != req[k]:
                    raise DomainValidationError(
                        "RESULT_INPUT_MISMATCH", "运行参数或数据关联错误"
                    )
            ids = [f["id"] for f in req["frames"]]
            if result.get("frame_ids") != ids or set(result.get("frames", {})) != set(
                ids
            ):
                raise DomainValidationError("RESULT_INCOMPLETE", "运行缺少帧")
            recalculated = []
            for frame in req["frames"]:
                v = result["frames"][frame["id"]]
                stat = v["statistics"]
                layers = v["layers"]
                source = np.load(frame["path"], allow_pickle=False)
                if (
                    "output" not in layers
                    or not isinstance(stat.get("duration_ms"), (int, float))
                    or not math.isfinite(stat["duration_ms"])
                    or stat["duration_ms"] < 0
                ):
                    raise DomainValidationError("RESULT_INCOMPLETE", "缺少输出或耗时")
                for layer, path in layers.items():
                    target = safe_path(self.root, path)
                    if (
                        target.parent != self.root / "jobs" / j.id
                        or path not in result["file_hashes"]
                    ):
                        raise DomainValidationError(
                            "INVALID_ARTIFACT", "产物不属于当前任务"
                        )
                    points = np.load(target, allow_pickle=False)
                    if (
                        points.ndim != 2
                        or points.shape[1] != 4
                        or not np.isfinite(points).all()
                        or len(points) != stat["layer_points"].get(layer)
                    ):
                        raise DomainValidationError(
                            "INVALID_STATISTICS", "产物与统计不一致"
                        )
                output = np.load(layers["output"], allow_pickle=False)
                if (
                    stat["raw_points"] != len(source)
                    or stat["output_points"] != len(output)
                    or stat["object_count"] != len(v["objects"])
                    or stat != result["frame_statistics"].get(frame["id"])
                ):
                    raise DomainValidationError("INVALID_STATISTICS", "逐帧统计不一致")
                for b in v["objects"]:
                    validate_box(b)
                if req["exercise"] in (
                    "crop",
                    "statistical",
                    "radius",
                    "ray",
                    "ransac",
                ):
                    subset_mask(source, output)
                if frame.get("labels_path"):
                    recalculated.append(
                        quality(
                            req["exercise"],
                            req["parameters"],
                            source,
                            np.load(frame["labels_path"], allow_pickle=False),
                            output,
                            v["objects"],
                            frame["truth"],
                            req["course"],
                        )
                    )
            measured = (
                {k: float(min(x[k] for x in recalculated)) for k in recalculated[0]}
                if recalculated
                else {}
            )
            if result.get("quality") != measured:
                raise DomainValidationError(
                    "INVALID_METRICS", "质量指标与原始证据不一致"
                )
            if j.kind == "PC_ASSESS" and not measured:
                raise DomainValidationError("QUALITY_MISSING", "缺少标准样本质量证据")
            ev = EvidenceService.create(
                db,
                session_id=s.id,
                evidence_type="POINTCLOUD_RUN",
                source="pointcloud_worker",
                data={
                    "job_id": j.id,
                    "exercise": req["exercise"],
                    "kind": j.kind,
                    "quality": measured,
                    "result_sha256": sha256_json(result),
                },
            )
            db.add(
                PerceptionRun(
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
            )
            db.flush()
        j.status = "SUCCEEDED"
        j.stage = "已完成"
        j.progress = 100
        j.result_json = result
        self.refresh_steps(db, s)
        audit(
            db,
            action="EXP03_JOB_COMPLETED",
            session_id=s.id,
            user_id=None,
            detail={"job_id": j.id},
        )
        db.commit()

    def current_assessment(self, db, s, e):
        state = self.parameters(db, s)
        jobs = list(
            db.scalars(
                select(PerceptionJob)
                .where(
                    PerceptionJob.session_id == s.id, PerceptionJob.kind == "PC_ASSESS"
                )
                .order_by(PerceptionJob.created_at.desc(), PerceptionJob.id.desc())
            )
        )
        j = next((j for j in jobs if j.payload_json.get("exercise") == e), None)
        if (
            not state
            or not j
            or j.status != "SUCCEEDED"
            or j.dataset_id != state["dataset_id"]
            or j.payload_json.get("binding_id") != state.get("binding_id")
            or j.payload_json["parameter_digest"] != digest(e, state["exercises"][e])
        ):
            return None
        return db.scalar(select(PerceptionRun).where(PerceptionRun.job_id == j.id))

    def comparisons(self, db, s):
        return self.evidence_data(db, s, "POINTCLOUD_COMPARISONS") or {"items": {}}

    def compare(self, db, s, value, user):
        self.idle(db, s)
        state = self.parameters(db, s)
        e = value["exercise"]
        a, b = [self.run_record(db, s, value[k]) for k in ("run_a", "run_b")]
        allowed = {e, *({"radius": "statistical", "ransac": "ray"}.get(e, e),)}
        if (
            not state
            or any(
                r.kind != "PC_RUN"
                or r.dataset_id != state["dataset_id"]
                or r.snapshot_json["exercise"] not in allowed
                for r in (a, b)
            )
            or a.snapshot_json["frame_ids"] != b.snapshot_json["frame_ids"]
            or a.id == b.id
        ):
            raise DomainValidationError(
                "COMPARISON_MISMATCH", "请选择同一数据与同一片段的两次有效运行"
            )
        if b.snapshot_json["exercise"] != e or b.snapshot_json[
            "parameter_digest"
        ] != digest(e, state["exercises"][e]):
            raise DomainValidationError("STALE_COMPARISON", "运行 B 与当前参数不一致")
        if any(fid not in a.snapshot_json["frame_ids"] for fid in value["frame_ids"]):
            raise DomainValidationError("INVALID_FRAME", "观察帧不属于本次运行")
        if (
            a.snapshot_json["exercise"] == e
            and a.snapshot_json["parameter_digest"]
            == b.snapshot_json["parameter_digest"]
        ):
            raise DomainValidationError(
                "NO_PARAMETER_CHANGE", "两次运行没有有效参数变化"
            )
        items = copy.deepcopy(self.comparisons(db, s)["items"])
        items[e] = {
            **value,
            "dataset_id": state["dataset_id"],
            "parameter_digest": b.snapshot_json["parameter_digest"],
        }
        ev = EvidenceService.create(
            db,
            session_id=s.id,
            evidence_type="POINTCLOUD_COMPARISONS",
            source="student",
            data={"items": items},
        )
        audit(
            db,
            action="EXP03_COMPARISON",
            session_id=s.id,
            user_id=user.id,
            detail={"evidence_id": ev.id, "exercise": e},
        )
        self.refresh_steps(db, s)
        db.commit()
        return self.comparisons(db, s)

    def process(self, db, s, e):
        state = self.parameters(db, s)
        c = frozen_course(db, s, self.settings)
        if not state:
            return None, None, None
        runs = [
            r
            for r in self.runs(db, s)
            if r.kind == "PC_RUN"
            and r.dataset_id == state["dataset_id"]
            and r.snapshot_json["exercise"] == e
            and r.snapshot_json["scope"] == "clip"
        ]
        base = next(
            (
                r
                for r in reversed(runs)
                if r.snapshot_json["parameter_digest"] == digest(e, defaults(c, e))
            ),
            None,
        )
        variant = next(
            (
                r
                for r in reversed(runs)
                if r.snapshot_json["parameter_digest"]
                == digest(e, state["exercises"][e])
                and r.snapshot_json["parameter_digest"] != digest(e, defaults(c, e))
            ),
            None,
        )
        comp = self.comparisons(db, s)
        item = comp["items"].get(e)
        # A saved comparison selects a concrete run. Repeating identical parameters
        # must not erase that evidence or force the student to rewrite the note.
        selected = next((r for r in runs if item and r.id == item["run_b"]), None)
        if selected and selected.snapshot_json["parameter_digest"] == digest(
            e, state["exercises"][e]
        ) and selected.snapshot_json["parameter_digest"] != digest(e, defaults(c, e)):
            variant = selected
        if not (
            base
            and variant
            and item
            and item["dataset_id"] == state["dataset_id"]
            and item["run_b"] == variant.id
            and item["parameter_digest"] == variant.snapshot_json["parameter_digest"]
        ):
            return base, variant, None
        # The selected A must be an actual baseline, not an unrelated prior result.
        a = self.run_record(db, s, item["run_a"])
        if (
            a.snapshot_json["parameter_digest"] != digest(e, defaults(c, e))
            or a.snapshot_json["frame_ids"] != variant.snapshot_json["frame_ids"]
        ):
            return base, variant, None
        return a, variant, comp

    def score(self, db, s):
        if s.submission:
            return (
                s.submission.snapshot_json["score"],
                s.submission.snapshot_json["pointcloud"]["acceptance"],
            )
        c = frozen_course(db, s, self.settings)
        state = self.parameters(db, s)
        items = []
        reasons = []
        complete = True
        ds = self.dataset(db, s, state["dataset_id"]) if state else None

        def add(k, name, maximum, fraction, reason, ev, value=None, threshold=None):
            items.append(
                dict(
                    id=k,
                    name=name,
                    score=round(maximum * max(0, min(1, fraction)), 2),
                    max_score=maximum,
                    reason=reason,
                    evidence_ids=ev,
                    value=value,
                    threshold=threshold,
                )
            )

        ready = bool(
            ds and ds.source == "preset" and ds.status == "READY" and c.get("release")
        )
        add(
            "data",
            "课程数据与坐标",
            c["weights"]["data"],
            int(ready),
            "课程材料已绑定" if ready else "请选择已发布课程数据；自带数据仅供练习",
            [state["evidence_id"]] if state else [],
        )
        if not ready:
            reasons.append("正式课程数据未准备完成")
        for e in c["exercises"]:
            key = e["id"]
            if not e["required"]:
                continue
            a, b, comparison = self.process(db, s, key)
            parts = [bool(a), bool(b), bool(comparison)]
            add(
                key + "_process",
                e["name"] + " · 操作",
                e["process_weight"],
                sum(parts) / 3 if ready else 0,
                "默认参数结果、调参运行、同帧观察：" + str(sum(parts)) + "/3",
                [r.evidence_id for r in (a, b) if r]
                + ([comparison["evidence_id"]] if comparison else []),
            )
            if not all(parts):
                reasons.append(e["name"] + "缺少默认参数结果、调参运行或有效对比")
            r = self.current_assessment(db, s, key)
            refs = (c.get("release") or {}).get("references", {}).get(key, {})
            values = r.snapshot_json["quality"] if r else {}
            fraction = min((values.get(k, 0) / v for k, v in refs.items()), default=0)
            good = bool(
                r
                and refs
                and fraction >= c["reference_fraction"]
                and (key != "crop" or values.get("selection_correctness") == 1)
            )
            complete &= bool(r and refs)
            add(
                key + "_quality",
                e["name"] + " · 标准样本",
                e["quality_weight"],
                fraction,
                "达到质量约束" if good else f"未完成或未达到标准样本基准的 {c['reference_fraction'] * 100:g}%",
                [r.evidence_id] if r else [],
                values,
                {
                    k: (
                        1.0
                        if k == "selection_correctness"
                        else v * c["reference_fraction"]
                    )
                    for k, v in refs.items()
                },
            )
            if not good:
                reasons.append(e["name"] + "标准样本质量未达标")
        answers = {
            a.question_id: a.answer_text
            for a in db.scalars(
                select(StudentAnswer).where(StudentAnswer.session_id == s.id)
            )
        }
        qs = [q for q in c["answers"] if q["kind"] == "choice"]
        correct = sum(answers.get(q["id"]) == q["correct"] for q in qs)
        ev = latest_evidence(db, s.id, "STUDENT_ANSWER")
        add(
            "questions",
            "实验理解",
            c["weights"]["questions"],
            correct / len(qs),
            f"{correct}/{len(qs)} 题正确",
            [ev.id] if ev else [],
        )
        total = round(sum(i["score"] for i in items), 2)
        if any(
            not answers.get(q["id"], "").strip()
            for q in c["answers"]
            if q.get("required")
        ):
            reasons.append("请完成必答题与综合分析")
        if total < c["pass_score"]:
            reasons.append(f'总分 {total} < {c["pass_score"]}')
        if not complete:
            reasons.insert(0, "六项必修的正式验收尚未全部完成")
        return {"total": total, "max_score": 100, "items": items}, {
            "completed": complete,
            "passed": bool(ready and complete and not reasons),
            "reasons": reasons,
        }

    def refresh_steps(self, db, s):
        state = self.parameters(db, s)
        c = frozen_course(db, s, self.settings)
        answers = {
            a.question_id: a.answer_text
            for a in db.scalars(
                select(StudentAnswer).where(StudentAnswer.session_id == s.id)
            )
        }
        for step in s.steps:
            ev = None
            if (
                step.step_code == "data"
                and state
                and self.dataset(db, s, state["dataset_id"]).source == "preset"
            ):
                ev = latest_evidence(db, s.id, "POINTCLOUD_STATE")
            elif step.step_code in REQUIRED:
                a, b, comp = self.process(db, s, step.step_code)
                assessment = self.current_assessment(db, s, step.step_code)
                if a and b and comp and assessment:
                    ev = latest_evidence(db, s.id, "POINTCLOUD_COMPARISONS")
            elif step.step_code == "submit" and all(
                answers.get(q["id"], "").strip()
                for q in c["answers"]
                if q.get("required")
            ):
                ev = latest_evidence(db, s.id, "STUDENT_ANSWER")
            if ev:
                self.finish(db, s, step.step_code, ev)
            else:
                step.status = "PENDING"
                step.completed_at = None
                step.evidence_id = None
        if not all(st.status == "COMPLETED" for st in s.steps):
            s.status = "RUNNING"
        s.score_preview = self.score(db, s)[0]["total"]
        db.flush()

    def refresh_answers(self, db, s):
        self.refresh_steps(db, s)

    def exercise_progress(self, db, s):
        """Return an explicit student-facing completion checklist per exercise.

        Score text alone used to expose only ``1/3`` for the process evidence and
        silently left the independent assessment out of that count.  Keep the
        authoritative decision in the backend so every client explains the same
        four requirements that ``refresh_steps`` enforces.
        """
        progress = {}
        for item in frozen_course(db, s, self.settings)["exercises"]:
            key = item["id"]
            baseline, variant, comparison = self.process(db, s, key)
            assessment = self.current_assessment(db, s, key) if item["required"] else None
            checks = {
                "baseline": bool(baseline),
                "variant": bool(variant),
                "comparison": bool(comparison),
                "assessment": bool(assessment),
            }
            required_checks = list(checks) if item["required"] else ["baseline", "variant", "comparison"]
            progress[key] = {
                **checks,
                "completed_count": sum(checks[name] for name in required_checks),
                "total": len(required_checks),
                "completed": all(checks[name] for name in required_checks),
            }
        return progress

    def preflight(self, db, s):
        self.idle(db, s)
        self.refresh_steps(db, s)
        score, acceptance = self.score(db, s)
        if not acceptance["completed"] or any(
            st.status != "COMPLETED" for st in s.steps
        ):
            raise DomainValidationError(
                "POINTCLOUD_INCOMPLETE", "请完成六项必修、参数结果比对、实验完成检查与必答题"
            )
        state = self.parameters(db, s)
        ds = self.dataset(db, s, state["dataset_id"])
        c = frozen_course(db, s, self.settings)
        bundle = {}
        for e in REQUIRED:
            a, b, comp = self.process(db, s, e)
            r = self.current_assessment(db, s, e)
            for record in (a, b, r):
                if record.sha256 != sha256_json(
                    record.snapshot_json
                ) or record.snapshot_json["dataset_digest"] != sha256_json(
                    ds.manifest_json
                ):
                    raise DomainValidationError(
                        "MATERIAL_CHANGED", "运行记录或数据清单变化"
                    )
                self.hashes(record.snapshot_json["file_hashes"])
            from ..pointcloud_report import representative, parameter_rows

            fid = comp["items"][e]["frame_ids"][0]
            original = next(f for f in ds.manifest_json["frames"] if f["id"] == fid)
            out = b.snapshot_json["frames"][fid]
            view = representative(
                original["path"], out["layers"]["output"], out["objects"]
            )
            bundle[e] = {
                "parameter_rows": parameter_rows(
                    c, e, a.snapshot_json["parameters"], b.snapshot_json["parameters"]
                ),
                "representative_view": view,
                "frame_id": fid,
                "baseline": run_out(a),
                "variant": run_out(b),
                "comparison": comp["items"][e],
                "assessment": run_out(r),
            }
        optional = [
            r
            for r in self.runs(db, s)
            if r.snapshot_json.get("exercise") not in REQUIRED
            and r.kind == "PC_RUN"
            and r.dataset_id == ds.id
        ]
        for r in optional:
            if r.sha256 != sha256_json(r.snapshot_json):
                raise DomainValidationError("MATERIAL_CHANGED", "拓展实验记录变化")
            self.hashes(r.snapshot_json["file_hashes"])
        self.hashes({f["path"]: f["sha256"] for f in ds.manifest_json["frames"]})
        return dict(
            course=public_course(c),
            dataset=dataset_out(ds),
            parameters=state,
            bundle=bundle,
            optional=[run_out(r) for r in optional],
            score=score,
            acceptance=acceptance,
        ), list(
            db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == s.id))
        )

    def overview(self, db, s):
        state = self.parameters(db, s)
        score, acceptance = self.score(db, s)
        jobs = list(
            db.scalars(
                select(PerceptionJob)
                .where(PerceptionJob.session_id == s.id)
                .order_by(PerceptionJob.created_at.desc())
            )
        )
        return dict(
            session_id=s.id,
            session_status=s.status,
            course=public_course(frozen_course(db, s, self.settings)),
            capabilities=self.capabilities(),
            parameters=state,
            datasets=[dataset_out(d) for d in self.datasets(db, s)],
            jobs=[job_out(j) for j in jobs],
            runs=[run_out(r) for r in self.runs(db, s)],
            comparisons=self.comparisons(db, s),
            exercise_progress=self.exercise_progress(db, s),
            score=score,
            acceptance=acceptance,
            steps=[{"code": st.step_code, "status": st.status} for st in s.steps],
        )
