# EXP04 implementation contract

Web and Qt share one teaching workspace and one edit lease. Backend owns datasets, jobs, solver and verification. Ordinary desktop mode remains independent. All calibration URLs below are prefixed `/api/v1/sessions/{session_id}/calibration`. JWT Authorization is required; mutations require the owning student and an editable EXP04 session. Never send filesystem paths or ROS topic strings as student requests.

## HTTP

- Existing `POST /api/v1/auth/login`, `POST /api/v1/experiments/EXP04/sessions {}`, session, answers, score-preview, submit and report endpoints remain available.
- `GET /calibration` returns `{session_id, course, configuration, datasets, jobs, selection, latest_result, score, acceptance, workspace}`. `course` has no answer keys. `selection` is `{dataset_id, frame_ids, revision}` or null. `latest_result` is the successful result of the newest CALIBRATE job for the current revision, or null; a newer failed or pending run never falls back to an older success. `acceptance` is `{completed, passed, reasons}`.
- `POST /configuration {model, board:{tagCols,tagRows,tagSize,tagSpacing}}` validates against frozen course; returns configuration with `valid` and `evidence_id`.
- `POST /datasets {name, files:[{name,size_bytes}]}` creates upload; returns Dataset. Names must be flat basenames of metadata.yaml/.db3/.mcap files.
- `PUT /datasets/{dataset_id}/files/{file_index}` streams raw bytes, returns `{uploaded:true}`. No multipart/archive required.
- `POST /datasets/{dataset_id}/commit {}` validates upload, enumerates image streams; returns Dataset (`status=IMPORTED`).
- `POST /datasets/{dataset_id}/inspect {stream_id}` starts INSPECT; returns Job.
- `GET /datasets/{dataset_id}/frames` returns `{frames:[Frame], summary:{...}}` after inspection.
- `GET /datasets/{dataset_id}/frames/{frame_id}/image` returns full-resolution PNG of original decoded frame. Preview overlays are client-side only.
- `POST /selection {dataset_id, frame_ids:[integer]}` saves valid training frame IDs, increments revision, invalidates old runs; returns Selection.
- `POST /runs {dataset_id}` runs CALIBRATE on current configuration/selection; returns Job.
- `POST /captures {camera_id,duration_sec}` starts single-camera CAPTURE job; returns Job. `POST /jobs/{job_id}/stop {}` gracefully finishes CAPTURE. `POST /jobs/{job_id}/cancel {}` cancels any active job.
- `GET /jobs/{job_id}` returns Job. `GET /jobs/{job_id}/preview` returns freshest JPEG while capturing.
- `GET /jobs/{job_id}/artifacts/{artifact_id}` returns allowlisted immutable output bytes (e.g. camchain/report_data/solver_report/validation).
- `POST /retry {}` creates/continues a new EXP04 session linked to this submitted session; returns existing SessionOut.
- `POST /workbench {}` opens the configured Qt workbench on the deployment computer, binding the current user and this exact session. Returns `{id,session_id,status,message,expires_at}` with STARTING/CONNECTED/FAILED/EXPIRED/CLOSED. No ticket or access token is returned to the browser. Requires the owning student and explicit local desktop deployment configuration; submitted sessions open read-only.
- `GET /workbench/{launch_id}` returns that student's launch status. Repeated opening reuses a live launch for this user/session.
- Outside this prefix, `POST /api/v1/auth/workbench/exchange {ticket}` consumes a 60-second single-use ticket and returns the normal TokenResponse plus `session_id`. Tickets are SHA256-hashed in `workbench_launches`, atomically consumed, and delivered only over the launched process's stdin. Qt fetches that session directly; it does not create/resume another experiment or ask for a second password.

Dataset: `{id,session_id,name,source,status,error,streams:[{id,name,msg_type,count}],summary,created_at}`.
Frame: `{id,timestamp_ns,sha256,width,height,detected,corner_count,blur,screen_zone,distance,tilts:[str],split:train|validation|excluded,reason}`. IDs are stable source-order integer indices, including failed detections. Frame images addressed by ID.
Job: `{id,session_id,dataset_id,kind,status,revision,stage,error,created_at,started_at,completed_at,result}`. kind INSPECT/CAPTURE/CALIBRATE; status QUEUED/RUNNING/SUCCEEDED/FAILED/CANCELLED/TIMED_OUT/INTERRUPTED. `result` is sanitized and contains no server paths; CALIBRATE result includes `{metrics,parameters,artifacts:[{id,name}],file_hashes}`; metrics includes training_rms,validation_rms,validation_p95,training_count,validation_count,validation_total,validation_success_ratio,zones,distances,tilts,integrity_valid.
Score uses existing `{total,max_score,items:[{id,name,score,max_score,reason,evidence_ids}]}`. Existing answer format `{answers:[{question_id,answer_text}]}` stores option ID.

## Worker boundary

The application service owns DB/API, scoring, submission and frozen course configuration. `backend/app/calibration_worker.py` owns durable job execution; `backend/app/calibration_runtime.py` owns ROS and numerical processing in an isolated system Python process. Qt and Web use the same authorized API.

ORM in `app.models`:
- CalibrationDataset: id(str UUID), session_id(int), name, source(upload/capture), status, storage_path(str internal), manifest_json(dict with files/name,size_bytes,sha256), inspection_json(dict), error(optional), created_at.
- CalibrationJob: id(str UUID), session_id(int), dataset_id(str nullable), kind,status,revision(int), payload_json(dict), result_json(dict), error(optional), stage(str), cancel_requested(bool), stop_requested(bool), created_at,started_at,completed_at,heartbeat_at.

Worker claims one QUEUED job at a time, under single-worker process lock; startup marks previous RUNNING jobs INTERRUPTED. Work occurs in data_root/calibration/jobs/{job_id}; payload contains frozen `course`, `dataset_path`, `stream` (metadata-derived), `configuration`, `frame_ids`, `inspection_path` as relevant. CAPTURE payload contains allowlisted `topic`, `msg_type`, duration_sec and server allocated dataset_path.

Worker invokes ROS/Kalibr Python subprocess using fixed launch script (source /opt/ros/humble/setup.bash and configured workspace/install/setup.bash), input JSON request file, output JSON result file. It updates heartbeat/stage and polls cancel/stop flags; never executes arbitrary student commands. On success invokes `CalibrationService(settings).complete_job(db, job, result)` (root implements) to produce Evidence and steps; on failure sets terminal status/error and dataset error. Runtime can be run `python -m app.calibration_runtime --request PATH --result PATH` or by absolute script path with backend on PYTHONPATH. Runtime outputs:
- INSPECT: `{frames:[Frame with internal image_path],summary:{width,height,train_count,validation_count,...},bag_path,inspection_path,file_hashes}`. bag_path is normalized single-image SQLite3 source; inspection_path JSON. Files immutable after completion. Images lossless PNG, lazy streaming/bounded memory. `file_hashes` absolute internal paths=>SHA256.
- CALIBRATE: `{metrics,parameters,artifacts:{camchain:path,report_data:path,solver_report:path,validation:path,...},file_hashes}`. Includes raw authoritative per-frame validation JSON artifact. No UI-reported metrics used.
- CAPTURE: `{bag_path,streams,frame_count,duration_sec,file_hashes}`; complete_job sets dataset IMPORTED; inspection is separate.

Settings root adds `kalibr_workspace:Path`, `calibration_python:str` (system python), `calibration_job_timeout_sec:int` default 1800. Course freezes camera mappings; no full-vehicle dependency. Runtime must not import app dependencies when executed by system ROS Python.

## Course defaults

steps configure/data/select/validate/submit. model pinhole-radtan. board 7x7/0.08m/0.3. resolution [1920,1080]. min_train 30, max_train 80, full_count 40, min_validation 10, validation_fraction .2, min_validation_success .9, min_zones 6, pass_score 80, max_capture_sec 180. Training RMS excellent .8/pass1.5; validation RMS excellent1/pass2; validation P95 excellent2/pass4. Weights config(model4,board6), samples(count10,zones12,distances4,tilts4), solve(artifacts5,rms15), validation(rms20,p9510), questions10. Passing tier earns .8 fraction. Quiz answers stay server-side; score freezes upon submission. Completed-but-poor-quality validation may submit; missing/invalid evidence may not.

There are five required choice questions and one optional analysis text field. Analysis is preserved for teacher feedback and never keyword-graded. Running jobs expose available `frame_count`, `elapsed_sec` and `processed` progress inside sanitized `result`.


## Dual-entry workspace (migration 0006)

`CalibrationWorkspace` has session_id (one row per session), dataset_id, step, frame_ids, version,
editor_kind, editor_token_hash and editor_expires_at. Existing sessions initialize from their current
selection evidence; no historical grades change. Rule version and material revision remain separate
from the optimistic workspace version.

- `GET /workspace` returns `{version,dataset_id,step,frame_ids,needs_sync,editor_kind,editor_expires_at}`.
- `POST /editor {kind:"web"|"qt"}` acquires the single 60-second lease and adds `editor_token` once.
  An active holder causes `409 EDITOR_BUSY`; only the owning student may acquire.
- `PUT /editor` renews every 20 seconds; `DELETE /editor` releases. Both require `X-Calibration-Editor`.
- Every material/configuration/job/draft/answers/submit mutation requires both `X-Calibration-Editor`
  and `X-Calibration-Version`. Successful mutations return the next version in the identically named
  response header. Expired token/old version returns `409 EDITOR_EXPIRED`/`WORKSPACE_CHANGED`;
  no token returns `EDITOR_REQUIRED` with a client-upgrade message. Reads remain authorized and read-only.
- `PUT /workspace {dataset_id,step,frame_ids}` accepts 0–80 unique valid training frames.
  It saves a draft without changing formal evidence. Same-content duplicates and validation frames
  are rejected. Starting a solve requires formal `/selection` (30–80) followed by `/runs`.
  Submission verifies draft equals formal selection, then normal material/solver hashes.
- Streaming uploads commit an initial version reservation, release the SQLite write lock while
  receiving bytes, and recheck lease/version/ownership/submitted status before publishing the file.
  If upload fails or is interrupted, reload workspace version before retrying; completed files remain
  immutable. Expired owners cannot finish an upload after handoff.
- `GET /datasets/{did}/frames/{fid}/details`: authorized corner coordinates, dimensions, frame ID and
  coverage/blur metadata. `GET .../thumbnail`: authenticated hash-keyed JPEG cache, up to 240×135;
  original PNG remains the solver evidence.
- `GET /cameras`: frozen-course camera statuses UNKNOWN/ONLINE/STALE/INVALID with reasons and original
  width/height. `GET /cameras/{camera_id}/preview`: JPEG only if fresh and correctly sized. Preview
  subscription and files are independent of the calibration job queue and EXP01's six cameras.
- `GET /jobs/{job_id}/plots`: hash-checked training/validation per-frame RMS and scatter data. Training
  pose timestamps map uniquely to original selected frame IDs; ambiguous mapping fails explicitly.
- `GET /capabilities`: local desktop availability. `/workbench` rejects non-loopback callers or
  non-loopback forwarded client addresses. Proxy must overwrite forwarded headers and backend stays
  bound to loopback. LAN pages use relative `/api/v1` URLs.

Web: `/experiments/exp04/sessions/:sessionId`. Teacher read-only workspace:
`/teacher/sessions/:sessionId/calibration`. Closing a browser/Qt never cancels a queued/running job;
normal close saves and releases best-effort, abnormal exit releases by lease expiry. Clients with
unsynced local drafts retain them on conflicts until explicit reload. Submitted records stay immutable.
