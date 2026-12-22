"""Animated sidebar logo and selected inference provider."""

from math import cos, sin
from time import monotonic
from typing import ClassVar

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QRadialGradient
from PySide6.QtWidgets import QWidget


class Brand(QWidget):
    states: ClassVar[dict[str,str]] = {
        "idle": "Ожидание",
        "thinking": "Генерация ответа",
        "action": "Действие агента",
        "error": "Ошибка",
    }

    def __init__(self):
        super().__init__()
        self.setFixedHeight(46)
        self.state = "idle"
        self.since = monotonic()
        self.glow_until = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        self.provider(False, False, True)

    def provider(self, cloud, ready, checking):
        self.name = "Codex" if cloud else "Ollama"
        self.dot = (
            "#8ad7ff"
            if cloud
            else "#9cb4ba"
            if checking
            else "#65e8ae"
            if ready
            else "#ffb36b"
        )
        self.status = (
            "Облачная модель · доступ проверяется при запросе"
            if cloud
            else "Проверка подключения"
            if checking
            else "Модель доступна"
            if ready
            else "Локальная модель недоступна"
        )
        self.describe()
        self.update()

    def describe(self):
        text = f"Luma · {self.states[self.state]} · {self.name} · {self.status}"
        self.setAccessibleName(text)
        self.setToolTip(text)

    def set_state(self, state):
        if self.state == state:
            return
        self.since = monotonic()
        if state == "action":
            self.glow_until = self.since + 0.55
        elif state == "error":
            self.glow_until = 0
        self.state = state
        self.describe()
        self.tick()

    def showEvent(self, event):
        super().showEvent(event)
        self.tick()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def tick(self):
        self.timer.stop()
        if not self.isVisible():
            return
        now = monotonic()
        self.update()
        if self.state == "error":
            return
        # Sleep between blinks instead of running a continuous idle animation.
        wait = 3.8 - (now - self.since) % 4
        if self.state == "idle" and now >= self.glow_until and wait > 0:
            self.timer.start(max(1, round(wait * 1000)))
        else:
            self.timer.start(30)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        compact = self.width() < 190
        now = monotonic()
        t = now - self.since
        size = 42 if compact else 48
        p.save()
        p.translate(-3, 23 - size / 2)
        p.scale(size / 100, size / 100)
        p.setPen(Qt.NoPen)
        glow = self.state == "action" or now < self.glow_until
        if glow:
            halo = QRadialGradient(50, 53, 52)
            halo.setColorAt(0.55, QColor(75, 255, 194, int(128 + 55 * cos(now * 5))))
            halo.setColorAt(1, QColor(75, 255, 194, 0))
            p.setBrush(halo)
            p.drawEllipse(QRectF(-2, 1, 104, 104))
        face = QPainterPath()
        face.moveTo(14, 23)
        face.lineTo(38, 32)
        face.quadTo(50, 29, 62, 32)
        face.lineTo(86, 23)
        face.lineTo(86, 55)
        face.quadTo(86, 82, 50, 82)
        face.quadTo(14, 82, 14, 55)
        face.closeSubpath()
        p.fillPath(face, QColor("#d4ffed" if glow else "#a1f4d8"))
        p.setBrush(QColor("#10383c"))
        p.drawRoundedRect(QRectF(23, 41, 54, 28), 14, 14)
        dx = 5 * sin(3.5 * t) if self.state == "thinking" else 0
        h = 14
        if self.state == "idle":
            h = min(14, 3 + 110 * abs(t % 4 - 3.9))
        p.setBrush(QColor("#ff9945" if self.state == "error" else "#eafff8"))
        for x in (34, 58):
            p.drawRoundedRect(QRectF(x + dx, 55 - h / 2, 8, h), 4, 4)
        p.restore()
        font = p.font()
        font.setPixelSize(21 if compact else 24)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("#99efd2"))
        p.drawText(QRectF(size + 1, 0, 74, 46), Qt.AlignVCenter | Qt.AlignLeft, "Luma")
        width = 68 if compact else 78
        left = self.width() - width
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#23454a"))
        p.drawRoundedRect(QRectF(left, 10, width, 26), 13, 13)
        p.setBrush(QColor(self.dot))
        p.drawEllipse(QRectF(left + 8, 19.5, 7, 7))
        font.setPixelSize(12 if compact else 13)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor("#d5f5ee"))
        p.drawText(QRectF(left + 19, 10, width - 23, 26), Qt.AlignCenter, self.name)
        p.end()
