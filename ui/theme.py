from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

STYLE = """
QWidget{font:14px 'Segoe UI';color:#192f34}
QWidget#main,QDialog,QScrollArea,QWidget#page{background:#f8faf9;border:none}
QLabel,QTextBrowser{background:transparent;border:none}
QPushButton,QComboBox,QLineEdit,QAbstractSpinBox,QTextEdit,QPlainTextEdit,QTabBar::tab{
 background:white;border:1px solid #cfddda;border-radius:8px;padding:7px 10px}
QPushButton#ghost{background:transparent;border-color:transparent;color:#087565}
QPushButton:hover,QPushButton#ghost:hover,QTabBar::tab:selected{background:#e0f2eb;color:#07584e}
QPushButton:pressed,QPushButton#ghost:pressed{background:#bfe8db}
QPushButton#primary,QPushButton:checked{background:#087565;color:white;border-color:transparent;font-weight:600}
QPushButton#primary:hover{background:#086555}
QPushButton#primary:pressed{background:#064f44}
QPushButton#danger,QPushButton#stop{background:#b42318;color:white;border-color:transparent}
QPushButton#danger:hover,QPushButton#stop:hover{background:#901e16}
QPushButton:disabled,QPushButton#primary:disabled{background:#e3ebe8;color:#607571}
QFrame#side,QListWidget{background:#142d32;color:white;border:none}
QFrame#side > QPushButton{background:transparent;color:#e2f5ee;border:1px solid transparent;text-align:left;padding:9px}
QFrame#side > QPushButton:hover,QListWidget::item:hover{background:#23444a}
QFrame#side > QPushButton#new{background:#99efd2;color:#103b36;font-weight:600}
QFrame#side > QPushButton#new:hover{background:#bdf9e5}
QFrame#side > QLineEdit{background:#234248;color:white;border-color:#426168;placeholder-text-color:#c2d6d3}
QListWidget::item{padding:8px;border-radius:8px}
QListWidget::item:selected{background:#305856;color:white}
QFrame#paper,QPushButton#task,QFrame#compose,QTabWidget::pane{background:white;border:1px solid #dce5e3;border-radius:14px}
QPushButton#task:hover{background:#effaf5;border-color:#69ad9e}
QPushButton#task:pressed{background:#d1eee5}
QFrame#user{background:#e2f4ed;border-radius:14px}
QFrame#compose[active=true]{border-color:#087565}
QTextEdit#input{border:none;font-size:16px;padding:4px}
QTextBrowser{font-size:16px;padding:0;background:transparent;border:none}
QPushButton#danger:disabled{background:#e3ebe8;color:#607571}
QLabel#alert{color:#942718;background:#fdecec;padding:10px;border-radius:8px}
QLabel#toast{color:white;background:#14584e;border-radius:9px;padding:9px 16px}
QScrollBar:vertical{width:11px;background:transparent}
QScrollBar:horizontal{height:11px;background:transparent}
QScrollBar::handle{background:#829c97;border-radius:5px;min-height:24px;min-width:24px}
QScrollBar::handle:hover{background:#526d69}
QScrollBar::add-line,QScrollBar::sub-line{width:0;height:0}
QScrollBar::add-page,QScrollBar::sub-page{background:transparent}
QPushButton:focus,QPushButton#ghost:focus,QPushButton#task:focus,QLineEdit:focus,QComboBox:focus,QTextEdit:focus,QAbstractSpinBox:focus{border-color:#087565}
QFrame#side > QPushButton:focus,QFrame#side > QLineEdit:focus,QPushButton#primary:focus,QPushButton#danger:focus{border-color:#73c2ff}
QListWidget#programs{background:white;color:#192f34;border:1px solid #dce5e3;border-radius:10px;padding:3px}
QListWidget#programs::item{padding:6px 10px}
QListWidget#programs::item:hover{background:#eff7f4}
QListWidget#programs::item:selected{background:#d9f3ea;color:#07584e}
QFrame#switch{background:#edf3f1;border-radius:10px}
QFrame#switch QPushButton{padding:5px 10px;background:transparent;border:1px solid transparent;color:#526d69}
QFrame#switch QPushButton:hover{background:#dcebe6}
QFrame#switch QPushButton:checked{background:white;color:#07584e;border-color:#c6ddd5;font-weight:600}
QFrame#switch QPushButton#agent:checked{background:#99efd2;color:#103b36;border-color:#76d4b6}
QFrame#switch QPushButton:focus{border-color:#087565}
QFrame#compose QPushButton#primary,QFrame#compose QPushButton#stop{border-radius:20px;padding:0}
QMenu{background:white;padding:6px} QMenu::item{padding:8px 16px} QMenu::item:selected{background:#eaf5f1}
QToolTip{background:#142d32;color:white;padding:5px}
"""
paths = {
    "pulse": "M2 12h5l3-9 4 18 3-9h5",
    "save": "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
    "expand": "M4 10V4h6M14 4h6v6M20 14v6h-6M10 20H4v-6",
    "refresh": "M20 10a8 8 0 1 0 0 5M20 4v6h-6",
    "star": "M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z",
    "plus": "M12 4v16M4 12h16",
    "send": "M12 20V4m-7 7 7-7 7 7",
    "copy": "M9 9h11v12H9zM5 15H3V3h11v2",
    "panel": "M3 4h18v16H3zM9 4v16",
    "more": "M4 12h1m6 0h1m6 0h1",
    "tools": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "settings": "M3 7h5m4 0h9M8 5h4v4H8zM3 17h10m4 0h4m-8-2h4v4h-4z",
    "book": "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
    "calc": "M4 2h16v20H4zM8 6h8M8 11h1m6 0h1M8 16h1m6 0h1",
    "doc": "M5 2h9l5 5v15H5zM14 2v6h5M9 12h6m-6 4h4",
    "down": "M6 9l6 6 6-6",
    "stop": "M6 6h12v12H6z",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
}


def icon(key, color="#087565"):
    svg = f'<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="{paths[key]}" stroke="{color}" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    return QIcon(pix)


def layout(widget=None, horizontal=False, pad=0, gap=8):
    box = (QHBoxLayout if horizontal else QVBoxLayout)(widget)
    box.setContentsMargins(*[pad] * 4)
    box.setSpacing(gap)
    return box


def label(text, size=14, color="#192f34", weight=400):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setStyleSheet(f"font-size:{size}px;color:{color};font-weight:{weight}")
    return w


def note(text):
    w = label(text, 13, "#526d69")
    w.setWordWrap(True)
    w.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return w


def button(text, action, name="", key="", tip="", color="#087565"):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setDefault(False)
    b.setObjectName(name)
    if key:
        b.setIcon(icon(key, color))
        b.setIconSize(QSize(18, 18))
    if action:
        b.clicked.connect(action)
    b.setAccessibleName(tip or text)
    b.setToolTip(tip or text)
    b.setCursor(Qt.PointingHandCursor)
    return b


def row(box, *widgets):
    r = layout(None, True)
    box.addLayout(r)
    for w in widgets:
        if w is None:
            r.addStretch()
        else:
            r.addWidget(w)
    return r


def scroll():
    s = QScrollArea()
    s.setWidgetResizable(True)
    w = QWidget()
    w.setObjectName("page")
    s.setWidget(w)
    return s, layout(w, gap=12)


def restyle(w):
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


class Dialog(QDialog):
    def __init__(self, parent, title, action, width=610, height=540, danger=False):
        super().__init__(parent)
        self.setWindowTitle("Luma · " + title)
        self.setSizeGripEnabled(True)
        outer = layout(self, pad=20, gap=12)
        outer.addWidget(label(title, 22, "#163b38", 700))
        area, self.box = scroll()
        outer.addWidget(area, 1)
        self.cancel = button("Отмена", self.reject)
        self.ok = button(action, self.apply, "danger" if danger else "primary")
        self.footer = row(outer, None, self.cancel, self.ok)
        self.cancel.setFocus()
        size = self.screen().availableGeometry().size()
        self.resize(min(width, size.width() - 32), min(height, size.height() - 64))

    def showEvent(self, event):
        super().showEvent(event)
        self.setTabOrder(self.cancel, self.ok)
        self.cancel.setFocus()

    def apply(self):
        self.accept()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)


def confirm(parent, title, text, action, danger=False):
    d = Dialog(parent, title, action, 480, 240, danger)
    d.box.addWidget(note(text))
    d.box.addStretch()
    result = d.exec()
    d.deleteLater()
    return bool(result)


def copy(text, b):
    QApplication.clipboard().setText(text)
    original = b.toolTip()
    b.setToolTip("Скопировано")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QToolTip

    QToolTip.showText(b.mapToGlobal(b.rect().topLeft()), "Скопировано", b)
    QTimer.singleShot(1500, b, lambda: b.setToolTip(original))


def copier(text):
    b = button("", None, "ghost", "copy", "Копировать")
    b.clicked.connect(lambda: copy(text() if callable(text) else text, b))
    return b
