"""Shared native Qt styling and small widgets for the calibration workbench."""
from pathlib import Path
import math

from PyQt5.QtCore import Qt, QPointF, QRectF, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPen, QPixmap
from PyQt5.QtWidgets import (
    QApplication, QDoubleSpinBox, QDial, QFrame, QGridLayout, QHBoxLayout, QLabel, QBoxLayout,
    QLineEdit, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

THEME_KEYS = ("dark", "pink")
THEMES = {
    "dark": {"label": "深色 · 仪器", "window": "#111820", "panel": "#19232e",
             "input": "#121b25", "raised": "#22303f", "border": "#2b3948",
             "text": "#e5edf5", "muted": "#a2b1c1", "accent": "#337dcc",
             "hover": "#4093eb", "selection": "#183e65", "success": "#66c9a1",
             "warning": "#e5b56b", "error": "#ed8791"},
    "pink": {"label": "浅色 · 洋红", "window": "#edf0f4", "panel": "#ffffff",
             "input": "#f6f8fa", "raised": "#e8edf3", "border": "#cbd3dd",
             "text": "#202d3c", "muted": "#5b6b7e", "accent": "#911b5d",
             "hover": "#a8236a", "selection": "#6f1649", "success": "#23754e",
             "warning": "#996416", "error": "#b63648"},
}


def theme_color(key):
    app = QApplication.instance()
    theme = app.property("calibTheme") if app else "dark"
    return QColor(THEMES.get(theme, THEMES["dark"])[key])


def apply_app_theme(app, theme_name):
    key = theme_name if theme_name in THEMES else "dark"
    t = THEMES[key]
    app.setProperty("calibTheme", key)
    app.setStyle("Fusion")
    font = QFont("Noto Sans CJK SC" if "Noto Sans CJK SC" in QFontDatabase().families() else "Sans Serif")
    font.setPixelSize(13)
    app.setFont(font)
    palette = QPalette()
    for role, token in ((QPalette.Window, "window"), (QPalette.WindowText, "text"),
                        (QPalette.Base, "input"), (QPalette.AlternateBase, "raised"),
                        (QPalette.Text, "text"), (QPalette.Button, "raised"),
                        (QPalette.ButtonText, "text"), (QPalette.Highlight, "accent"),
                        (QPalette.ToolTipBase, "raised"), (QPalette.ToolTipText, "text")):
        palette.setColor(role, QColor(t[token]))
    palette.setColor(QPalette.HighlightedText, Qt.white)
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(t["muted"]))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(t["muted"]))
    app.setPalette(palette)
    qss = """
        QWidget { color: @text; font-size: 13px; }
        QMainWindow, QDialog { background: @window; }
        QWidget#workbench, QScrollArea { background: @window; }
        QFrame#surface, QWidget#surface { background: @panel; border: 1px solid @border; border-radius: 6px; }
        QLabel { background: transparent; border: none; }
        QLabel#productTitle { font-size: 20px; font-weight: bold; }
        QLabel#sectionTitle { font-size: 15px; font-weight: bold; }
        QLabel#hintLabel { color: @muted; font-size: 12px; }
        QLabel#metricValue { font-size: 20px; font-weight: bold; }
        QLabel#codeLabel { font-family: monospace; }
        QLabel#statusBadge { color: @muted; background: @raised; padding: 5px 12px; border-radius: 4px; }
        QLabel#statusBadge[state="ready"], QLabel#statusBadge[state="success"] { color: @success; }
        QLabel#statusBadge[state="warning"] { color: @warning; }
        QLabel#statusBadge[state="error"] { color: @error; }
        QLabel#statusBadge[state="running"] { color: @hover; }
        QLabel#notice { background: @raised; color: @muted; padding: 8px 10px; border-radius: 4px; }
        QMenuBar { background: @window; padding: 2px 12px; }
        QMenuBar::item { padding: 4px 10px; background: transparent; }
        QMenuBar::item:selected, QMenu::item:selected { background: @raised; }
        QMenu { background: @panel; border: 1px solid @border; padding: 5px; }
        QMenu::item { padding: 7px 24px; }
        QToolBar { background: @panel; border: none; border-bottom: 1px solid @border; spacing: 8px; padding: 10px 16px; }
        QToolBar::separator { width: 1px; background: @border; margin: 6px; }
        QPushButton, QToolButton { background: @raised; color: @text; border: 1px solid @border;
            border-radius: 4px; padding: 6px 10px; min-height: 18px; }
        QPushButton:hover, QToolButton:hover { border-color: @accent; background: @raised; }
        QPushButton:pressed, QToolButton:pressed { background: @input; }
        QPushButton:focus, QToolButton:focus { border-color: @accent; }
        QPushButton:disabled, QToolButton:disabled { color: @muted; background: @panel; border-color: @border; }
        QPushButton#primaryActionBtn, QToolButton#primaryCommand, QPushButton#accentActionBtn {
            background: @accent; border-color: @accent; color: white; font-weight: bold; }
        QPushButton#primaryActionBtn:hover, QToolButton#primaryCommand:hover { background: @hover; }
        QToolButton#primaryCommand:disabled { background: @raised; color: @muted; border-color: @border; }
        QPushButton#axisEnableButton:checked { background: @selection; border: 1px solid @accent;
            color: white; font-weight: bold; }
        QToolButton#sectionToggle { background: transparent; border: none; text-align: left; font-weight: bold; padding: 8px; }
        QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox { background: @input; color: @text;
            border: 1px solid @border; border-radius: 4px; min-height: 22px; padding: 4px 7px; }
        QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus { border-color: @accent; }
        QLineEdit[invalid="true"], QDoubleSpinBox[invalid="true"] { border-color: @error; }
        QLineEdit:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled, QComboBox:disabled { color: @muted; background: @panel; }
        QDoubleSpinBox, QSpinBox { padding-right: 18px; }
        QDoubleSpinBox::up-button, QSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 17px; border-left: 1px solid @border; }
        QDoubleSpinBox::down-button, QSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 17px; border-left: 1px solid @border; }
        QDoubleSpinBox::up-arrow, QSpinBox::up-arrow { image: url("@assets/chevron-up.svg"); width: 10px; height: 10px; }
        QDoubleSpinBox::down-arrow, QSpinBox::down-arrow { image: url("@assets/chevron-down.svg"); width: 10px; height: 10px; }
        QComboBox::drop-down { width: 23px; border: none; }
        QComboBox::down-arrow { image: url("@assets/chevron-down.svg"); width: 12px; height: 12px; }
        QComboBox QAbstractItemView { background: @panel; selection-background-color: @accent; selection-color: white; }
        QPlainTextEdit { background: @input; color: @text; border: 1px solid @border; border-radius: 4px; padding: 8px; }
        QPlainTextEdit#logOutput { font-family: monospace; font-size: 12px; }
        QGroupBox { background: @panel; border: 1px solid @border; border-radius: 5px;
            margin-top: 12px; padding: 14px 10px 10px 10px; }
        QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; font-weight: bold; }
        QCheckBox, QRadioButton { spacing: 7px; background: transparent; }
        QCheckBox::indicator { width: 14px; height: 14px; background: @input; border: 1px solid @muted; border-radius: 3px; }
        QCheckBox::indicator:checked { background: @accent; border-color: @accent; image: url("@assets/check.svg"); }
        QCheckBox::indicator:disabled { border-color: @border; }
        QTabWidget::pane { border: none; background: @panel; }
        QTabBar::tab { background: transparent; color: @muted; padding: 9px 12px;
            border: none; border-bottom: 2px solid transparent; }
        QTabBar::tab:selected { color: @text; border-bottom: 2px solid @accent; font-weight: bold; }
        QTabBar::tab:hover { background: @raised; }
        QTabBar QToolButton { padding: 2px; }
        QScrollArea { border: none; }
        QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
        QScrollBar::handle:vertical { background: @border; min-height: 28px; border-radius: 3px; }
        QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
        QScrollBar::handle:horizontal { background: @border; min-width: 28px; border-radius: 3px; }
        QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
        QScrollBar::add-page, QScrollBar::sub-page { background: none; }
        QSplitter::handle { background: @window; }
        QSplitter::handle:hover { background: @accent; }
        QTableWidget { background: @input; alternate-background-color: @panel; border: none;
            gridline-color: @border; selection-background-color: @selection; }
        QTableWidget::item { padding: 5px; }
        QHeaderView::section { background: @raised; color: @muted; border: none; padding: 5px; }
        QStatusBar { background: @panel; border-top: 1px solid @border; color: @muted; }
        QStatusBar::item { border: none; }
        QProgressBar { background: @input; border: none; border-radius: 2px; max-height: 4px; }
        QProgressBar::chunk { background: @accent; }
        QToolTip { background: @raised; color: @text; border: 1px solid @border; padding: 6px; }
    """
    qss = qss.replace("@assets", (Path(__file__).resolve().parent / "ui_assets").as_posix())
    for name, value in t.items():
        qss = qss.replace("@" + name, value)
    app.setStyleSheet(qss)
    for widget in app.allWidgets():
        widget.update()
    return key


def set_state(label, text, state="idle"):
    label.setText(text)
    label.setProperty("state", state)
    label.style().unpolish(label)
    label.style().polish(label)


def icon(name):
    """Small line icons without platform-dependent glyphs or asset paths."""
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(2, 2)
    painter.setPen(QPen(QColor("#8caac9"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if name == "play":
        painter.drawLine(6, 3, 16, 10); painter.drawLine(16, 10, 6, 17); painter.drawLine(6, 17, 6, 3)
    elif name == "stop":
        painter.drawRoundedRect(QRectF(4, 4, 12, 12), 1, 1)
    elif name == "check":
        painter.drawEllipse(QRectF(2, 2, 16, 16))
        painter.drawLine(5, 10, 8, 13); painter.drawLine(8, 13, 14, 7)
    elif name == "folder":
        painter.drawPolyline(*[QPointF(x, y) for x, y in ((2, 16), (2, 4), (8, 4), (10, 6), (18, 6), (18, 16), (2, 16))])
    elif name == "tune":
        for x, y in ((4, 7), (10, 13), (16, 6)):
            painter.drawLine(x, 2, x, 18); painter.drawEllipse(QRectF(x-2, y-2, 4, 4))
    elif name == "layers":
        for y in (5, 10, 15):
            painter.drawLine(3, y, 17, y)
    else:
        painter.drawRoundedRect(QRectF(3, 3, 14, 14), 3, 3)
        painter.drawLine(7, 10, 13, 10); painter.drawLine(10, 7, 10, 13)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


class CommitSpinBox(QDoubleSpinBox):
    """Scrolling a settings pane must not accidentally edit an unfocused value."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setKeyboardTracking(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAlignment(Qt.AlignRight)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class InstrumentDial(QDial):
    """Native dial interaction, with a flat instrument-style scale and pointer."""
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width()/2, self.height()/2)
        radius = min(self.width(), self.height()) / 2 - 12
        p.setPen(QPen(theme_color("border"), 1.5))
        p.setBrush(theme_color("input"))
        p.drawEllipse(QPointF(0, 0), radius, radius)
        p.setPen(QPen(theme_color("muted"), 1))
        for step in range(24):
            angle = step * math.pi / 12
            inner = radius+4
            outer = radius + (9 if step % 3 == 0 else 6)
            p.drawLine(QPointF(math.cos(angle)*inner, math.sin(angle)*inner),
                       QPointF(math.cos(angle)*outer, math.sin(angle)*outer))
        angle = (self.value() / max(1, self.maximum()+1) * 2 * math.pi) + math.pi/2
        p.setPen(QPen(theme_color("accent"), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(math.cos(angle)*(radius-16), math.sin(angle)*(radius-16)),
                   QPointF(math.cos(angle)*(radius-5), math.sin(angle)*(radius-5)))
        p.setPen(Qt.NoPen)
        p.setBrush(theme_color("raised"))
        p.drawEllipse(QPointF(0, 0), 5, 5)
        p.end()


class PathEdit(QLineEdit):
    path_dropped = pyqtSignal()

    def __init__(self, kind, placeholder="", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setPlaceholderText(placeholder)
        self.setAcceptDrops(True)
        self.textChanged.connect(self.setToolTip)

    def _drop_path(self, event):
        urls = event.mimeData().urls()
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = Path(urls[0].toLocalFile())
        valid = (path.is_dir() if self.kind == "output" else
                 path.is_file() and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")
                 if self.kind == "image" else
                 path.is_dir() or path.is_file() and path.suffix.lower() in (".db3", ".mcap"))
        return str(path) if valid else None

    def dragEnterEvent(self, event):
        if self._drop_path(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = self._drop_path(event)
        if path:
            self.setText(path)
            self.setCursorPosition(0)
            event.acceptProposedAction()
            self.path_dropped.emit()


class CollapsibleSection(QFrame):
    def __init__(self, title, expanded=True, parent=None):
        super().__init__(parent)
        self.setObjectName("surface")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 8)
        layout.setSpacing(4)
        self.toggle = QToolButton()
        self.toggle.setObjectName("sectionToggle")
        self.toggle.setText(title)
        self.toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.toggle.setCheckable(True)
        self.toggle.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.body = QWidget()
        self.content = QVBoxLayout(self.body)
        self.content.setContentsMargins(6, 0, 6, 4)
        self.content.setSpacing(10)
        layout.addWidget(self.toggle)
        layout.addWidget(self.body)
        self.toggle.toggled.connect(self.set_expanded)
        self.set_expanded(expanded)

    def set_expanded(self, expanded):
        self.toggle.setChecked(expanded)
        self.toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self.body.setVisible(expanded)


class ResponsiveFields(QWidget):
    def __init__(self, fields, parent=None):
        super().__init__(parent)
        self._fields = fields
        self._cols = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        self._relayout(1)

    def _relayout(self, columns):
        self._cols = columns
        while self._grid.count():
            self._grid.takeAt(0)
        for i, field in enumerate(self._fields):
            field.layout().setDirection(QBoxLayout.TopToBottom if columns == 2 else QBoxLayout.LeftToRight)
            self._grid.addWidget(field, i // columns, i % columns)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1 if columns == 2 else 0)

    def resizeEvent(self, event):
        columns = 2 if self.width() >= 340 else 1
        if columns != self._cols:
            self._relayout(columns)
        super().resizeEvent(event)


class PreviewLabel(QLabel):
    """Draw a restrained calibration diagram for empty image views."""
    def paintEvent(self, event):
        if self.pixmap() is not None and not self.pixmap().isNull():
            return super().paintEvent(event)
        p = QPainter(self)
        p.fillRect(self.rect(), theme_color("input"))
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width()/2, self.height()/2 - 42
        p.setPen(QPen(theme_color("border"), 1))
        for offset in range(-100, 101, 25):
            p.drawLine(QPointF(cx-125, cy+offset/2), QPointF(cx+125, cy+offset/2))
        p.setPen(QPen(theme_color("accent"), 2))
        p.drawRoundedRect(QRectF(cx+28, cy-39, 76, 62), 6, 6)
        for x in (46, 84):
            for y in (-21, 6):
                p.drawEllipse(QPointF(cx+x, cy+y), 5, 5)
        p.drawEllipse(QRectF(cx-104, cy-16, 37, 30))
        p.drawLine(QPointF(cx-85, cy+14), QPointF(cx-85, cy+32))
        p.setPen(QPen(theme_color("muted"), 1, Qt.DashLine))
        p.drawLine(QPointF(cx-65, cy-4), QPointF(cx+28, cy-32))
        p.drawLine(QPointF(cx-65, cy+5), QPointF(cx+28, cy+20))
        p.setPen(theme_color("text"))
        font = p.font(); font.setPixelSize(16); font.setBold(True); p.setFont(font)
        p.drawText(QRectF(16, cy+68, self.width()-32, 32), Qt.AlignCenter, self.text().split("\n")[0])
        font.setPixelSize(12); font.setBold(False); p.setFont(font)
        p.setPen(theme_color("muted"))
        details = "\n".join(self.text().split("\n")[1:]) or "导入同一场景的图像与点云，运行标定后查看空间对齐效果"
        p.drawText(QRectF(32, cy+106, self.width()-64, 70), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, details)
        p.end()
