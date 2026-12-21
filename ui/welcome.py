from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

from .theme import label, layout


class Landscape(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(184)
        box = layout(self, pad=16, gap=5)
        box.addWidget(
            label("L U M A     /     Л О К А Л Ь Н Ы Й   И И", 11, "#16665d", 700)
        )
        box.addWidget(label("Чем могу помочь?", 29, "#113e3d", 700))
        box.addWidget(label("Задайте вопрос или выберите задачу.", 14, "#325c59"))
        box.addStretch()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 20, 20)
        p.setClipPath(clip)
        w, h = self.width(), self.height()
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0, QColor("#e3f6eb"))
        grad.setColorAt(1, QColor("#99d5c6"))
        p.fillRect(self.rect(), grad)
        p.scale(1, h / 184)
        h = 184
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffedbd"))
        p.drawEllipse(QPointF(w * 0.79, 73), 39, 39)
        for color, points in [
            (
                "#83c6b6",
                [
                    (0, 180),
                    (0.43, 150),
                    (0.53, 116),
                    (0.6, 126),
                    (0.72, 72),
                    (0.78, 98),
                    (0.89, 50),
                    (1, 88),
                ],
            ),
            (
                "#4fa593",
                [
                    (0, 181),
                    (0.39, 153),
                    (0.53, 138),
                    (0.65, 101),
                    (0.78, 128),
                    (0.94, 67),
                    (1, 50),
                ],
            ),
            (
                "#207c72",
                [
                    (0, 185),
                    (0.38, 174),
                    (0.5, 150),
                    (0.59, 144),
                    (0.69, 118),
                    (0.81, 136),
                    (0.94, 98),
                    (1, 90),
                ],
            ),
            (
                "#10574f",
                [(0, 185), (0.52, 184), (0.68, 158), (0.8, 151), (0.91, 127), (1, 105)],
            ),
        ]:
            path = QPainterPath()
            path.moveTo(0, h)
            for x, y in points:
                path.lineTo(x * w, y)
            path.lineTo(w, h)
            p.fillPath(path, QColor(color))
        p.end()
