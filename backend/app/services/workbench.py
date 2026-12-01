"""Local desktop launch with a short-lived, single-use login handoff.

The browser only receives a launch ID. The random ticket travels over an
inherited pipe, never a URL, environment variable, command line or disk file.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import Settings
from ..errors import NotFoundError, ServiceUnavailableError, UnauthorizedError
from ..models import ExperimentSession, User, WorkbenchLaunch
from .calibration import CalibrationService, lock_session
from .calibration_dispatch import calibration_service
from .experiment import ExperimentService
from .common import audit


def now() -> datetime:
    return datetime.now(timezone.utc)


def aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def process_identity(pid: int | None) -> str | None:
    if not pid:
        return None
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return None if fields[0] == 'Z' else fields[19]
    except (OSError, IndexError):
        return None


def launch_state(launch: WorkbenchLaunch) -> dict:
    alive = launch.process_identity and process_identity(launch.process_id) == launch.process_identity
    if launch.error:
        status, message = 'FAILED', launch.error
    elif launch.consumed_at:
        status, message = ('CONNECTED', '工作台已打开，学生身份和当前实验已同步，请切换到桌面工作台继续。') if alive else ('CLOSED', '工作台已关闭，可以重新打开，无需再次输入密码。')
    elif now() >= aware(launch.expires_at):
        status, message = 'EXPIRED', '工作台未在时限内连接，请重新打开工作台。'
    elif launch.process_id and not alive:
        status, message = 'FAILED', '工作台启动失败，请检查教学电脑桌面和工作台安装后重试。'
    else:
        status, message = 'STARTING', '正在打开工作台并同步登录，请稍候…'
    return {'id': launch.id, 'session_id': launch.session_id, 'status': status, 'message': message, 'expires_at': launch.expires_at}


class WorkbenchService:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _check_desktop(self, experiment_code="EXP04") -> Path:
        if not self.settings.workbench_launch_enabled:
            raise ServiceUnavailableError('WORKBENCH_DISABLED', '该教学电脑尚未启用从平台打开工作台，请联系教师完成本机部署。')
        launcher = self.settings.fast_calib_workspace / 'scripts/start_teaching.sh' if experiment_code == 'EXP05' else self.settings.kalibr_workspace / 'scripts/start_kalibr_teaching_cpp.sh'
        if not launcher.is_file() or not os.environ.get('DISPLAY'):
            raise ServiceUnavailableError('WORKBENCH_UNAVAILABLE', '教学电脑的图形桌面或标定工作台未就绪，请联系教师检查。')
        return launcher

    def _spawn(self, launch: WorkbenchLaunch, ticket: str, launcher: Path) -> tuple[int, str]:
        log_root = self.settings.data_root / 'calibration/workbench'
        log_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(log_root / f'{launch.id}.log', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        desktop_keys = {'PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'LANGUAGE',
            'DISPLAY', 'XAUTHORITY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS',
            'ROS_DOMAIN_ID', 'ROS_LOCALHOST_ONLY', 'RMW_IMPLEMENTATION',
            'FASTDDS_DEFAULT_PROFILES_FILE', 'FASTRTPS_DEFAULT_PROFILES_FILE', 'CYCLONEDDS_URI'}
        # The desktop does not need backend database credentials or signing keys.
        desktop_env = {key: value for key, value in os.environ.items() if key in desktop_keys or key.startswith('LC_')}
        with os.fdopen(descriptor, 'wb') as log:
            process = subprocess.Popen(['/bin/bash', str(launcher), '--teaching', '--platform-handoff-stdin'],
                stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True, close_fds=True, env=desktop_env)
        try:
            assert process.stdin is not None
            process.stdin.write(json.dumps({'api_url': self.settings.workbench_api_url,
                                           'ticket': ticket, 'session_id': launch.session_id}).encode())
            process.stdin.close()
            identity = process_identity(process.pid)
            if not identity:
                process.wait(timeout=1)
                raise OSError('Workbench process exited before receiving login')
            # Popen retains/reaps the detached child through its internal active list.
            return process.pid, identity
        except Exception:
            process.terminate()
            process.wait(timeout=5)
            raise

    def launch(self, db: Session, session_id: int, user: User) -> dict:
        session = ExperimentService.get(db, session_id, user)
        calibration_service(self.settings, session.experiment_code)
        launcher = self._check_desktop() if session.experiment_code == 'EXP04' else self._check_desktop(session.experiment_code)
        lock_session(db, session.id)
        previous = db.scalar(select(WorkbenchLaunch).where(
            WorkbenchLaunch.user_id == user.id, WorkbenchLaunch.session_id == session.id
        ).order_by(WorkbenchLaunch.created_at.desc()).limit(1))
        if previous:
            state = launch_state(previous)
            if state['status'] in {'STARTING', 'CONNECTED'}:
                db.commit()
                return state
        ticket = secrets.token_urlsafe(32)
        launch = WorkbenchLaunch(id=uuid.uuid4().hex, user_id=user.id, session_id=session.id,
            ticket_sha256=hashlib.sha256(ticket.encode()).hexdigest(), expires_at=now() + timedelta(seconds=60))
        db.add(launch)
        audit(db, action='WORKBENCH_LAUNCH_REQUESTED', user_id=user.id, session_id=session.id, detail={'launch_id': launch.id})
        # Release the transaction before the GUI exchanges its ticket.
        db.commit()
        try:
            pid, identity = self._spawn(launch, ticket, launcher)
            launch.process_id, launch.process_identity = pid, identity
            db.commit()
        except (OSError, subprocess.SubprocessError):
            launch.error = '工作台启动失败，请检查教学电脑桌面和工作台安装后重试。'
            db.commit()
        db.refresh(launch)
        return launch_state(launch)

    def status(self, db: Session, session_id: int, launch_id: str, user: User) -> dict:
        calibration_service(self.settings, ExperimentService.get(db, session_id, user).experiment_code).session(db, session_id, user)
        launch = db.get(WorkbenchLaunch, launch_id)
        if launch is None or launch.user_id != user.id or launch.session_id != session_id:
            raise NotFoundError('工作台启动记录不存在')
        return launch_state(launch)

    def exchange(self, db: Session, ticket: str) -> tuple[User, int]:
        digest = hashlib.sha256(ticket.encode()).hexdigest()
        launch = db.scalar(select(WorkbenchLaunch).where(WorkbenchLaunch.ticket_sha256 == digest))
        if launch is None:
            raise UnauthorizedError('工作台登录已失效，请从平台重新打开。')
        user, session = db.get(User, launch.user_id), db.get(ExperimentSession, launch.session_id)
        if not user or not user.enabled or user.must_change_password or user.role != 'student' or not user.student or not session or session.experiment_code not in {'EXP04', 'EXP05'} or session.student_id != user.student.id:
            raise UnauthorizedError('学生身份或实验不可用，请返回平台。')
        consumed = db.execute(update(WorkbenchLaunch).where(
            WorkbenchLaunch.id == launch.id, WorkbenchLaunch.consumed_at.is_(None),
            WorkbenchLaunch.error.is_(None), WorkbenchLaunch.expires_at > now()
        ).values(consumed_at=now()).execution_options(synchronize_session=False))
        if consumed.rowcount != 1:
            db.rollback()
            raise UnauthorizedError('工作台登录已失效，请从平台重新打开。')
        audit(db, action='WORKBENCH_LOGIN', user_id=user.id, session_id=session.id, detail={'launch_id': launch.id})
        db.commit()
        return user, session.id
