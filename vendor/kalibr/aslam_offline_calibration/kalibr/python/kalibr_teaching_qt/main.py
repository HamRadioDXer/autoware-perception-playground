#!/usr/bin/env python3
"""Kalibr Teaching UI entry point."""

import sys

from kalibr_teaching_qt.qt_bootstrap import prepare_pyqt_environment, post_cv2_import_cleanup
from kalibr_teaching_qt.theme import GLOBAL_STYLE

prepare_pyqt_environment()

from PyQt5.QtWidgets import QApplication


def main():
    prepare_pyqt_environment()
    app = QApplication(sys.argv)
    app.setStyleSheet(GLOBAL_STYLE)

    from kalibr_teaching_qt.main_window import MainWindow

    # OpenCV may load when teaching modules import; restore PyQt5 plugin path.
    post_cv2_import_cleanup()

    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
