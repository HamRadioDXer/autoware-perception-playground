from __future__ import annotations

from .calibration_dispatch import calibration_service

from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, load_yaml
from ..enums import CaptureStatus, EvidenceType, STEP_CODES, StepStatus
from ..models import Capture, Evidence, ExperimentSession, StudentAnswer


class ScoringService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.evaluators: dict[str, Callable[..., tuple[float, str, list[int]]]] = {
            "sensor_required_online_ratio": self._sensor_online,
            "sensor_frequency_quality": self._frequency_quality,
            "max_time_offset": self._time_sync,
            "capture_validation": self._capture,
            "operation_compliance": self._operation,
            "installation_answers_complete": self._installation_answers_complete,
            "lidar_pointcloud_available": self._lidar_pointcloud_available,
            "capture_bag_downloaded": self._capture_bag_downloaded,
        }

    @staticmethod
    def _latest(evidences: list[Evidence], evidence_type: str) -> Evidence | None:
        matches = [item for item in evidences if item.evidence_type == evidence_type]
        return max(matches, key=lambda item: item.created_at) if matches else None

    def calculate(self, db: Session, session: ExperimentSession, *, persist_preview: bool = True) -> dict[str, Any]:
        if session.experiment_code == "EXP02":
            from .sensor_config import SensorConfigurationService
            score = SensorConfigurationService(self.settings).score(db, session)
            if persist_preview and session.submission is None:
                session.score_preview = score["total"]
                db.flush()
            return score
        if session.experiment_code in {"EXP03", "EXP04", "EXP05", "EXP06", "EXP07", "EXP08", "EXP10"}:
            from .calibration import CalibrationService
            score, _ = calibration_service(self.settings, session.experiment_code).score(db, session)
            if persist_preview and session.submission is None:
                session.score_preview = score["total"]
                db.flush()
            return score
        definition = load_yaml(self.settings.rule_file(session.experiment_code))
        evidences = list(db.scalars(select(Evidence).where(Evidence.session_id == session.id)))
        items: list[dict[str, Any]] = []
        for rule in definition.get("rules", []):
            maximum = float(rule.get("max_score", 0))
            evaluator_name = str(rule.get("evaluator", ""))
            evaluator = self.evaluators.get(evaluator_name)
            if evaluator is None:
                earned, reason, evidence_ids = 0.0, f"Unknown evaluator: {evaluator_name}", []
            else:
                fraction, reason, evidence_ids = evaluator(
                    db=db,
                    session=session,
                    evidences=evidences,
                    params=rule.get("params", {}),
                )
                earned = round(max(0.0, min(1.0, fraction)) * maximum, 2)
            items.append(
                {
                    "id": str(rule.get("id")),
                    "name": str(rule.get("name", rule.get("id"))),
                    "score": earned,
                    "max_score": maximum,
                    "reason": reason,
                    "evidence_ids": evidence_ids,
                }
            )
        total = round(sum(item["score"] for item in items), 2)
        maximum = round(sum(item["max_score"] for item in items), 2)
        if persist_preview:
            session.score_preview = total
            db.flush()
        return {"total": total, "max_score": maximum, "items": items}

    def _sensor_online(self, *, evidences: list[Evidence], params: dict[str, Any], **_: Any) -> tuple[float, str, list[int]]:
        evidence = self._latest(evidences, EvidenceType.INSTALLATION_CHECK.value)
        if evidence is None or not evidence.json_data:
            return 0.0, "No installation evidence", []
        data = evidence.json_data
        required = int(data.get("required_sensor_count", 0))
        online = int(data.get("required_sensor_online_count", 0))
        ratio = online / required if required else 0.0
        pass_ratio = float(params.get("pass_ratio", 0.8))
        fraction = ratio if ratio >= pass_ratio else 0.0
        return fraction, f"{online}/{required} required sensors online", [evidence.id]

    def _installation_answers_complete(self, *, db: Session, session: ExperimentSession, evidences: list[Evidence], **_: Any) -> tuple[float, str, list[int]]:
        evidence = self._latest(evidences, EvidenceType.INSTALLATION_CHECK.value)
        if evidence is None or not evidence.json_data:
            return 0.0, "请先完成安装观察并勾选全部项目", []
        definition = load_yaml(self.settings.rule_file(session.experiment_code))
        required_items = {str(item) for item in definition.get("manual_installation_items", [])}
        checked = {str(key) for key, value in (evidence.json_data.get("manual_items") or {}).items() if value is True}
        required_answers = {str(item["id"]) for item in definition.get("answers", []) if item.get("required")}
        answered = {
            item.question_id
            for item in db.scalars(select(StudentAnswer).where(StudentAnswer.session_id == session.id))
            if item.answer_text.strip()
        }
        missing_checks = sorted(required_items - checked)
        missing_answers = sorted(required_answers - answered)
        if missing_checks or missing_answers:
            parts = []
            if missing_checks:
                parts.append(f"还有 {len(missing_checks)} 项安装观察未勾选")
            if missing_answers:
                parts.append(f"还有 {len(missing_answers)} 道问题未回答")
            return 0.0, "；".join(parts), [evidence.id]
        return 1.0, "安装观察已全部勾选，必答问题已完成", [evidence.id]

    def _lidar_pointcloud_available(self, *, evidences: list[Evidence], **_: Any) -> tuple[float, str, list[int]]:
        evidence = self._latest(evidences, EvidenceType.CONNECTIVITY_SNAPSHOT.value)
        if evidence is None or not evidence.json_data:
            return 0.0, "请先执行通信检查", []
        lidars = [item for item in evidence.json_data.get("sensors", []) if item.get("sensor_type") == "lidar"]
        visible = next((item for item in lidars if item.get("online") is True and float(item.get("hz") or 0) > 0), None)
        if visible is None:
            return 0.0, "未检测到持续到达的激光雷达点云", [evidence.id]
        hz = float(visible.get("hz") or 0)
        return 1.0, f"激光雷达点云已显示（{hz:.1f} Hz）", [evidence.id]

    def _capture_bag_downloaded(self, *, evidences: list[Evidence], **_: Any) -> tuple[float, str, list[int]]:
        downloaded = [
            item for item in evidences
            if item.evidence_type == EvidenceType.CAPTURE_RESULT.value
            and (item.json_data or {}).get("event") == "BAG_DOWNLOADED"
        ]
        if not downloaded:
            return 0.0, "录制完成后请下载一次 Bag 数据文件", []
        evidence = max(downloaded, key=lambda item: item.created_at)
        name = str((evidence.json_data or {}).get("file_name") or "Bag")
        return 1.0, f"已下载数据文件：{name}", [evidence.id]

    def _frequency_quality(self, *, evidences: list[Evidence], **_: Any) -> tuple[float, str, list[int]]:
        evidence = self._latest(evidences, EvidenceType.CONNECTIVITY_SNAPSHOT.value)
        if evidence is None or not evidence.json_data:
            return 0.0, "No connectivity evidence", []
        sensors = [item for item in evidence.json_data.get("sensors", []) if item.get("required")]
        if not sensors:
            return 0.0, "Required sensor status is UNKNOWN", [evidence.id]
        points = sum(1.0 if item.get("quality") == "PASS" else 0.5 if item.get("quality") == "WARNING" else 0.0 for item in sensors)
        return points / len(sensors), f"Frequency quality points {points:g}/{len(sensors)}", [evidence.id]

    def _time_sync(self, *, evidences: list[Evidence], params: dict[str, Any], **_: Any) -> tuple[float, str, list[int]]:
        evidence = self._latest(evidences, EvidenceType.TIME_SYNC_SNAPSHOT.value)
        if evidence is None or not evidence.json_data:
            return 0.0, "No time-sync evidence", []
        offset = evidence.json_data.get("max_offset_ms")
        if not isinstance(offset, (int, float)):
            return 0.0, "Maximum time offset is UNKNOWN", [evidence.id]
        excellent = float(params.get("excellent_ms", 5))
        passing = float(params.get("pass_ms", 20))
        fraction = 1.0 if offset <= excellent else 0.8 if offset <= passing else 0.0
        return fraction, f"Maximum offset {float(offset):.3f} ms", [evidence.id]

    def _capture(self, *, db: Session, session: ExperimentSession, evidences: list[Evidence], **_: Any) -> tuple[float, str, list[int]]:
        capture = db.scalar(
            select(Capture)
            .where(Capture.session_id == session.id)
            .order_by(Capture.created_at.desc())
        )
        evidence = self._latest(evidences, EvidenceType.CAPTURE_RESULT.value)
        if capture is None:
            return 0.0, "No capture attempt", []
        fraction = 1.0 if capture.validation_status == CaptureStatus.PASS.value else 0.5 if capture.validation_status == CaptureStatus.PARTIAL.value else 0.0
        return fraction, f"Capture validation: {capture.validation_status or capture.status}", [evidence.id] if evidence else []

    def _operation(self, *, db: Session, session: ExperimentSession, **_: Any) -> tuple[float, str, list[int]]:
        points = 0
        reasons: list[str] = []
        active_codes = set(STEP_CODES)
        active_steps = [step for step in session.steps if step.step_code in active_codes]
        completed_steps = [step for step in active_steps if step.status == StepStatus.COMPLETED.value]
        times = [step.completed_at for step in completed_steps if step.completed_at]
        if len(completed_steps) == len(active_steps) and times == sorted(times):
            points += 2
            reasons.append("ordered steps")
        capture = db.scalar(select(Capture).where(Capture.session_id == session.id, Capture.validation_status == CaptureStatus.PASS.value))
        if capture and capture.dataset_name.startswith("exp01_"):
            points += 2
            reasons.append("valid dataset name")
        definition = load_yaml(self.settings.rule_file(session.experiment_code))
        required_answers = {str(item["id"]) for item in definition.get("answers", []) if item.get("required")}
        answered = set(db.scalars(select(StudentAnswer.question_id).where(StudentAnswer.session_id == session.id)))
        if required_answers.issubset(answered):
            points += 2
            reasons.append("required answers complete")
        if capture:
            points += 2
            reasons.append("valid capture saved")
        # There is intentionally no endpoint capable of issuing dangerous commands.
        points += 2
        reasons.append("read-only experiment control policy")
        return points / 10.0, ", ".join(reasons) or "No compliance evidence", []
