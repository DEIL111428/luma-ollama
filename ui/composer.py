from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QTextEdit

from .theme import Dialog, button, icon, layout, note, restyle, row


class SourceEdit(QTextEdit):
    def clear(self):
        self._source = (None, None)
        super().clear()

    def source_text(self):
        # Qt normalizes CRLF and NBSP in toPlainText(). Keep the original paste while unchanged.
        raw = (
            self.document().toRawText().replace("\u2029", "\n").replace("\u2028", "\n")
        )
        shown, original = getattr(self, "_source", (None, None))
        return original if shown == raw else raw

    def setPlainText(self, text):
        super().setPlainText(text)
        self._source = (
            self.document().toRawText().replace("\u2029", "\n").replace("\u2028", "\n"),
            text,
        )

    def insertFromMimeData(self, source):
        cursor = self.textCursor()
        at_end = cursor.atEnd() and not cursor.hasSelection()
        previous = self.source_text() if at_end else ""
        super().insertFromMimeData(source)
        if at_end and source.hasText():
            expected = previous + source.text()
            raw = (
                self.document()
                .toRawText()
                .replace("\u2029", "\n")
                .replace("\u2028", "\n")
            )
            if expected.replace("\r\n", "\n").replace("\r", "\n") == raw:
                self._source = (raw, expected)


class Input(SourceEdit):
    send = Signal()
    composing = False

    def inputMethodEvent(self, event):
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if (
            event.key() in (Qt.Key_Return, Qt.Key_Enter)
            and not event.modifiers()
            and not self.composing
        ):
            if not event.isAutoRepeat():
                self.send.emit()
            return
        super().keyPressEvent(event)

    def highlight(self):
        w = self.parentWidget()
        w.setProperty("active", self.hasFocus())
        restyle(w)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.highlight()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.highlight()


class Composer(QFrame):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("compose")
        box = layout(self, pad=12)
        self.input = Input()
        self.input.setObjectName("input")
        self.input.setAcceptRichText(False)
        self.input.setTabChangesFocus(True)
        self.input.setPlaceholderText("Напишите сообщение…")
        self.input.send.connect(win.submit)
        self.top = row(box, self.input)
        self.top.setStretch(0, 1)
        self.permissions = note(
            "Без подтверждения доступны вычисления, время, список и чтение документов notes. Для записи, веб-поиска, открытия сайтов и документов, запуска программ и управления окнами нужно разовое разрешение. До 4 действий. В режиме Codex передача запроса и содержимого документов в облако требует отдельного подтверждения."
        )
        self.permissions.hide()
        box.addWidget(self.permissions)
        self.tools = button("Инструменты", win.tools, "ghost", "plus")
        self.chat = button("Чат", None)
        self.agent = button("✦ Агент", None)
        self.group = QButtonGroup(self)
        for b in (self.chat, self.agent):
            b.setCheckable(True)
            self.group.addButton(b)
        self.chat.setChecked(True)
        self.agent.setAccessibleDescription(self.permissions.text())
        self.help = button(
            "",
            lambda: self.permissions.setVisible(self.permissions.isHidden()),
            "ghost",
            "down",
            "Полномочия агента",
        )
        self.agent.toggled.connect(self.mode)
        self.mode(False)
        self.go = button("", win.action, "primary")
        self.go.setFixedSize(40, 40)
        self.agent.setObjectName("agent")
        self.switch = QFrame()
        self.switch.setObjectName("switch")
        segment = layout(self.switch, True, pad=3, gap=2)
        segment.addWidget(self.chat)
        segment.addWidget(self.agent)
        self.top.addWidget(self.switch, 0, Qt.AlignTop)
        self.lower = row(box, self.tools, None, self.help, self.go)
        self.compact = False
        self.input.document().documentLayout().documentSizeChanged.connect(self.adjust)
        self.input.textChanged.connect(self.adjust)
        self.state()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 550
        if compact != self.compact:
            self.compact = compact
            if compact:
                self.lower.insertWidget(2, self.switch)
            else:
                self.top.addWidget(self.switch, 0, Qt.AlignTop)
        self.tools.setText("Инструменты" if self.width() > 485 else "")

    def mode(self, agent):
        self.help.setVisible(agent)
        self.permissions.hide()

    def adjust(self):
        h = int(self.input.document().size().height()) + 14
        self.input.setFixedHeight(
            max(52, min(168 if self.win.height() > 620 else 92, h))
        )
        self.go.setEnabled(self.win.busy or bool(self.input.toPlainText().strip()))

    def state(self):
        busy = self.win.busy
        self.go.setObjectName("stop" if busy else "primary")
        self.go.setIcon(icon("stop" if busy else "send", "white"))
        tip = "Остановить генерацию" if busy else "Отправить сообщение"
        self.go.setToolTip(tip)
        self.go.setAccessibleName(tip)
        self.go.setText("")
        restyle(self.go)
        self.adjust()
        for b in (self.tools, self.chat, self.agent):
            b.setEnabled(not busy)


def insert_prompt(win, text, agent):
    current = win.input.source_text()
    if current:
        d = Dialog(win, "Сохранить черновик?", "Вставить в конец", 550, 300)
        d.box.addWidget(note(text))
        d.footer.insertWidget(0, button("Заменить", lambda: d.done(2)))
        result = d.exec()
        d.deleteLater()
        if not result:
            return
        if result == 1:
            text = current + "\n" + text
    changed = agent and not win.agent.isChecked()
    (win.agent if agent else win.composer.chat).setChecked(True)
    win.input.setPlainText(text)
    win.input.moveCursor(win.input.textCursor().MoveOperation.End)
    win.input.setFocus()
    win.toast("Включён режим агента" if changed else "Запрос вставлен")
