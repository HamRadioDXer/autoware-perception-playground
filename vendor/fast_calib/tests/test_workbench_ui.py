"""Headless interaction regressions: python3 -B -m unittest discover -s tests -v."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from PyQt5.QtCore import QSettings, Qt, QTimer, QUrl, QMimeData, QPointF
from PyQt5.QtGui import QDropEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
import fast_calib_gui as gui
import numpy as np

APP = QApplication.instance() or QApplication([])


def until(predicate, timeout=4000):
    end = time.monotonic() + timeout / 1000
    while not predicate() and time.monotonic() < end:
        QTest.qWait(5)
    if not predicate():
        raise AssertionError("Qt operation timed out")


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="calib-ui-test-")
        self.root = Path(self.temp.name)
        settings = lambda *args: QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        self.settings_patch = patch.object(gui, "QSettings", settings)
        self.settings_patch.start()
        gui.apply_app_theme(APP, "dark")
        self.widgets = []

    def tearDown(self):
        for widget in reversed(self.widgets):
            widget.close()
        until(lambda: all(not w.isVisible() for w in self.widgets))
        APP.processEvents()
        self.settings_patch.stop()
        self.temp.cleanup()

    def window(self):
        win = gui.MainWindow()
        self.widgets.append(win)
        return win

    def manual(self):
        image = self.root / "image.png"
        gui.cv2.imwrite(str(image), np.zeros((240, 320, 3), dtype=np.uint8))
        params = dict(gui.PARAM_DEFAULTS, bag_path=str(self.root), image_path=str(image),
                      fx=200.0, fy=200.0, cx=160.0, cy=120.0, k1=0.0, k2=0.0, p1=0.0, p2=0.0)
        dlg = gui.ManualExtrinsicPreviewDialog(params)
        self.widgets.append(dlg)
        return dlg

    @staticmethod
    def fake_cloud(*_args):
        # Camera FLU looks along LiDAR +X at identity pose.
        points = np.array([[3, -.1, 0], [3, .1, 0], [4, 0, .1]], dtype=np.float64)
        return points, None, {"sampled_points": 3}

    def test_small_screen_and_result_pages(self):
        win = self.window()
        for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
            win.resize(width, height)
            win.show()
            APP.processEvents()
            win._apply_default_splitter_sizes()
            APP.processEvents()
            self.assertEqual((win.width(), win.height()), (width, height))
            for index in range(win._results._tabs.count()):
                win._results._tabs.setCurrentIndex(index)
                APP.processEvents()
                self.assertLessEqual(win.minimumSizeHint().height(), height)

    def test_config_roundtrip_precision(self):
        panel = self.window()._params
        expected = dict(gui.PARAM_DEFAULTS, fx=1351.54444827, x_min=-1.77,
                        use_auto_lidar_roi=False, image_path="/tmp/带空格 image.png")
        panel.set_params(expected)
        path = self.root / "config.yaml"
        panel.save_yaml(str(path))
        panel.set_params(dict(expected, fx=100))
        panel.load_yaml(str(path))
        actual = panel.get_params()
        self.assertAlmostEqual(actual["fx"], expected["fx"], places=8)
        self.assertEqual(actual["image_path"], expected["image_path"])
        self.assertFalse(actual["use_auto_lidar_roi"])
        self.assertTrue(panel._roi_spins["x_min"].isEnabled())

    def test_file_drop_rejects_wrong_type(self):
        edit = gui.PathEdit("image")
        good = self.root / "image.png"
        gui.cv2.imwrite(str(good), np.zeros((4, 4, 3), np.uint8))
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(good))])
        event = QDropEvent(QPointF(1, 1), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        self.assertEqual(edit._drop_path(event), str(good))
        mime.setUrls([QUrl.fromLocalFile(str(self.root))])
        self.assertIsNone(edit._drop_path(event))

    def test_active_tf_zoom_routes_to_tf(self):
        viz = self.window()._viz
        viz._tabs.setCurrentIndex(2)
        before = viz._tf_viewer._zoom
        other = viz._cloud_viewer._zoom
        viz._zoom_in()
        self.assertGreater(viz._tf_viewer._zoom, before)
        self.assertEqual(viz._cloud_viewer._zoom, other)

    def test_missing_metrics_are_not_zero_or_pass(self):
        results = self.window()._results
        quality = gui.assess_quality({})
        results.update_quality(quality, {})
        self.assertEqual(results._metric_labels["rmse"].text(), "未获取")
        self.assertEqual(results._metric_labels["geometry"].text(), "未获取")
        self.assertNotEqual(results._metric_labels["quality"].text(), "通过")

    def test_preflight_runs_off_main_thread_without_modal(self):
        win = self.window()
        win.show()
        result = {"ok": False, "errors": ["bag 路径不存在"], "warnings": [], "details": {}}
        with patch.object(gui, "preflight_check", side_effect=lambda *_: (time.sleep(.1), result)[1]), \
                patch.object(gui.QMessageBox, "warning") as warning:
            win._preflight()
            self.assertFalse(win._params.isEnabled())
            until(lambda: win._check_worker is None)
            self.assertTrue(win._params.isEnabled())
            self.assertEqual(win._status_badge.property("state"), "error")
            self.assertIn('href="data"', win._check_notice.text())
            warning.assert_not_called()

    def test_old_result_is_not_loaded_as_new_run(self):
        win = self.window()
        win._params.set_params(dict(gui.PARAM_DEFAULTS, output_path=str(self.root)))
        path = self.root / "single_calib_result.txt"
        path.write_text("Rcl: [1,0,0,0,1,0,0,0,1]\nPcl: [0,0,0]\n")
        win._active_run_params = win._params.get_params()
        win._result_file_signatures = {path.name: win._file_signature(str(path))}
        with patch.object(gui, "generate_calibration_report") as report:
            win._load_results(from_run=True)
            self.assertIsNone(win._last_parsed_result)
            report.assert_not_called()

    def test_changed_config_marks_loaded_results_stale(self):
        win = self.window()
        win._loaded_params = win._params.get_params()
        win._params._cam_spins["fx"].setValue(1400)
        self.assertEqual(win._results._result_badge.text(), "对应上次配置")

    def test_incremental_dials_and_exclusive_axes(self):
        dlg = self.manual()
        xyz = dlg._dial_configs["translation"]
        dlg._ext_spins["x"].setValue(.123456)
        xyz["dial"].setValue(1)
        self.assertAlmostEqual(dlg._ext_spins["x"].value(), .133456, places=6)
        xyz["buttons"]["y"].click()
        xyz["dial"].setValue(2)
        self.assertEqual(dlg._ext_spins["y"].value(), .01)
        self.assertAlmostEqual(dlg._ext_spins["x"].value(), .133456, places=6)
        self.assertEqual(sum(b.isChecked() for b in xyz["buttons"].values()), 1)
        xyz["step"].setCurrentIndex(0)
        xyz["dial"].setValue(3)
        self.assertEqual(dlg._ext_spins["y"].value(), .011)
        dlg._preview_timer.stop()

    def test_cached_projection_and_failure_recovery(self):
        dlg = self.manual()
        with patch.object(gui, "read_bag_point_cloud_sample", side_effect=self.fake_cloud) as read:
            dlg._refresh_requested()
            until(lambda: dlg._displayed_revision == dlg._revision and dlg._worker is None)
            self.assertIsNotNone(dlg._viewer._pixmap_orig)
            dlg._viewer.zoom_in()
            scale = dlg._viewer._scale
            dlg._ext_spins["y"].setValue(.05)
            until(lambda: dlg._displayed_revision == dlg._revision and dlg._worker is None)
            self.assertEqual(dlg._viewer._scale, scale)
            dlg._ext_spins["yaw"].setValue(180)
            until(lambda: dlg._displayed_revision == dlg._revision and dlg._worker is None)
            self.assertIn("暂无法投影", dlg._status.toPlainText())
            dlg._ext_spins["yaw"].setValue(0)
            until(lambda: dlg._displayed_revision == dlg._revision and dlg._worker is None)
            self.assertIn("投影已更新", dlg._status.toPlainText())
            self.assertEqual(read.call_count, 1)

    def test_source_switch_discards_old_frame(self):
        dlg = self.manual()
        def slow_cloud(*args):
            time.sleep(.12)
            return self.fake_cloud(*args)
        with patch.object(gui, "read_bag_point_cloud_sample", side_effect=slow_cloud):
            dlg._refresh_requested()
            until(lambda: dlg._worker is not None)
            dlg._topic_edit.setText("/different")
            new_revision = dlg._revision
            until(lambda: dlg._worker is None and dlg._displayed_revision == new_revision)
            self.assertEqual(dlg._cache["cloud_key"][1], "/different")

    def test_continuous_drag_renders_and_finishes_latest(self):
        dlg = self.manual()
        with patch.object(gui, "read_bag_point_cloud_sample", side_effect=self.fake_cloud):
            for i in range(1, 35):
                dlg._ext_spins["y"].setValue(i*.001)
                QTest.qWait(15)
            self.assertIsNotNone(dlg._viewer._pixmap_orig)
            until(lambda: dlg._displayed_revision == dlg._revision and dlg._worker is None)

    def test_closing_preview_waits_for_worker(self):
        dlg = self.manual()
        dlg.show()
        def slow_cloud(*args):
            time.sleep(.15)
            return self.fake_cloud(*args)
        with patch.object(gui, "read_bag_point_cloud_sample", side_effect=slow_cloud):
            dlg._refresh_requested()
            until(lambda: dlg._worker is not None)
            dlg.reject()
            until(lambda: not dlg.isVisible() and dlg._worker is None)

    def test_known_transform_exports_and_flu_roundtrip(self):
        R = gui.rpy_to_matrix(.1, -.2, .3)
        t = np.array([.12, -.05, .23])
        result = gui.build_result_formats(R, t)
        np.testing.assert_allclose(result["T4"][:3, :3], R)
        np.testing.assert_allclose(result["T4"][:3, 3], t)
        flu = gui.camera_flu_transforms(R, t)
        R2, t2 = gui.cam_lidar_from_lidar_camera_flu(flu["R_lidar_flu"], flu["t_lidar_flu"])
        np.testing.assert_allclose(R2, R, atol=1e-12)
        np.testing.assert_allclose(t2, t, atol=1e-12)

    def test_overlay_background_latest_request_and_zoom(self):
        win = self.window()
        win.show()
        viz = win._viz
        params = dict(gui.PARAM_DEFAULTS, output_path=str(self.root), image_path="image.png")
        pcd = self.root / "colored_cloud.pcd"
        pcd.write_text("test sample")
        viz._params = params
        viz._cloud_path = str(pcd)
        viz._cloud_signature = viz._pcd_signature(str(pcd))
        viz._cloud_points = np.array([[0, 0, 3]], dtype=np.float32)
        def render(*args, **kwargs):
            time.sleep(.08)
            return np.full((240, 320, 3), 200 if kwargs["undistort"] else 100, dtype=np.uint8)
        with patch.object(gui, "render_cloud_overlay", side_effect=render):
            viz._rerender_overlay()
            self.assertIsNotNone(viz._overlay_worker)
            viz._undistort_cb.setChecked(False)
            until(lambda: viz._overlay_worker is None)
            self.assertEqual(int(viz._overlay_image[0, 0, 0]), 100)
            viz._overlay_viewer.zoom_in()
            scale = viz._overlay_viewer._scale
            viz._rerender_overlay()
            until(lambda: viz._overlay_worker is None)
            self.assertEqual(viz._overlay_viewer._scale, scale)

    def test_tf_uses_explicit_result_and_keeps_view_on_tab_switch(self):
        viz = self.window()._viz
        R, t = gui.rpy_to_matrix(.1, .2, .3), np.array([.1, .2, .3])
        viz._selected_result = ({"R": R, "t": t}, "single_calib_result.txt")
        viz._refresh_tf_view()
        np.testing.assert_allclose(viz._tf_viewer._t_lidar_camera, -(R.T @ t))
        self.assertFalse(viz._tf_viewer._details)
        viz._tf_details_cb.click()
        self.assertTrue(viz._tf_viewer._details)
        viz._tf_viewer.zoom_in()
        scale = viz._tf_viewer._zoom
        viz._tabs.setCurrentIndex(2)
        self.assertEqual(viz._tf_viewer._zoom, scale)

    def test_new_result_missing_assets_clears_old_views(self):
        viz = self.window()._viz
        old_image = np.full((10, 10, 3), 255, dtype=np.uint8)
        viz._det_viewer.set_image(old_image)
        viz._overlay_viewer.set_image(old_image)
        viz._cloud_path = "/previous/colored_cloud.pcd"
        viz._cloud_points = np.array([[0, 0, 3]], dtype=np.float32)
        viz._cloud_viewer.set_cloud_data(viz._cloud_points, None, "previous")
        params = dict(gui.PARAM_DEFAULTS, output_path=str(self.root))
        viz.refresh_after_calib(params, {"R": gui.rpy_to_matrix(.1, .2, .3), "t": np.zeros(3)}, "new.txt")
        self.assertIsNone(viz._det_viewer._pixmap_orig)
        self.assertIsNone(viz._overlay_viewer._pixmap_orig)
        self.assertIsNone(viz._cloud_viewer._points)
        viz._cloud_viewer._render()
        background = viz._cloud_viewer._pixmap.toImage().pixelColor(0, 0)
        self.assertEqual(background.name(), gui.theme_color("input").name())

    def test_malformed_results_are_rejected(self):
        path = self.root / "result.txt"
        for text in ("Rcl: [error]\nPcl: [0,0,0]", "Rcl: [1e999,0,0,0,1,0,0,0,1]\nPcl: [0,0,0]"):
            path.write_text(text)
            self.assertIsNone(gui.parse_calib_result(str(path)))

    def test_scene_records_and_multi_start(self):
        win = self.window()
        panel = win._params
        for i in range(3):
            panel.set_params(dict(gui.PARAM_DEFAULTS, output_path=str(self.root), bag_path=f"scene_{i}"))
            block = f"time: scene_{i}\nlidar_centers: [1,2,3]\nqr_centers: [4,5,6]\n"
            self.assertTrue(panel.capture_scene(i, block))
        panel.apply_scene(0)
        self.assertEqual(panel._bag_edit.text(), "scene_0")
        records = panel.locked_scene_records()
        self.assertEqual(len(records), 3)
        params = dict(panel.get_params(), scene_records=records)
        with patch.object(gui.CalibWorker, "run", lambda worker: worker.completed.emit(-2)):
            win._start_calibration(params, "multi")
            until(lambda: win._worker is None)
        self.assertEqual(win._last_mode, "multi")
        self.assertEqual((self.root / "circle_center_record.txt").read_text().count("time:"), 3)
        panel.clear_scene(1)
        self.assertEqual(len(panel.locked_scene_records()), 2)

    def test_stop_cleans_up_process_and_restores_controls(self):
        win = self.window()
        params = dict(win._params.get_params(), output_path=str(self.root))
        command = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"]
        with patch.object(gui.LOCATOR, "build_run_command", return_value=(command, "test process")):
            win._start_calibration(params, "single")
            until(lambda: win._worker and win._worker._process is not None)
            process = win._worker._process
            win._stop()
            until(lambda: win._worker is None)
            self.assertIsNotNone(process.poll())
            self.assertEqual(win._status_badge.text(), "已停止")
            self.assertTrue(win._act_single.isEnabled())

    def test_legacy_theme_and_reset_layout(self):
        win = self.window()
        win._set_theme("pink")
        self.assertEqual(APP.property("calibTheme"), "pink")
        win._set_theme("dark")
        self.assertEqual(APP.property("calibTheme"), "dark")
        win.resize(1366, 768)
        win.show()
        APP.processEvents()
        win._main_horiz.setSizes([700, 600])
        win._apply_default_splitter_sizes()
        self.assertLess(win._main_horiz.sizes()[0], 450)


if __name__ == "__main__":
    unittest.main()
