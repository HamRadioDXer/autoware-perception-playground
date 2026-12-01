"""Shared Qt theme matching fourwd_mapping_gui magenta teaching style."""

BG_WINDOW = "#f0f0f0"
BG_PANEL = "#ffffff"
BG_SIDEBAR = "#fafafa"
BG_INPUT = "#ffffff"
BG_LOG = "#fafafa"
BG_METRIC = "#fce4ec"
ACCENT = "#c2185b"
ACCENT_HOV = "#ad1457"
ACCENT_LT = "#f48fb1"
ACCENT_PALE = "#fce4ec"
SUCCESS = "#2e7d32"
WARNING = "#ef6c00"
ERROR = "#c62828"
TEXT_MAIN = "#212121"
TEXT_DIM = "#616161"
TEXT_MUTED = "#9e9e9e"
TEXT_TELEM = "#424242"
BORDER = "#e0e0e0"
BORDER_FOCUS = "#c2185b"
FONT_UI = '"Segoe UI", "Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", sans-serif'
FONT_MONO = '"Consolas", "Cascadia Code", "JetBrains Mono", monospace'

GLOBAL_STYLE = f"""
QMainWindow {{
    background-color: {BG_WINDOW};
    color: {TEXT_MAIN};
    font-family: {FONT_UI};
    font-size: 13px;
}}
QWidget {{
    background-color: transparent;
    color: {TEXT_MAIN};
    font-family: {FONT_UI};
    font-size: 13px;
}}
#sidebar {{
    background-color: {BG_SIDEBAR};
    border-right: 1px solid {BORDER};
}}
#rightPanel {{
    background-color: {BG_WINDOW};
}}
QTabWidget::pane {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-top: none;
}}
QTabBar::tab {{
    background-color: {BG_SIDEBAR};
    color: {TEXT_DIM};
    padding: 8px 14px;
    border: 1px solid {BORDER};
    border-bottom: none;
    min-width: 64px;
}}
QTabBar::tab:selected {{
    background-color: {BG_PANEL};
    color: {ACCENT};
    border-bottom: 2px solid {ACCENT};
    font-weight: bold;
}}
QGroupBox {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 4px;
    margin-top: 14px;
    padding: 10px 8px 8px 8px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: {TEXT_DIM};
    font-size: 12px;
    font-weight: bold;
}}
QPushButton {{
    background-color: {BG_PANEL};
    color: {TEXT_MAIN};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 7px 16px;
}}
QPushButton[cls="primary"] {{
    background-color: {ACCENT};
    color: #ffffff;
    border: none;
    font-weight: bold;
}}
QPushButton[cls="primary"]:hover {{ background-color: {ACCENT_HOV}; }}
QPushButton[cls="danger"] {{
    color: {ERROR};
    border: 1px solid {ERROR};
}}
QPushButton[cls="secondary"] {{
    color: {ACCENT};
    border: 1px solid {ACCENT_LT};
}}
QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox {{
    background-color: {BG_INPUT};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 5px 8px;
}}
QTextEdit {{
    background-color: {BG_LOG};
    color: {TEXT_TELEM};
    border: 1px solid {BORDER};
    font-family: {FONT_MONO};
    font-size: 12px;
}}
QProgressBar::chunk {{ background-color: {ACCENT}; }}
QListWidget {{
    background: {BG_PANEL};
    border: 1px solid {BORDER};
}}
QStatusBar {{
    background-color: {BG_PANEL};
    color: {TEXT_DIM};
    border-top: 1px solid {BORDER};
}}
"""
