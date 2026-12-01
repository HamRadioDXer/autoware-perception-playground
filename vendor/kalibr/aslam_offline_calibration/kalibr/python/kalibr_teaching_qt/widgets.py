from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QLabel, QPushButton, QDoubleSpinBox, QSpinBox, QFrame

from kalibr_teaching_qt.theme import BORDER, TEXT_DIM


def label(text, bold=False, color=None):
    lb = QLabel(text)
    style = "background: transparent;"
    if color:
        style += f" color: {color};"
    if bold:
        style += " font-weight: bold;"
    lb.setStyleSheet(style)
    return lb


def primary_btn(text, height=38):
    btn = QPushButton(text)
    btn.setProperty("cls", "primary")
    btn.setFixedHeight(height)
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def secondary_btn(text, height=34):
    btn = QPushButton(text)
    btn.setProperty("cls", "secondary")
    btn.setFixedHeight(height)
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def danger_btn(text, height=34):
    btn = QPushButton(text)
    btn.setProperty("cls", "danger")
    btn.setFixedHeight(height)
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def hline():
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setStyleSheet(f"background-color: {BORDER};")
    f.setFixedHeight(1)
    return f


def dspin(vmin, vmax, val, dec=3, step=0.01):
    s = QDoubleSpinBox()
    s.setRange(vmin, vmax)
    s.setValue(val)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setMinimumHeight(32)
    return s


def ispin(vmin, vmax, val):
    s = QSpinBox()
    s.setRange(vmin, vmax)
    s.setValue(val)
    s.setMinimumHeight(32)
    return s
