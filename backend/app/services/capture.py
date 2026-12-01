from __future__ import annotations

import json
import hashlib
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from ..config import Settings, canonical_json, load_yaml
from ..enums import CaptureStatus, EvidenceType, SessionStatus, StepStatus
from ..errors import ConflictError, DomainValidationError, NotFoundError
from ..models import Capture, User
from .common import assert_session_access, audit, get_session_or_404
from .evidence import EvidenceService
from .experiment import EDITABLE_STATUSES, ExperimentService


def _safe_resolve_child(root: Path, child: Path) -> Path:
    root_resolved = root.resolve()
    child_resolved = child.resolve()
    if child_resolved != root_resolved and root_resolved not in child_resolved.parents:
        raise DomainValidationError("UNSAFE_CAPTURE_PATH", "Capture path escapes its assigned directory")
    return child_resolved


def hash_bag_files(root: Path) -> dict[str, str]:
    root = root.resolve()
    hashes: dict[str, str] = {}
    if not root.is_dir():
        return hashes
    for bag_file in sorted(path for path in root.rglob("*") if path.is_file() and path.suffix in {".mcap", ".db3"}):
        resolved = _safe_resolve_child(root, bag_file)
        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[str(resolved.relative_to(root))] = digest.hexdigest()
    return hashes


class CaptureValidator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _requirements(self, experiment: dict[str, Any]) -> dict[str, dict[str, Any]]:
        vehicle = load_yaml(self.settings.config_file("vehicle.yaml"))
        topics_config = load_yaml(self.settings.config_file("topics.yaml"))
        topics = topics_config.get("sensors", topics_config)
        required_ids = {
            str(item.get("id"))
            for item in vehicle.get("sensors", [])
            if isinstance(item, dict) and item.get("required") is True
        }
        requirements: dict[str, dict[str, Any]] = {}
        for sensor_id in required_ids:
            cfg = topics.get(sensor_id, {})
            topic = cfg.get("topic", cfg.get("image_topic", cfg.get("fix_topic")))
            if topic:
                requirements[str(topic)] = {
                    "sensor_id": sensor_id,
                    "min_hz": float(cfg.get("min_hz", 0)),
                    "required": True,
                }
        return requirements

    @staticmethod
    def _metadata_topics(path: Path) -> tuple[float | None, dict[str, int]]:
        metadata_path = path / "metadata.yaml"
        if not metadata_path.is_file():
            return None, {}
        try:
            value = yaml.safe_load(metadata_path.read_text(encoding="utf-8")) or {}
            info = value.get("rosbag2_bagfile_information", value)
            duration_raw = info.get("duration", {})
            duration_ns = duration_raw.get("nanoseconds") if isinstance(duration_raw, dict) else None
            duration = float(duration_ns) / 1e9 if isinstance(duration_ns, (int, float)) else None
            counts: dict[str, int] = {}
            for entry in info.get("topics_with_message_count", []):
                metadata = entry.get("topic_metadata", {})
                name = metadata.get("name")
                count = entry.get("message_count")
                if name and isinstance(count, int):
                    counts[str(name)] = count
            return duration, counts
        except (OSError, yaml.YAMLError, AttributeError, TypeError):
            return None, {}

    def validate(self, capture: Capture, result: dict[str, Any]) -> dict[str, Any]:
        experiment = load_yaml(self.settings.rule_file("EXP01"))
        capture_config = experiment.get("capture", {})
        output_root = Path(capture.path)
        reported = result.get("output_path")
        output_path = _safe_resolve_child(output_root, Path(reported) if reported else output_root)
        files = [path for path in output_path.rglob("*") if path.is_file()]
        size_bytes = sum(path.stat().st_size for path in files)
        bag_files = [path for path in files if path.suffix in {".mcap", ".db3"}]
        file_hashes = hash_bag_files(output_path)
        min_size = int(capture_config.get("minimum_size_bytes", self.settings.min_bag_size_bytes))
        validation = result.get("validation") if isinstance(result.get("validation"), dict) else {}
        actual_duration = validation.get("duration_sec", result.get("actual_duration_sec"))
        reported_topics = validation.get("topics", {})
        if not isinstance(reported_topics, dict):
            reported_topics = {}
        metadata_duration, metadata_counts = self._metadata_topics(output_path)
        if not isinstance(actual_duration, (int, float)):
            actual_duration = metadata_duration
        topics: dict[str, dict[str, Any]] = {}
        for topic, value in reported_topics.items():
            if isinstance(value, dict):
                topics[str(topic)] = dict(value)
            elif isinstance(value, int):
                topics[str(topic)] = {"messages": value}
        for topic, count in metadata_counts.items():
            topics.setdefault(topic, {})["messages"] = count

        checks: list[dict[str, Any]] = []
        checks.append({"id": "bag_files_exist", "passed": bool(bag_files), "detail": [p.name for p in bag_files]})
        checks.append({"id": "minimum_size", "passed": size_bytes >= min_size, "actual": size_bytes, "required": min_size})
        readable = validation.get("readable") is True
        checks.append({"id": "reader_open", "passed": readable, "detail": "validated by trusted Bag Manager" if readable else "missing reader proof"})
        duration_tolerance = float(capture_config.get("duration_tolerance", 0.9))
        duration_pass = isinstance(actual_duration, (int, float)) and float(actual_duration) >= capture.requested_duration_sec * duration_tolerance
        checks.append({"id": "duration", "passed": duration_pass, "actual": actual_duration, "required": capture.requested_duration_sec * duration_tolerance})

        requirements = self._requirements(experiment)
        message_tolerance = float(capture_config.get("message_tolerance", self.settings.capture_tolerance))
        topic_results: dict[str, Any] = {}
        for topic, requirement in requirements.items():
            observed = topics.get(topic, {})
            count = observed.get("messages")
            required_count = capture.requested_duration_sec * requirement["min_hz"] * message_tolerance
            count_pass = isinstance(count, int) and count >= required_count
            sample_pass = observed.get("sample_valid") is True
            topic_pass = count_pass and sample_pass
            topic_results[topic] = {
                **requirement,
                "messages": count,
                "required_messages": required_count,
                "sample_valid": observed.get("sample_valid"),
                "pass": topic_pass,
            }
        required_topics_pass = bool(requirements) and all(item["pass"] for item in topic_results.values())
        checks.append({"id": "required_topics", "passed": required_topics_pass, "topics": topic_results})
        passed = all(check["passed"] for check in checks)
        return {
            "status": CaptureStatus.PASS.value if passed else CaptureStatus.FAIL.value,
            "duration_sec": float(actual_duration) if isinstance(actual_duration, (int, float)) else None,
            "size_bytes": size_bytes,
            "dataset_name": capture.dataset_name,
            "files": sorted(str(path.relative_to(output_path)) for path in files),
            "checks": checks,
            "topics": topic_results,
            "file_hashes": file_hashes,
            "validator_source": "bag_manager_contract_and_backend_crosscheck",
        }


class CaptureService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.validator = CaptureValidator(settings)

    def _definition(self) -> dict[str, Any]:
        return load_yaml(self.settings.rule_file("EXP01"))

    def _topics(self) -> list[str]:
        topics_config = load_yaml(self.settings.config_file("topics.yaml"))
        topics_section = topics_config.get("sensors", topics_config)
        topics: list[str] = []
        for config in topics_section.values():
            if not isinstance(config, dict):
                continue
            for key in ("topic", "image_topic", "camera_info_topic", "fix_topic", "navsat_topic"):
                value = config.get(key)
                if isinstance(value, str) and value.startswith("/"):
                    topics.append(value)
        topics.extend(self._definition().get("capture", {}).get("include_optional_topics", []))
        return list(dict.fromkeys(topics))

    def create(
        self,
        db: Session,
        *,
        session_id: int,
        duration_sec: float,
        dataset_name: str,
        user: User,
        selected_topic_ids: list[str] | None = None,
        options_version: str | None = None,
        validate_after_recording: bool = False,
    ) -> Capture:
        if selected_topic_ids is not None:
            from .selected_capture import create
            return create(self,db,session_id,duration_sec,dataset_name,user,selected_topic_ids,options_version,validate_after_recording)
        session = get_session_or_404(db, session_id)
        assert_session_access(db, session, user)
        if session.status not in EDITABLE_STATUSES:
            raise ConflictError("SESSION_IMMUTABLE", "Submitted experiment sessions cannot start captures")
        definition = self._definition()
        capture_config = definition.get("capture", {})
        allowed = [float(value) for value in capture_config.get("allowed_duration_sec", [10])]
        if float(duration_sec) not in allowed or duration_sec > self.settings.max_capture_duration_sec:
            raise DomainValidationError("CAPTURE_DURATION_NOT_ALLOWED", "Capture duration is not allowed", {"allowed": allowed})
        pattern = str(capture_config.get("dataset_pattern", r"^[A-Za-z0-9][A-Za-z0-9_-]*$"))
        if not re.fullmatch(pattern, dataset_name):
            raise DomainValidationError("INVALID_DATASET_NAME", "Dataset name does not match experiment policy")
        active = (
            db.query(Capture)
            .filter(Capture.session_id == session.id, Capture.status.in_([CaptureStatus.PENDING.value, CaptureStatus.RUNNING.value, CaptureStatus.VALIDATING.value]))
            .first()
        )
        if active:
            raise ConflictError("CAPTURE_ALREADY_RUNNING", "A capture job is already active", {"capture_id": active.id})

        from .sensor_config import assert_capture_allowed, acquire_capture_resources
        assert_capture_allowed(db, session, ["camera", "lidar", "navigation"])

        student_no = session.student.student_no
        year = datetime.now(timezone.utc).year
        experiments_root = (self.settings.data_root / "experiments").resolve()
        output = _safe_resolve_child(
            experiments_root,
            experiments_root / str(year) / session.experiment_code / student_no / f"session_{session.id:06d}" / "capture" / dataset_name,
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists():
            raise ConflictError("CAPTURE_OUTPUT_EXISTS", "Assigned capture output already exists")
        job_id = uuid.uuid4().hex
        acquire_capture_resources(db, session, job_id, ["camera", "lidar", "navigation"])
        capture = Capture(
            session_id=session.id,
            job_id=job_id,
            requested_duration_sec=duration_sec,
            dataset_name=dataset_name,
            path=str(output),
            status=CaptureStatus.PENDING.value,
        )
        db.add(capture)
        db.flush()
        now = datetime.now(timezone.utc)
        capture_step = next((item for item in session.steps if item.step_code == "capture"), None)
        if capture_step is not None:
            capture_step.status = StepStatus.RUNNING.value
            capture_step.started_at = now
            capture_step.completed_at = None
            capture_step.evidence_id = None
        session.start_time = session.start_time or now
        session.status = SessionStatus.RUNNING.value
        request = {
            "schema_version": 1,
            "job_id": job_id,
            "capture_id": capture.id,
            "session_id": session.id,
            "duration_sec": duration_sec,
            "storage_id": capture_config.get("storage_id", "mcap"),
            "output_path": str(output),
            "topics": self._topics(),
            "read_only": True,
            "created_at": now.isoformat(),
        }
        request_dir = self.settings.bag_job_root / "requests"
        request_dir.mkdir(parents=True, exist_ok=True)
        temporary = request_dir / f".{job_id}.tmp"
        final = request_dir / f"{job_id}.request.json"
        temporary.write_text(canonical_json(request), encoding="utf-8")
        os.replace(temporary, final)
        audit(db, action="CAPTURE_REQUESTED", user_id=user.id, session_id=session.id, detail={"capture_id": capture.id, "job_id": job_id})
        db.commit()
        db.refresh(capture)
        return capture

    def refresh(self, db: Session, capture: Capture, actor_user_id: int | None = None) -> Capture:
        if capture.request_snapshot_json:
            from .selected_capture import refresh
            return refresh(self,db,capture,actor_user_id)
        if capture.status in {CaptureStatus.PASS.value, CaptureStatus.FAIL.value, CaptureStatus.PARTIAL.value, CaptureStatus.RECOVERY_REQUIRED.value}:
            return capture
        result_path = self.settings.bag_job_root / "results" / f"{capture.job_id}.result.json"
        if not result_path.is_file():
            return capture
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return capture
        if not isinstance(result, dict) or result.get("job_id") != capture.job_id:
            return capture
        state = str(result.get("status", "")).upper()
        if state in {"PENDING", "RUNNING"}:
            capture.status = state
            elapsed = result.get("elapsed_sec", result.get("actual_duration_sec"))
            capture.elapsed_sec = float(elapsed) if isinstance(elapsed, (int, float)) else None
            progress = result.get("progress_percent")
            if not isinstance(progress, (int, float)) and capture.elapsed_sec is not None:
                progress = min(100.0, capture.elapsed_sec / capture.requested_duration_sec * 100.0)
            capture.progress_percent = float(progress) if isinstance(progress, (int, float)) else None
            validation = result.get("validation") if isinstance(result.get("validation"), dict) else {}
            raw_topics = result.get("topics") if isinstance(result.get("topics"), dict) else validation.get("topics")
            raw_topics = raw_topics if isinstance(raw_topics, dict) else {}
            capture.topic_progress = {
                str(topic): value.get("messages", 0) if isinstance(value, dict) else value
                for topic, value in raw_topics.items()
            }
            if state == "RUNNING" and capture.started_at is None:
                capture.started_at = datetime.now(timezone.utc)
            db.commit()
            return capture
        if state not in {"COMPLETED", "PASS", "FAILED", "FAIL", "RECOVERY_REQUIRED", "INTERRUPTED"}:
            return capture
        terminal_status = CaptureStatus.FAIL.value
        if state in {"RECOVERY_REQUIRED", "INTERRUPTED"}:
            terminal_status = CaptureStatus.RECOVERY_REQUIRED.value
            validation = {
                "status": CaptureStatus.FAIL.value,
                "reason": result.get("error", result.get("reason", state)),
                "recovery_state": state,
            }
        elif state in {"FAILED", "FAIL"}:
            failure_reason = str(result.get("error", "BAG_MANAGER_FAILED"))
            if failure_reason.startswith("RECOVERY_REQUIRED"):
                terminal_status = CaptureStatus.RECOVERY_REQUIRED.value
                validation = {
                    "status": CaptureStatus.FAIL.value,
                    "reason": failure_reason,
                    "recovery_state": CaptureStatus.RECOVERY_REQUIRED.value,
                }
            else:
                validation = {"status": "FAIL", "reason": failure_reason}
        else:
            capture.status = CaptureStatus.VALIDATING.value
            validation = self.validator.validate(capture, result)
            terminal_status = str(validation["status"])
        capture.validation_json = validation
        capture.validation_status = str(validation["status"])
        capture.status = terminal_status
        capture.actual_duration_sec = validation.get("duration_sec")
        capture.size_bytes = validation.get("size_bytes")
        capture.completed_at = datetime.now(timezone.utc)
        if terminal_status != CaptureStatus.RECOVERY_REQUIRED.value:
            from .sensor_config import release_capture_resources
            release_capture_resources(db, capture.job_id)
        evidence = EvidenceService.create(
            db,
            session_id=capture.session_id,
            evidence_type=EvidenceType.CAPTURE_RESULT.value,
            source="bag_manager_and_capture_validator",
            data={"capture_id": capture.id, **validation},
        )
        session = capture.session
        step = next((item for item in session.steps if item.step_code == "capture"), None)
        if step:
            passed = capture.status == CaptureStatus.PASS.value
            step.status = StepStatus.COMPLETED.value if passed else StepStatus.FAILED.value
            step.evidence_id = evidence.id
            step.completed_at = capture.completed_at if passed else None
            ExperimentService(self.settings).recompute_submittable(session)
        audit(db, action="CAPTURE_VALIDATED", user_id=actor_user_id, session_id=capture.session_id, detail={"capture_id": capture.id, "status": capture.status})
        db.commit()
        db.refresh(capture)
        return capture

    def get(self, db: Session, *, capture_id: int, user: User) -> Capture:
        capture = db.get(Capture, capture_id)
        if capture is None:
            raise NotFoundError("Capture not found")
        assert_session_access(db, capture.session, user)
        return self.refresh(db, capture, user.id)

    def cancel(self,db,capture_id,user):
        from .selected_capture import ACTIVE, atomic
        capture=self.get(db,capture_id=capture_id,user=user)
        if capture.session.status not in EDITABLE_STATUSES:
            raise ConflictError("SESSION_IMMUTABLE","提交后不能取消采集")
        if not capture.request_snapshot_json:
            raise ConflictError("LEGACY_CAPTURE","旧版任务请通过原录制服务停止")
        if capture.status in ACTIVE:
            atomic(self.settings.bag_job_root/'cancel-v2'/f'{capture.job_id}.json',{'job_id':capture.job_id})
            audit(db,action='CAPTURE_CANCEL_REQUESTED',user_id=user.id,session_id=capture.session_id,detail={'capture_id':capture.id})
            db.commit()
        return capture

    def files(self,db,capture_id,user):
        capture=self.get(db,capture_id=capture_id,user=user)
        if capture.status in {'PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'}:
            return []
        root=_safe_resolve_child(self.settings.data_root/'experiments',Path(capture.path))
        result=[]
        for name,digest in (capture.validation_json or {}).get('file_hashes',{}).items():
            path=_safe_resolve_child(root,root/name)
            if path.is_file() and not path.is_symlink():
                result.append({'id':hashlib.sha256(name.encode()).hexdigest()[:24],'name':name,'size_bytes':path.stat().st_size,'sha256':digest})
        return result

    def download(self,db,capture_id,user,file_id):
        capture=self.get(db,capture_id=capture_id,user=user)
        entry=next((x for x in self.files(db,capture_id,user) if x['id']==file_id),None)
        if not entry:raise NotFoundError('采集文件不存在')
        root=_safe_resolve_child(self.settings.data_root/'experiments',Path(capture.path))
        path=_safe_resolve_child(root,root/entry['name'])
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
        if digest.hexdigest()!=entry['sha256']:
            raise ConflictError('CAPTURE_FILES_CHANGED','文件校验失败，材料已经变化')
        if user.role == 'student' and path.suffix.lower() in {'.mcap', '.db3'}:
            evidence = EvidenceService.create(
                db,
                session_id=capture.session_id,
                evidence_type=EvidenceType.CAPTURE_RESULT.value,
                source='authorized_bag_download',
                data={
                    'event': 'BAG_DOWNLOADED',
                    'capture_id': capture.id,
                    'file_name': entry['name'],
                    'sha256': entry['sha256'],
                    'size_bytes': entry['size_bytes'],
                },
            )
            session = get_session_or_404(db, capture.session_id)
            ExperimentService(self.settings)._finish_step(
                db, session=session, step_code='capture', passed=True, evidence_id=evidence.id
            )
            audit(
                db,
                action='CAPTURE_BAG_DOWNLOADED',
                user_id=user.id,
                session_id=capture.session_id,
                detail={'capture_id': capture.id, 'file_name': entry['name'], 'sha256': entry['sha256']},
            )
            db.commit()
        return path
