#!/usr/bin/env python3
"""Load an actual completed API/worker fixture in the native Qt teaching window."""
import os
import sys
import json
import subprocess
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FAST=Path(os.environ.get('APP_FAST_CALIB_WORKSPACE', '/home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main'))
if sys.argv[1]=='--client':
    import tempfile
    sys.path.insert(0,str(FAST/'scripts'))
    from PyQt5.QtCore import QTimer,QSettings
    from PyQt5.QtWidgets import QApplication
    import fast_calib_gui as gui
    from teaching_mode import Api,TeachingWindow
    folder=Path(sys.argv[2]);app=QApplication([]);gui.apply_app_theme(app,'light')
    cache=tempfile.TemporaryDirectory()
    gui.QSettings=lambda *a:QSettings(str(Path(cache.name)/'ui.ini'),QSettings.IniFormat)
    api=Api('http://127.0.0.1:18885');api.token=api.request('/auth/login','POST',{'username':'student01','password':'Student01!'})['access_token']
    window=TeachingWindow(api,1);window.show();deadline=time.monotonic()+30;state={'ok':False}
    def check():
        if window.shown_job:
            assert window.readonly and not window.submit_btn.isEnabled()
            assert window._last_parsed_result is not None
            assert window._results._metric_labels['rmse'].text()!='—'
            window.setWindowTitle('EXP05 · 合成数据验收示例 · 提交后只读')
            window.tabs.setCurrentIndex(1)
            window.grab().save(str(folder/'native-result.png'))
            state.update(ok=True,job_id=window.shown_job,training_rms_label=window._results._metric_labels['rmse'].text(),status=window.score_label.text())
            timer.stop();window.close();QTimer.singleShot(500,app.quit)
        elif time.monotonic()>deadline:
            state['error']=window.network_status.text();timer.stop();window.close();QTimer.singleShot(500,app.quit)
    timer=QTimer();timer.timeout.connect(check);timer.start(200);app.exec_()
    (folder/'native-acceptance.json').write_text(json.dumps(state,ensure_ascii=False,indent=2));print(state)
    raise SystemExit(0 if state['ok'] else 1)

import httpx
folder=Path(sys.argv[1]).resolve()
assert (folder/'acceptance.json').is_file(), 'Requires a completed isolated verification fixture'
env={**os.environ,'APP_ENVIRONMENT':'test','APP_DATABASE_URL':f'sqlite:///{folder}/platform.db','APP_DATA_ROOT':str(folder/'data'),'APP_CONFIG_ROOT':str(ROOT/'configs'),'APP_BAG_JOB_ROOT':str(folder/'bag-jobs'),'APP_DEMO_BOOTSTRAP':'false','APP_WORKBENCH_LAUNCH_ENABLED':'false','PYTHONPATH':str(ROOT/'backend')}
with (folder/'native-api.log').open('wb') as log:
    server=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','18885'],env=env,stdout=log,stderr=log,start_new_session=True)
    try:
        for _ in range(60):
            if server.poll() is not None:raise RuntimeError('Isolated API failed to start')
            try:
                if httpx.get('http://127.0.0.1:18885/health').status_code==200:break
            except httpx.HTTPError:pass
            time.sleep(.1)
        else:raise RuntimeError('Isolated API unavailable')
        result=subprocess.run(['/usr/bin/python3',str(Path(__file__).resolve()),'--client',str(folder)],env={**os.environ,'QT_QPA_PLATFORM':'offscreen'},timeout=40)
        assert result.returncode==0
    finally:
        server.terminate()
        try:server.wait(timeout=5)
        except subprocess.TimeoutExpired:server.kill();server.wait()
