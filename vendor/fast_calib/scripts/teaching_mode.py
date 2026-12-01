"""Platform-bound EXP05 mode for the existing FAST-Calib2 native workbench.

Tokens live only in Api.token. Network and file streaming never run on Qt's UI thread.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request
import urllib.error
import numpy as np
from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QApplication,QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QPushButton,QComboBox,QFileDialog,QSpinBox,QDoubleSpinBox,QCheckBox,QGroupBox,QTabWidget,QScrollArea,QRadioButton,QButtonGroup,QTextEdit,QLineEdit,QDialog,QDialogButtonBox)
import fast_calib_gui as gui


class Api:
    def __init__(self,base):
        self.base=base.rstrip('/')
        if not self.base.endswith('/api/v1'):self.base+='/api/v1'
        if not self.base.startswith(('http://','https://')):raise ValueError('平台地址需要 http 或 https')
        self.token=''
        self.cancelled=False

    def request(self,path,method='GET',body=None,*,file=None,output=None):
        if self.cancelled:raise RuntimeError('操作已取消')
        headers={'Accept':'application/json'}
        if self.token:headers['Authorization']='Bearer '+self.token
        data=None
        if body is not None:data=json.dumps(body).encode();headers['Content-Type']='application/json'
        if file is not None:data=open(file,'rb');headers['Content-Length']=str(Path(file).stat().st_size);headers['Content-Type']='application/octet-stream'
        try:
            req=urllib.request.Request(self.base+path,data=data,headers=headers,method=method)
            with urllib.request.urlopen(req,timeout=15) as response:
                if output:
                    path=Path(output);path.parent.mkdir(parents=True,exist_ok=True)
                    temporary=path.with_suffix(path.suffix+'.partial')
                    try:
                        with temporary.open('wb') as dest:
                            while True:
                                if self.cancelled:raise RuntimeError('操作已取消')
                                chunk=response.read(1024*1024)
                                if not chunk:break
                                dest.write(chunk)
                        temporary.replace(path)
                    finally:temporary.unlink(missing_ok=True)
                    return path
                return json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                error=json.load(exc);message=error.get('message') or error.get('detail') or str(exc.code)
            except Exception:message='平台请求失败（'+str(exc.code)+'）'
            if exc.code==401:message='登录已过期，请从 Web 重新打开工作台。'
            raise RuntimeError(str(message)) from None
        finally:
            if file is not None:data.close()


class Task(QThread):
    done=pyqtSignal(object)
    failed=pyqtSignal(str)
    def __init__(self,fn,parent):super().__init__(parent);self.fn=fn
    def run(self):
        try:self.done.emit(self.fn())
        except Exception as exc:self.failed.emit(str(exc))


class TeachingWindow(gui.MainWindow):
    def __init__(self,api,session_id):
        self.api=api;self.sid=session_id;self.overview=None;self.network=None
        self.cache_dir=tempfile.TemporaryDirectory(prefix='exp05-workbench-');self.cache=Path(self.cache_dir.name)
        self.shown_job=None;self.shown_scene=None;self.question_signature=None;self.answer_dirty=False;self.practice_windows=[]
        super().__init__()
        # Teaching has a different inspector; ordinary-mode splitter state must
        # not collapse it, and closing teaching must not alter ordinary layouts.
        self._settings=gui.QSettings('FAST-Calib2','teaching_workbench')
        self.setWindowTitle(f'FAST-Calib2 · EXP05 #{self.sid} · 正在同步')
        self._image_timer.stop();self._save_timer.stop()
        self._act_single.setText('标定与独立验收');self._act_multi.setText('选做：多场景');self._act_preflight.setText('刷新实验')
        self._act_single.setEnabled(False)
        self._act_stop.setText('取消任务')
        self.menuBar().actions()[0].setVisible(False)
        self._viz._undistort_cb.hide();self._viz._rerender_btn.hide()
        self._results.load_requested.disconnect();self._results.load_requested.connect(self.refresh)
        self._results.report_requested.disconnect();self._results.report_requested.connect(self.download_report)
        self._report_waiting_overlay=False
        panel=QWidget();layout=QVBoxLayout(panel);layout.setContentsMargins(4,4,8,4)
        self.identity=QLabel('同步学生与实验…');self.identity.setWordWrap(True);self.identity.setObjectName('sectionTitle');layout.addWidget(self.identity)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        operation=QWidget();ops=QVBoxLayout(operation);ops.setContentsMargins(7,7,7,7)
        self.setup_group=QGroupBox('① 参数确认');form=QFormLayout(self.setup_group)
        self.rig=QComboBox();form.addRow('设备组合',self.rig)
        self.course_label=QLabel();self.course_label.setWordWrap(True);form.addRow(self.course_label)
        self.confirm=QPushButton('确认课程配置');self.confirm.clicked.connect(self.configure);form.addRow(self.confirm);ops.addWidget(self.setup_group)
        self.data_group=QGroupBox('② 两组静止场景');form=QFormLayout(self.data_group)
        self.role=QComboBox();self.role.addItem('求解场景','train');self.role.addItem('独立验证场景','validation');self.role.currentIndexChanged.connect(self.show_selected_scene)
        form.addRow('当前准备',self.role)
        self.scene_status=QLabel('两组场景尚未准备');self.scene_status.setWordWrap(True);form.addRow(self.scene_status)
        self.mode_notice=QLabel();self.mode_notice.setWordWrap(True);self.mode_notice.setObjectName('modeNotice');form.addRow(self.mode_notice)
        row=QWidget();h=QHBoxLayout(row);h.setContentsMargins(0,0,0,0)
        for title,slot in [('导入 Bag 目录',self.import_directory),('选择文件',self.import_files)]:
            b=QPushButton(title);b.clicked.connect(slot);h.addWidget(b)
        form.addRow(row)
        self.dataset=QComboBox();self.dataset.currentIndexChanged.connect(self.dataset_changed);form.addRow('已有数据',self.dataset)
        self.lidar=QComboBox();self.image=QComboBox();form.addRow('雷达流',self.lidar);form.addRow('图像来源',self.image)
        self.start=QDoubleSpinBox();self.start.setRange(0,999999);self.start.setDecimals(2);self.start.setSuffix(' s')
        self.end=QDoubleSpinBox();self.end.setRange(0,999999);self.end.setDecimals(2);self.end.setSpecialValueText('自动（最长 30 s）');self.end.setSuffix(' s')
        form.addRow('起始时间',self.start);form.addRow('结束时间',self.end)
        self.auto_roi=QCheckBox('自动定位标定板 ROI');self.auto_roi.setChecked(True);form.addRow(self.auto_roi)
        self.roi_group=QWidget();roi_layout=QFormLayout(self.roi_group);roi_layout.setContentsMargins(0,0,0,0);self.roi={}
        for key,value in dict(x_min=-1.77,x_max=.03,y_min=2.89,y_max=3.89,z_min=.1,z_max=1.52).items():
            spin=QDoubleSpinBox();spin.setRange(-50,50);spin.setDecimals(3);spin.setValue(value);self.roi[key]=spin;roi_layout.addRow(key+' (m)',spin)
        self.roi_group.hide();self.auto_roi.toggled.connect(lambda checked:self.roi_group.setVisible(not checked));form.addRow(self.roi_group)
        b=QPushButton('检测并绑定当前场景');b.clicked.connect(self.assign_scene);form.addRow(b)
        self.seconds=QSpinBox();self.seconds.setRange(2,30);self.seconds.setValue(10);self.seconds.setSuffix(' s');form.addRow('实车采集时长',self.seconds)
        self.capture_duration_label=form.labelForField(self.seconds)
        self.capture_btn=QPushButton('采集当前板位');self.capture_btn.clicked.connect(self.capture);form.addRow(self.capture_btn)
        self.stop_capture_btn=QPushButton('停止录制并保存');self.stop_capture_btn.clicked.connect(lambda:self.control('stop'));form.addRow(self.stop_capture_btn)
        ops.addWidget(self.data_group)
        self.data_help=QLabel();self.data_help.setWordWrap(True);ops.addWidget(self.data_help);ops.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(operation);self.tabs.addTab(scroll,'数据准备')
        answer_widget=QWidget();answer_layout=QVBoxLayout(answer_widget);self.score_label=QLabel('③ 等待标定验收');self.score_label.setWordWrap(True);answer_layout.addWidget(self.score_label)
        self.score_text=QTextEdit();self.score_text.setReadOnly(True);self.score_text.setMaximumHeight(210);answer_layout.addWidget(self.score_text)
        self.questions=QWidget();self.question_layout=QVBoxLayout(self.questions);self.question_layout.setContentsMargins(0,0,0,0);answer_layout.addWidget(self.questions)
        self.save_answers_btn=QPushButton('保存答案并更新评分');self.save_answers_btn.clicked.connect(self.save_answers);answer_layout.addWidget(self.save_answers_btn)
        self.submit_btn=QPushButton('提交实验并生成报告');self.submit_btn.clicked.connect(self.submit);answer_layout.addWidget(self.submit_btn)
        b=QPushButton('下载实验报告');b.clicked.connect(self.download_report);answer_layout.addWidget(b);answer_layout.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(answer_widget);self.tabs.addTab(scroll,'评分与提交')
        self.cancel_task=QPushButton('取消当前任务');self.cancel_task.clicked.connect(lambda:self.control('cancel'));layout.addWidget(self.cancel_task)
        self.network_status=QLabel('材料尚未同步');self.network_status.setWordWrap(True);layout.addWidget(self.network_status)
        self.teaching_panel=panel;panel.setMinimumWidth(350)
        old=self._main_horiz.replaceWidget(0,panel)
        # Keep the hidden original inspector alive: its ParameterPanel is reused
        # for TF/manual preview. Deleting the parent destroys its C++ spin boxes.
        self._ordinary_inspector=old;old.setParent(self);old.hide()
        panel.show();self._main_horiz.setSizes([430,950])
        self.poll_timer=QTimer(self);self.poll_timer.setInterval(2000);self.poll_timer.timeout.connect(self.refresh);self.poll_timer.start()
        self.answer_widgets={};self.session={};QTimer.singleShot(0,self.refresh)

    def _load_last_params(self):pass
    def _save_last_params(self):pass
    def _on_params_changed(self):pass
    def _open_teaching(self):self.raise_();self.activateWindow()
    def _open_target_settings(self):self.statusBar().showMessage('正式实验使用已冻结的课程标定板参数。',6000)
    def _preflight(self,*args,**kwargs):self.refresh()
    def _run(self,mode='single'):
        if mode=='multi':
            window=gui.MainWindow();window.setWindowTitle('FAST-Calib2 · 多场景选做（不计入本次成绩）');self.practice_windows.append(window);window.show();return
        self.call(lambda:self.api.request(self.base+'/runs','POST',{}),lambda _:self.refresh(),'正在提交标定和独立验收任务…')
    def _stop(self):self.control('cancel')
    def _export_report(self):self.download_report()
    @property
    def base(self):return f'/sessions/{self.sid}/lidar-camera'
    @property
    def readonly(self):return self.session.get('status') in {'SUBMITTED','GRADED','REPORT_READY','VALIDATING'}
    @property
    def active(self):return next((j for j in (self.overview or {}).get('jobs',[]) if j['status'] in ('QUEUED','RUNNING')),None)

    def call(self,fn,success,status='正在同步…'):
        if self.network or self._closing:return
        self.network_status.setText(status);self._progress.show()
        task=Task(fn,self);self.network=task;box={}
        task.done.connect(lambda value:box.update(value=value));task.failed.connect(lambda msg:box.update(error=msg))
        def finished():
            self.network=None;task.deleteLater();self._progress.hide()
            if self._closing:return
            if 'error' in box:
                self.network_status.setText(box['error']);self.statusBar().showMessage(box['error'],12000)
            else:
                self.network_status.setText('材料与平台已同步')
                try:success(box.get('value'))
                except Exception as exc:self.network_status.setText(str(exc))
        task.finished.connect(finished);task.start()

    def refresh(self):
        if self.network or self._closing:return
        def fetch():
            result={'overview':self.api.request(self.base),'session':self.api.request(f'/sessions/{self.sid}'),'answers':self.api.request(f'/sessions/{self.sid}/answers')}
            active=next((j for j in result['overview']['jobs'] if j['kind']=='LC_CAPTURE' and j['status']=='RUNNING'),None)
            if active:
                try:result['preview']=self.api.request(self.base+f"/jobs/{active['id']}/preview",output=self.cache/'preview.jpg')
                except Exception:pass
            return result
        self.call(fetch,self.render)

    def configure(self):
        rid=self.rig.currentData()
        if rid:self.call(lambda:self.api.request(self.base+'/configuration','POST',{'rig_id':rid}),lambda _:self.refresh())

    def render(self,value):
        self.overview=value['overview'];self.session=value['session'];course=self.overview['course']
        self.setWindowTitle(f"FAST-Calib2 · EXP05 #{self.sid} · {self.session.get('student_name','学生')}")
        status={'READY':'待开始','RUNNING':'实验进行中','SUBMITTABLE':'可以提交','REPORT_READY':'报告已生成','SUBMITTED':'已提交','GRADED':'已复核'}.get(self.session['status'],self.session['status'])
        self.identity.setText(f"{self.session.get('student_name','学生')} · EXP05 #{self.sid}\n{status} · {course['version']}")
        self._status_badge.setText('EXP05 · '+status)
        self.statusBar().showMessage('教学实验 · 材料自动同步到当前学生记录')
        if not self.rig.count():
            for r in course['rigs']:self.rig.addItem(r['name'],r['id'])
        config=self.overview.get('configuration')
        if config:
            self.rig.setCurrentIndex(self.rig.findData(config['rig_id']))
            params={**gui.PARAM_DEFAULTS,**config['board'],**config['rig']['intrinsics'],'lidar_camera_yaw_deg':config['rig']['lidar_camera_yaw_deg'],'lidar_topic':'/exp05/points'}
            self._params.set_params(params)
        self.course_label.setText(f"{course['model']} · {' × '.join(map(str,course['resolution']))}\n四圆环与 ArUco 板 · 标签 {course['board']['marker_size']:.2f} m")
        live_capture=course.get('live_capture_enabled') is True
        if live_capture:
            self.mode_notice.setText('当前验收方式：Bag 导入或实车采集')
            self.data_help.setText('求解和验证使用两个不同板位。采集时保持标定板及传感器静止；新板位移动 ≥0.20 m 或法向改变 ≥10°。')
        else:
            self.mode_notice.setText('当前验收方式：离线 Bag\n分别导入求解与独立验证材料；运行实验时不要求相机或雷达在线。')
            self.data_help.setText('请导入两个不同板位的离线 Bag；也可从一个 Bag 选择两个不重叠的静止时间段。传感器安装关系必须相同，新板位移动 ≥0.20 m 或法向改变 ≥10°。')
        for widget in (self.capture_duration_label,self.seconds,self.capture_btn,self.stop_capture_btn):
            widget.setVisible(live_capture)
        self.seconds.setMaximum(course['max_capture_sec'])
        scene_labels={'READY':'检测完成','QUEUED':'等待检测','RUNNING':'检测中','FAILED':'检测失败','CANCELLED':'已取消','INTERRUPTED':'已中断','TIMED_OUT':'检测超时'}
        self.scene_status.setText('\n'.join((('求解' if r=='train' else '验证')+'：'+next((scene_labels.get(s['status'],s['status']) for s in self.overview['scenes'] if s['role']==r),'未准备')) for r in ('train','validation')))
        warnings=[]
        for scene in self.overview['scenes']:
            for check in scene['evidence'].get('stability',{}).values():
                if isinstance(check,dict) and check.get('status')=='UNKNOWN':warnings.append(check.get('reason','稳定性证据不足'))
        if warnings:self.scene_status.setText(self.scene_status.text()+'\n'+'\n'.join(dict.fromkeys(warnings)))
        old=self.dataset.currentData();self.dataset.blockSignals(True);self.dataset.clear()
        for d in self.overview['datasets']:
            if d['status']=='IMPORTED':self.dataset.addItem(d['name']+' · '+d['id'][:6],d['id'])
        if old:self.dataset.setCurrentIndex(max(0,self.dataset.findData(old)))
        self.dataset.blockSignals(False)
        if old!=self.dataset.currentData() or not self.lidar.count():self.dataset_changed()
        active=self.active
        self.setup_group.setEnabled(not self.readonly and not active);self.data_group.setEnabled(not self.readonly and not active)
        # Stop remains reachable while the rest of the preparation form is locked.
        self.cancel_task.setEnabled(bool(active) and not self.readonly)
        self._act_stop.setEnabled(bool(active) and not self.readonly)
        if active and active['kind']=='LC_CAPTURE':
            self._act_stop.setText('停止录制并保存')
            self._act_stop.triggered.disconnect();self._act_stop.triggered.connect(lambda:self.control('stop'))
        else:
            self._act_stop.setText('取消任务');self._act_stop.triggered.disconnect();self._act_stop.triggered.connect(self._stop)
        self._act_single.setEnabled(not self.readonly and not active and len([s for s in self.overview['scenes'] if s['status']=='READY'])==2)
        self.questions.setEnabled(not self.readonly);self.save_answers_btn.setEnabled(not self.readonly and not active)
        acc=self.overview['acceptance'];score=self.overview['score']
        self.score_label.setText(f"③ {'验收通过' if acc['passed'] else '验收完成 · 质量不通过' if acc['completed'] else '验收未完成'}\n自动成绩 {score['total']}/100"+(f" · 最终成绩 {self.session.get('final_score')}" if self.readonly else ''))
        self.score_text.setPlainText('\n'.join(f"{i['name']}：{i['score']}/{i['max_score']}\n{i['reason']}" for i in score['items'])+'\n\n'+'\n'.join(acc['reasons']))
        self.build_questions(course['answers'],value['answers'])
        self.submit_btn.setEnabled(not self.readonly and not active and acc['completed'] and not self.answer_dirty and self.session['status']=='SUBMITTABLE')
        if active:self.network_status.setText(f"{active['status']} · {active['stage']}")
        elif self.overview['jobs'] and self.overview['jobs'][0].get('error'):self.network_status.setText(self.overview['jobs'][0]['error'])
        if value.get('preview'):
            self._viz._det_viewer.load_file(str(value['preview']));self._viz._det_viewer.fit();self._viz._source_hint.setText('实时预览 · 原始分辨率数据由后台记录')
        latest=self.overview.get('latest_result')
        if latest and latest['id']!=self.shown_job:self.load_result(latest)
        elif not latest and self.shown_job:
            self.shown_job=None;self._last_parsed_result=None;self._results._result_badge.setText('旧结果已失效');self._viz._source_hint.setText('材料已变化，需要重新标定验收')
        elif not active and not latest:self.show_selected_scene()

    def dataset_changed(self):
        if not self.overview:return
        ds=next((d for d in self.overview['datasets'] if d['id']==self.dataset.currentData()),None)
        self.lidar.clear();self.image.clear()
        if not ds:return
        for s in ds['streams']:
            if s['msg_type'].endswith(('/PointCloud2','/CustomMsg')):self.lidar.addItem(s['name'],s['id'])
            elif s['msg_type'].endswith(('/Image','/CompressedImage')):self.image.addItem(s['name'],('stream',s['id']))
        for image in ds['summary'].get('images',[]):self.image.addItem(image['name'],('file',image['id']))

    def import_directory(self):
        directory=QFileDialog.getExistingDirectory(self,'选择 Bag 目录')
        if not directory:return
        files=[p for p in Path(directory).iterdir() if p.is_file() and (p.name=='metadata.yaml' or p.suffix.lower() in {'.db3','.mcap','.png','.jpg','.jpeg','.bmp'})]
        if not any(p.suffix.lower() in {'.png','.jpg','.jpeg','.bmp'} for p in files):
            photo,_=QFileDialog.getOpenFileName(self,'可选：为仅含雷达的 Bag 选择配图；含相机流可取消','','图片 (*.png *.jpg *.jpeg *.bmp)')
            if photo:files.append(Path(photo))
        self.upload(files)
    def import_files(self):
        files,_=QFileDialog.getOpenFileNames(self,'选择 Bag 文件与配套图像','','实验材料 (*.db3 *.mcap *.png *.jpg *.jpeg *.bmp metadata.yaml)')
        if files:self.upload([Path(p) for p in files])
    def upload(self,files):
        if not files:return
        def work():
            ds=self.api.request(self.base+'/datasets','POST',{'name':files[0].parent.name,'files':[{'name':p.name,'size_bytes':p.stat().st_size} for p in files]})
            for i,p in enumerate(files):self.api.request(self.base+f"/datasets/{ds['id']}/files/{i}",'PUT',file=p)
            self.api.request(self.base+f"/datasets/{ds['id']}/commit",'POST',{})
        self.call(work,lambda _:self.refresh(),'正在流式上传材料，请稍候…')
    def assign_scene(self):
        source=self.image.currentData()
        if not source or not self.dataset.currentData():self.network_status.setText('请先导入并选择数据集、雷达和图像来源');return
        payload={'role':self.role.currentData(),'dataset_id':self.dataset.currentData(),'lidar_stream_id':self.lidar.currentData(),'image_stream_id':source[1] if source[0]=='stream' else None,'image_file_id':source[1] if source[0]=='file' else None,'start_sec':self.start.value(),'end_sec':self.end.value() or None,'roi':None if self.auto_roi.isChecked() else {k:v.value() for k,v in self.roi.items()}}
        self.shown_scene=None
        self.call(lambda:self.api.request(self.base+'/scenes','POST',payload),lambda _:self.refresh())
    def capture(self):
        payload={'role':self.role.currentData(),'duration_sec':self.seconds.value()}
        self.call(lambda:self.api.request(self.base+'/captures','POST',payload),lambda _:self.refresh(),'正在排队，任务开始后请保持板位静止…')
    def control(self,action):
        if self.active:
            jid=self.active['id'];self.call(lambda:self.api.request(self.base+f'/jobs/{jid}/{action}','POST',{}),lambda _:self.refresh())

    def build_questions(self,questions,answers):
        signature=json.dumps(questions,sort_keys=True)
        if signature!=self.question_signature:
            self.question_signature=signature
            while self.question_layout.count():
                item=self.question_layout.takeAt(0)
                if item.widget():item.widget().deleteLater()
            self.answer_widgets={}
            for q in questions:
                box=QGroupBox();layout=QVBoxLayout(box);title=QLabel(q['prompt']);title.setWordWrap(True);layout.addWidget(title)
                if q['kind']=='choice':
                    group=QButtonGroup(box)
                    for i,o in enumerate(q['options']):
                        button=QRadioButton(o['label']);button.setProperty('option_id',o['id']);group.addButton(button,i);layout.addWidget(button)
                    group.buttonClicked.connect(self.mark_dirty);self.answer_widgets[q['id']]=group
                else:
                    edit=QTextEdit();edit.setMaximumHeight(100);edit.textChanged.connect(self.mark_dirty);layout.addWidget(edit);self.answer_widgets[q['id']]=edit
                self.question_layout.addWidget(box)
        if not self.answer_dirty or self.readonly:
            values={a['question_id']:a['answer_text'] for a in answers}
            for key,w in self.answer_widgets.items():
                w.blockSignals(True)
                if isinstance(w,QButtonGroup):
                    for b in w.buttons():b.setChecked(b.property('option_id')==values.get(key))
                else:w.setPlainText(values.get(key,''))
                w.blockSignals(False)
    def mark_dirty(self,*args):self.answer_dirty=True;self.submit_btn.setEnabled(False)
    def save_answers(self):
        values=[]
        for key,w in self.answer_widgets.items():
            answer=w.checkedButton().property('option_id') if isinstance(w,QButtonGroup) and w.checkedButton() else '' if isinstance(w,QButtonGroup) else w.toPlainText()
            if answer:values.append({'question_id':key,'answer_text':answer})
        def done(_):self.answer_dirty=False;self.refresh()
        self.call(lambda:self.api.request(f'/sessions/{self.sid}/answers','PUT',{'answers':values}),done)
    def submit(self):self.call(lambda:self.api.request(f'/sessions/{self.sid}/submit','POST',{}),lambda _:self.refresh(),'正在核验并冻结材料，生成报告…')

    def show_selected_scene(self,*args):
        if not self.overview or self.network or self.active:return
        scene=next((s for s in self.overview['scenes'] if s['role']==self.role.currentData() and s['status']=='READY'),None)
        if not scene or self.shown_scene==scene['id']:return
        jid=scene['evidence']['job_id'];path=self.cache/scene['id']/'detection.png'
        points=self.cache/scene['id']/'points.bin'
        def done(_):
            self.shown_scene=scene['id'];self._viz._det_viewer.load_file(str(path));self._viz._source_hint.setText(('求解' if scene['role']=='train' else '验证')+'场景 · 后台检测证据')
            self._viz._det_viewer.fit()
            cloud=np.fromfile(points,dtype='<f4').reshape(-1,3)
            if len(cloud):self._viz._cloud_viewer.set_cloud_data(cloud,None,'LiDAR 原始坐标')
            stability=scene['evidence'].get('stability',{}).get('lidar',{})
            if stability.get('status')=='UNKNOWN':self.network_status.setText(stability.get('reason','点云稳定性未知'))
        def fetch():
            self.api.request(self.base+f'/jobs/{jid}/artifacts/points',output=points)
            return self.api.request(self.base+f'/jobs/{jid}/artifacts/detection',output=path)
        self.call(fetch,done)
    def load_result(self,job):
        def fetch():
            folder=self.cache/job['id'];folder.mkdir(exist_ok=True)
            for key in ('train_overlay','validation_overlay','train_detection','validation_detection'):
                self.api.request(self.base+f"/jobs/{job['id']}/artifacts/{key}",output=folder/(key+'.jpg'))
            scene=next(s for s in self.overview['scenes'] if s['role']=='validation')
            self.api.request(self.base+f"/jobs/{scene['evidence']['job_id']}/artifacts/points",output=folder/'points.bin')
            return folder
        def done(folder):
            self.shown_job=job['id'];t=np.asarray(job['result']['parameters']['T_camera_optical_lidar'])
            self._last_parsed_result={'R':t[:3,:3],'t':t[:3,3]}
            cloud=np.fromfile(folder/'points.bin',dtype='<f4').reshape(-1,3)
            if len(cloud):self._viz._cloud_viewer.set_cloud_data(cloud,None,'验证场景 · LiDAR 坐标')
            self._results.update_results(t[:3,:3],t[:3,3]);self._viz._tf_viewer.set_transform(t[:3,:3],t[:3,3],'EXP05 后台本次运行')
            self._viz._det_viewer.load_file(str(folder/'validation_detection.jpg'));self._viz._overlay_viewer.load_file(str(folder/'validation_overlay.jpg'))
            self._viz._det_viewer.fit();self._viz._overlay_viewer.fit()
            self._viz._source_hint.setText('独立验证场景 · 固定外参投影 · '+job['id'][:8])
            self._results._result_badge.setText('后台自动结果');self._results._result_source.setText('EXP05 #'+str(self.sid)+' · '+job['id'])
            self._results._quality_edit.setPlainText(self.score_text.toPlainText())
            metrics=job['result']['metrics']
            self._results._metric_labels['quality'].setText('通过' if self.overview['acceptance']['passed'] else '未通过')
            self._results._metric_labels['rmse'].setText(f"{metrics['training_rms_mm']:.2f}")
            self._results._metric_labels['geometry'].setText(f"{max(g['max_mm'] for g in job['result']['geometry'].values()):.2f}")
        self.call(fetch,done,'正在加载本次检测与投影图…')

    def _open_manual_extrinsic_preview(self):
        if not self.overview or not self.overview.get('latest_result'):
            self.network_status.setText('请先完成正式标定，再打开手动观察练习');return
        scene=next(s for s in self.overview['scenes'] if s['role']=='train');jid=scene['evidence']['job_id'];folder=self.cache/scene['id'];folder.mkdir(exist_ok=True)
        def fetch():
            job=self.api.request(self.base+f'/jobs/{jid}')
            names={a['id']:a['name'] for a in job['result']['artifacts']}
            for key in ('bag','metadata','image','points'):
                path=folder/names[key]
                if not path.exists():self.api.request(self.base+f'/jobs/{jid}/artifacts/{key}',output=path)
            return names
        def done(names):
            params=self._params.get_params();params.update(bag_path=str(folder/names['bag']),image_path=str(folder/names['image']),lidar_topic='/exp05/points')
            dlg=gui.ManualExtrinsicPreviewDialog(params,current_result=self._last_parsed_result,parent=self);dlg.setWindowTitle('手动观察与对比 · 不改变正式外参与成绩');dlg.exec_()
        self.call(fetch,done,'正在准备手动观察所需的点云…')
    def download_report(self):
        sid=self.session.get('submission_id')
        if not sid:self.network_status.setText('提交实验后可下载报告');return
        path,_=QFileDialog.getSaveFileName(self,'保存实验报告',f'EXP05-{self.sid}.pdf','PDF (*.pdf);;HTML (*.html)')
        if not path:return
        def fetch():
            report=self.api.request(f'/submissions/{sid}/report');kind='html' if path.endswith('.html') else 'pdf'
            url=report.get(kind+'_url')
            if not url:raise RuntimeError('该格式报告尚未就绪，请检查平台报告状态')
            if url.startswith('/api/v1'):url=url[len('/api/v1'):]
            return self.api.request(url,output=path)
        self.call(fetch,lambda _:self.network_status.setText('报告已保存到 '+path))
    def closeEvent(self,event):
        self.poll_timer.stop();self.api.cancelled=True
        super().closeEvent(event)
        if event.isAccepted():self.api.token=''


def standalone_login(api,parent=None):
    dialog=QDialog(parent);dialog.setWindowTitle('从教学平台进入 EXP05');form=QFormLayout(dialog)
    notice=QLabel('从 Web 打开工作台可自动登录。此入口用于单独启动工作台。');notice.setWordWrap(True);form.addRow(notice)
    username=QLineEdit();password=QLineEdit();password.setEchoMode(QLineEdit.Password);form.addRow('学生账号',username);form.addRow('密码',password)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
    if dialog.exec_()!=QDialog.Accepted:return None
    value=api.request('/auth/login','POST',{'username':username.text(),'password':password.text()});password.clear();api.token=value['access_token']
    return api.request('/experiments/EXP05/sessions','POST',{})['id']


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--teaching',action='store_true');parser.add_argument('--platform-handoff-stdin',action='store_true');parser.add_argument('--api-url',default='http://127.0.0.1:8000');args=parser.parse_args()
    app=QApplication.instance() or QApplication(sys.argv);app.setStyle('Fusion');gui.apply_app_theme(app,'light')
    try:
        if args.platform_handoff_stdin:
            payload=json.loads(sys.stdin.buffer.read(16384));api=Api(payload['api_url'])
            result=api.request('/auth/workbench/exchange','POST',{'ticket':payload.pop('ticket')});api.token=result['access_token']
            sid=result['session_id']
            if sid!=payload['session_id']:raise RuntimeError('实验绑定不匹配，请从平台重新打开')
        else:
            api=Api(args.api_url);sid=standalone_login(api)
            if sid is None:return
        session=api.request(f'/sessions/{sid}')
        if session['experiment_code']!='EXP05':raise RuntimeError('本工作台教学模式仅用于 EXP05')
        window=TeachingWindow(api,sid);window.show();sys.exit(app.exec_())
    except Exception as exc:
        gui.QMessageBox.critical(None,'EXP05 连接失败',str(exc));return
