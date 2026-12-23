# @author Alexey Ivanov
"""Shared dark-mode Qt stylesheet for PlotterSlicer."""

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #20232A;
    color: #E6E9EF;
    font-size: 12px;
}
QTabBar {
    background-color: #181B21;
    border-bottom: 1px solid #323844;
}
QTabBar::tab {
    background-color: #20232A;
    color: #9AA4B2;
    padding: 8px 22px;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    margin-right: 2px;
    font-weight: bold;
}
QTabBar::tab:selected {
    background-color: #2D3542;
    color: #FFFFFF;
    border-bottom: 2px solid #2D8CE0;
}
QGroupBox {
    border: 1px solid #353B47;
    border-radius: 5px;
    margin-top: 10px;
    padding-top: 8px;
    font-weight: bold;
    color: #9CC2E5;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
}
QPushButton {
    background-color: #2F3542;
    border: 1px solid #454E5E;
    border-radius: 4px;
    padding: 5px 10px;
}
QPushButton:hover {
    background-color: #3C4454;
}
QPushButton:disabled {
    background-color: #252932;
    color: #6B7280;
}
QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QPlainTextEdit {
    background-color: #16191F;
    border: 1px solid #3A404D;
    border-radius: 3px;
    padding: 3px;
}
QToolBar {
    background-color: #181B21;
    border-bottom: 1px solid #323844;
    spacing: 6px;
    padding: 4px;
}
QProgressBar {
    border: 1px solid #3A404D;
    border-radius: 3px;
    text-align: center;
    background-color: #16191F;
}
QProgressBar::chunk {
    background-color: #2D8CE0;
}
"""
