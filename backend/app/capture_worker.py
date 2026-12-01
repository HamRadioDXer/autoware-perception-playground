"""Reconcile local ROS capture results even when no browser is connected."""
import logging
import signal
import time
from datetime import datetime,timezone
from sqlalchemy import select
from .config import get_settings
from .db import build_engine,build_session_factory
from .models import Capture
from .services.capture import CaptureService
from .services.selected_capture import ACTIVE,atomic

def main():
    settings=get_settings();engine=build_engine(settings);factory=build_session_factory(engine)
    service=CaptureService(settings);stop=False
    def halt(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,halt);signal.signal(signal.SIGINT,halt)
    while not stop:
        with factory() as db:
            ids=list(db.scalars(select(Capture.id).where(Capture.status.in_(ACTIVE),Capture.request_snapshot_json.is_not(None))))
        for ident in ids:
            try:
                with factory() as db:
                    row=db.get(Capture,ident)
                    if not row or row.status not in ACTIVE or not row.request_snapshot_json:continue
                    result=settings.bag_job_root/'results-v2'/f'{row.job_id}.result.json'
                    # A missing service or dead recorder must have a terminal state.
                    updated=result.stat().st_mtime if result.exists() else row.created_at.replace(tzinfo=timezone.utc).timestamp()
                    if time.time()-updated>45:
                        atomic(result,{'job_id':row.job_id,'status':'INTERRUPTED','error':'本机录包服务无响应，任务已中断，请重新采集'})
                    service.refresh(db,row)
            except Exception:
                logging.exception('Capture reconciliation failed for capture %s',ident)
        time.sleep(1)
    engine.dispose()

if __name__=='__main__':main()
