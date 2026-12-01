"""Prepare Qt environment before PyQt5 / OpenCV are used together."""

import os
import sys


def _paths_contain_opencv_qt(value):
    if not value:
        return False
    low = value.lower()
    return "cv2" in low or "opencv" in low


def sanitize_opencv_qt_plugins():
    """Remove OpenCV-bundled Qt plugin paths that break PyQt5 (xcb crash)."""
    for var in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        if _paths_contain_opencv_qt(os.environ.get(var, "")):
            os.environ.pop(var, None)
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")


def prepare_pyqt_environment():
    """Call before QApplication(); prefer PyQt5's platform plugins."""
    sanitize_opencv_qt_plugins()
    try:
        import PyQt5
        pyqt_plugins = os.path.join(
            os.path.dirname(PyQt5.__file__), "Qt5", "plugins"
        )
        if os.path.isdir(pyqt_plugins):
            os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = pyqt_plugins
    except ImportError:
        pass


def post_cv2_import_cleanup():
    """Call after import cv2 if OpenCV re-injected its Qt plugins."""
    sanitize_opencv_qt_plugins()
    prepare_pyqt_environment()
