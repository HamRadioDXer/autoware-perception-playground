from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path

import httpx
import yaml
from sqlalchemy import func, select

from app.config import Settings
from app.main import create_app
from app.models import Evidence, Report, Submission


ROOT = Path(__file__).resolve().parents[2]


def _load(relative: str) -> dict:
    with (ROOT / relative).open(encoding="utf-8") as stream:
        value = yaml.safe_load(stream)
    assert isinstance(value, dict)
    return value


def _write_sensor_snapshot(
    path: Path,
    *,
    offline: set[str] | None = None,
    hz_overrides: dict[str, float] | None = None,
    max_offset_ms: float = 3.0,
) -> None:
    offline = offline or set()
    hz_overrides = hz_overrides or {}
    vehicle = _load("configs/vehicle.yaml")
    topics = _load("configs/topics.yaml")["sensors"]
    stamp = time.time_ns()
    sensors = []
    offsets: dict[str, float] = {}
    for index, definition in enumerate(vehicle["sensors"]):
        sensor_id = definition["id"]
        online = sensor_id not in offline
        default_hz = max(float(topics[sensor_id].get("min_hz", 1.0)) * 1.2, 1.0)
        hz = hz_overrides.get(sensor_id, default_hz)
        sensors.append(
            {
                "sensor_id": sensor_id,
                "source_kind": "ros2_topic",
                "topic": topics[sensor_id]["topic"],
                "sensor_type": definition["type"],
                "required": definition["required"],
                "online": online,
                "quality": "PASS" if online else "FAIL",
                "hz": hz if online else 0.0,
                "message_count": 100 if online else 0,
                "last_timestamp_ns": stamp - index * 100_000,
                "detail": "acceptance fixture: real-agent contract",
            }
        )
        if definition["type"] != "can":
            offsets[sensor_id] = max_offset_ms if index == 0 else 0.0
    payload = {
        "schema": 1,
        "acquisition_mode": "ros2_topics",
        "generated_at": stamp,
        "sensors": sensors,
        "time_sync": {"offsets_ms": offsets, "max_offset_ms": max_offset_ms},
        "network": [dict(interface=x['interface'],source_kind='ros2_topic',topic=x['diagnostic_topic'],diagnostic_name=x['diagnostic_name'],age_ms=0,expected=x.get('expected_ip'),required=True,**{'pass':True},detail='fixture') for x in _load('configs/topics.yaml')['network_checks'] if x.get('interface')],
        "serial": [dict(device=x['device'],source_kind='ros2_topic',topic=x['diagnostic_topic'],diagnostic_name=x['diagnostic_name'],age_ms=0,expected=x['probe_mode'],required=True,**{'pass':True},detail='fixture') for x in _load('configs/topics.yaml')['serial_checks']],
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload), encoding="utf-8")
    temporary.replace(path)


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _login(client: httpx.AsyncClient, username: str, password: str) -> str:
    response = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _manager_result(request: dict, output: Path, *, readable: bool = True) -> dict:
    duration = float(request["duration_sec"])
    rows={source['topic']:{'messages':int(duration*source['minimum_hz'])+10,
        'sample_valid':readable,'msg_type':source['msg_type']} for source in request['sources']}
    validation={'readable':readable,'duration_sec':duration,'topics':rows}
    (output/'metadata.yaml').write_text('acceptance fixture')
    (output/'camera_frame_statistics.json').write_text('{}')
    (output/'capture_manifest.json').write_text(json.dumps({'request':request,'validation':validation,
        'recording_window':{'start_monotonic_ns':1,'end_monotonic_ns':int(duration*1e9)+1}}))
    return {'schema_version':2,'job_id':request['job_id'],'status':'COMPLETED','output_path':str(output),
        'validation':validation}



async def _exercise_workflow(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    snapshot_path = tmp_path / "agent" / "status.json"
    job_root = tmp_path / "jobs"
    preview_root = tmp_path / "previews"
    settings = Settings(
        environment="test",
        database_url=f"sqlite:///{tmp_path / 'platform.db'}",
        jwt_secret="acceptance-test-secret-that-is-longer-than-thirty-two-characters",
        data_root=data_root,
        config_root=ROOT / "configs",
        agent_snapshot_path=snapshot_path,
        agent_stale_after_sec=5,
        preview_root=preview_root,
        bag_job_root=job_root,
        report_pdf_enabled=True,
        demo_bootstrap=True,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=True)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["sensor_agent"] == "unknown"

            student_token = await _login(client, "student01", "Student01!")
            teacher_token = await _login(client, "teacher01", "Teacher01!")
            student_headers = _headers(student_token)
            teacher_headers = _headers(teacher_token)

            created = await client.post(
                "/api/v1/experiments/EXP01/sessions", headers=student_headers
            )
            assert created.status_code == 200, created.text
            session_id = created.json()["id"]

            unknown = await client.get(
                f"/api/v1/sessions/{session_id}/devices", headers=student_headers
            )
            assert unknown.status_code == 200
            assert unknown.json()["stale"] is True
            assert all(item["quality"] == "UNKNOWN" for item in unknown.json()["sensors"])

            forbidden = await client.get("/api/v1/teacher/overview", headers=student_headers)
            assert forbidden.status_code == 403

            _write_sensor_snapshot(snapshot_path)
            observations = [
                {"key": key, "label": key, "confirmed": True}
                for key in _load("configs/exp01.yaml")["manual_installation_items"]
            ]
            installation = await client.post(
                f"/api/v1/sessions/{session_id}/checks/installation",
                headers=student_headers,
                json={"observations": observations},
            )
            assert installation.status_code == 200, installation.text
            assert installation.json()["quality"] == "PASS"

            connectivity = await client.post(
                f"/api/v1/sessions/{session_id}/checks/connectivity",
                headers=student_headers,
            )
            assert connectivity.status_code == 200, connectivity.text
            assert connectivity.json()["quality"] == "PASS"

            options=(await client.get(f'/api/v1/sessions/{session_id}/capture-options',headers=student_headers)).json()
            selected=[source['id'] for source in options['sources'] if source['group']=='sensor']
            capture_response = await client.post(
                f"/api/v1/sessions/{session_id}/captures",
                headers=student_headers,
                json={"duration_sec": 10, "dataset_name": "exp01_acceptance", "selected_topic_ids":selected,"options_version":options["version"]},
            )
            assert capture_response.status_code == 200, capture_response.text
            capture = capture_response.json()
            request_path = job_root / "requests-v2" / f"{capture['job_id']}.request.json"
            request = json.loads(request_path.read_text(encoding="utf-8"))
            assert "topics" in request and "/from_can_bus" in request["topics"]
            output = Path(request["output_path"])
            assert not output.exists(), "Bag Manager, not the Web API, must create the bag URI"
            output.mkdir(parents=True)
            bag_bytes = b"MCAP-acceptance-evidence" * 100
            bag_file = output / "rosbag2_0.mcap"
            bag_file.write_bytes(bag_bytes)
            result_dir = job_root / "results-v2"
            result_dir.mkdir(parents=True, exist_ok=True)
            (result_dir / f"{capture['job_id']}.result.json").write_text(
                json.dumps(_manager_result(request, output)), encoding="utf-8"
            )

            refreshed = await client.get(
                f"/api/v1/captures/{capture['id']}", headers=student_headers
            )
            assert refreshed.status_code == 200, refreshed.text
            assert refreshed.json()["validation_status"] == "PASS"
            file_hashes = refreshed.json()["validation_json"]["file_hashes"]
            assert file_hashes["rosbag2_0.mcap"] == hashlib.sha256(bag_bytes).hexdigest()

            answers = [
                {"question_id": item["id"], "answer_text": f"验收答案：{item['id']}"}
                for item in _load("configs/exp01.yaml")["answers"]
            ]
            saved = await client.put(
                f"/api/v1/sessions/{session_id}/answers",
                headers=student_headers,
                json={"answers": answers},
            )
            assert saved.status_code == 200, saved.text

            score = await client.get(
                f"/api/v1/sessions/{session_id}/score-preview", headers=student_headers
            )
            assert score.status_code == 200, score.text
            assert score.json()["can_submit"] is True
            assert len(score.json()["items"]) == 4

            _write_sensor_snapshot(snapshot_path)
            first_submit = await client.post(
                f"/api/v1/sessions/{session_id}/submit", headers=student_headers
            )
            assert first_submit.status_code == 200, first_submit.text
            second_submit = await client.post(
                f"/api/v1/sessions/{session_id}/submit", headers=student_headers
            )
            assert second_submit.status_code == 200, second_submit.text
            assert first_submit.json()["id"] == second_submit.json()["id"]
            submission_id = first_submit.json()["id"]

            immutable_answer = await client.put(
                f"/api/v1/sessions/{session_id}/answers",
                headers=student_headers,
                json={"answers": answers[:1]},
            )
            assert immutable_answer.status_code == 409

            report_response = await client.get(
                f"/api/v1/submissions/{submission_id}/report", headers=student_headers
            )
            assert report_response.status_code == 200, report_response.text
            report = report_response.json()
            assert report["status"] == "READY"
            assert report["pdf_url"]
            html = await client.get(report["html_url"], headers=student_headers)
            assert html.status_code == 200
            assert "实验一｜传感器安装启动试验报告" in html.text
            assert html.text.count('data-sensor-id=') == 20  # 10 checked + 10 pre-submit
            assert "提交前复检结果" in html.text
            assert "时间同步结果" not in html.text and "实录 / 最低" in html.text
            assert "采集材料校验" in html.text
            for sensor in _load("configs/vehicle.yaml")["sensors"]:
                assert sensor["name"] in html.text
                assert _load("configs/topics.yaml")["sensors"][sensor["id"]]["topic"] in html.text
            pdf = await client.get(report["pdf_url"], headers=student_headers)
            assert pdf.status_code == 200
            assert pdf.content.startswith(b"%PDF")

            detail = await client.get(
                f"/api/v1/teacher/sessions/{session_id}", headers=teacher_headers
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["score"] is not None
            assert detail.json()["submitted_sensor_snapshot"]["source"] == "frozen_submission_snapshot"

            listing = await client.get(
                "/api/v1/teacher/sessions", headers=teacher_headers
            )
            assert listing.status_code == 200, listing.text
            listed = next(
                item for item in listing.json()["items"] if item["session_id"] == session_id
            )
            assert listed["student_id"] == created.json()["student_id"]
            assert listed["progress_percent"] == 100
            assert listed["auto_score"] == first_submit.json()["auto_score"]
            assert listed["final_score"] == first_submit.json()["final_score"]
            assert listed["report_status"] == "READY"

            # Re-review must not rewrite this submission with today's offline devices.
            _write_sensor_snapshot(snapshot_path, offline={"cam_front"})
            reviewed = await client.post(
                f"/api/v1/teacher/submissions/{submission_id}/review",
                headers=teacher_headers,
                json={
                    "final_score": 88,
                    "adjustment_reason": "依据现场操作规范复核",
                    "teacher_comment": "证据链完整",
                },
            )
            assert reviewed.status_code == 200, reviewed.text
            assert reviewed.json()["submission"]["final_score"] == 88
            assert reviewed.json()["report"]["version"] == 2
            revised_html = await client.get(reviewed.json()["report"]["html_url"], headers=teacher_headers)
            assert revised_html.status_code == 200
            assert revised_html.text.count('data-sensor-id=') == 20
            assert '<span class="badge fail">未连通</span>' not in revised_html.text
            assert "原始自动分" in revised_html.text and "依据现场操作规范复核" in revised_html.text
            assert any(
                item["action"] == "TEACHER_SCORE_CHANGED" for item in reviewed.json()["logs"]
            )

        with app.state.session_factory() as db:
            frozen = db.scalar(select(Submission)).snapshot_json
            assert len(frozen["exp01_definition"]["sensors"]) == 10
            assert frozen["exp01_definition"]["questions"]
            assert db.scalar(select(func.count(Submission.id))) == 1
            assert db.scalar(select(func.count(Report.id))) == 2
            assert all(
                item.immutable
                for item in db.scalars(
                    select(Evidence).where(Evidence.session_id == session_id)
                )
            )


def test_evidence_backed_student_to_teacher_workflow(tmp_path: Path) -> None:
    asyncio.run(_exercise_workflow(tmp_path))
