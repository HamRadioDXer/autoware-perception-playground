"""Native EXP05 classroom UX checks, without a live platform or account."""
import copy
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from PyQt5.QtCore import QSettings
from PyQt5.QtWidgets import QApplication,QLineEdit
import fast_calib_gui as gui
from teaching_mode import TeachingWindow,Api
APP=QApplication.instance() or QApplication([])
COURSE=Path(os.environ.get('ATP_BUNDLE_ROOT', str(Path(__file__).resolve().parents[3]))) / 'configs/exp05.yaml'

class TeachingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.settings=patch.object(gui,'QSettings',lambda *a:QSettings(str(Path(self.temp.name)/'settings.ini'),QSettings.IniFormat));self.settings.start()
        self.refresh=patch.object(TeachingWindow,'refresh');self.refresh.start()
        self.win=TeachingWindow(Api('http://127.0.0.1:8000'),42)
        self.win.poll_timer.stop()
        course=yaml.safe_load(COURSE.read_text())
        self.value={'overview':{'course':course,'configuration':None,'datasets':[],'jobs':[],'scenes':[],'latest_result':None,'score':{'total':0,'items':[]},'acceptance':{'completed':False,'passed':False,'reasons':['尚未完成独立验收']}},'session':{'id':42,'status':'RUNNING','student_name':'测试学生','steps':[]},'answers':[]}
        self.win.render(copy.deepcopy(self.value))
    def tearDown(self):
        self.win.close();APP.processEvents();self.refresh.stop();self.settings.stop();self.temp.cleanup()
    def test_sso_window_has_identity_and_no_password_field(self):
        self.assertIn('测试学生',self.win.identity.text())
        self.assertIn('EXP05 #42',self.win.windowTitle())
        self.assertFalse(any(e.echoMode()==QLineEdit.Password for e in self.win.findChildren(QLineEdit)))
        self.assertFalse(self.win.submit_btn.isEnabled())
        self.assertFalse(self.win._act_single.isEnabled())
    def test_offline_bag_mode_hides_capture_and_explains_runtime_requirement(self):
        self.assertIn('离线 Bag',self.win.mode_notice.text())
        self.assertIn('不要求相机或雷达在线',self.win.mode_notice.text())
        self.assertTrue(self.win.seconds.isHidden())
        self.assertTrue(self.win.capture_btn.isHidden())
        self.assertTrue(self.win.stop_capture_btn.isHidden())
        self.assertIn('两个不同板位',self.win.data_help.text())
    def test_polling_preserves_unsaved_answers(self):
        button=self.win.answer_widgets['transform'].buttons()[0] if 'transform' in self.win.answer_widgets else next(w for w in self.win.answer_widgets.values() if hasattr(w,'buttons')).buttons()[0]
        button.click();self.assertTrue(self.win.answer_dirty)
        self.win.render(copy.deepcopy(self.value))
        self.assertTrue(button.isChecked());self.assertFalse(self.win.submit_btn.isEnabled())
    def test_recording_exposes_stop_and_cancel_with_setup_locked(self):
        self.value['overview']['course']['acceptance_mode']='hybrid'
        self.value['overview']['course']['live_capture_enabled']=True
        self.value['overview']['jobs']=[{'id':'record','status':'RUNNING','kind':'LC_CAPTURE','stage':'正在采集'}]
        self.win.render(self.value)
        self.assertFalse(self.win.capture_btn.isHidden())
        self.assertFalse(self.win.data_group.isEnabled())
        self.assertTrue(self.win._act_stop.isEnabled())
        self.assertIn('保存',self.win._act_stop.text())
        self.assertTrue(self.win.cancel_task.isEnabled())
    def test_completed_poor_quality_is_submittable_but_readonly_after_submission(self):
        self.value['overview']['acceptance']={'completed':True,'passed':False,'reasons':['验证误差超限']}
        self.value['session']['status']='SUBMITTABLE';self.win.render(self.value)
        self.assertTrue(self.win.submit_btn.isEnabled())
        self.assertIn('质量不通过',self.win.score_label.text())
        self.value['session']['status']='REPORT_READY';self.win.render(self.value)
        for widget in (self.win.submit_btn,self.win.data_group,self.win.questions,self.win.setup_group):self.assertFalse(widget.isEnabled())
    def test_classroom_screen_layout(self):
        for width,height in ((1366,768),(1920,1080)):
            self.win.resize(width,height);self.win.show();APP.processEvents()
            self.assertTrue(self.win.identity.isVisible())
            self.assertTrue(self.win.teaching_panel.isVisible())
            self.assertGreaterEqual(self.win.teaching_panel.width(),350)
            self.assertLessEqual(self.win.minimumSizeHint().height(),height)
            self.assertLessEqual(self.win.minimumSizeHint().width(),width)
    def test_close_clears_token(self):
        self.win.api.token='in-memory-only';self.win.close();APP.processEvents()
        self.assertEqual(self.win.api.token,'')
    def test_course_configuration_keeps_original_parameter_widgets_alive(self):
        import gc
        course=self.value['overview']['course'];rig=course['rigs'][0]
        self.value['overview']['configuration']={'rig_id':rig['id'],'rig':rig,'board':course['board'],'model':course['model']}
        gc.collect();self.win.render(self.value)
        self.assertEqual(self.win._params.get_params()['fx'],rig['intrinsics']['fx'])
        self.assertIn('1920',self.win.course_label.text())
        self.assertFalse(self.win._act_single.isEnabled())

if __name__=='__main__':unittest.main()
