import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QElapsedTimer, Qt, QTimer
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QTextBrowser

from source_files import FENCE, FORMATS, parse_source

from .metrics import MetricsBar
from .source import CodeCard, ResultCard
from .theme import button, copier, label, layout, note, row


class SafeText(QTextBrowser):
    def __init__(self, text="", code=False):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        if code:
            self.setLineWrapMode(QTextBrowser.NoWrap)
            self.setStyleSheet(
                "background:#edf3f2;font:14px Consolas;padding:8px;border-radius:8px"
            )
        self.document().documentLayout().documentSizeChanged.connect(self.fit)
        self.setPlainText(text)
        self.fit()

    def loadResource(self, *args):
        return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        height = (
            int(self.document().size().height())
            + 6
            + 2 * self.frameWidth()
            + self.contentsMargins().top()
            + self.contentsMargins().bottom()
        )
        if self.horizontalScrollBar().maximum():
            height += 18
        if height != self.height():
            self.setFixedHeight(height)


def decode(info):
    if info.startswith("{"):
        try:
            return json.loads(info)
        except ValueError:
            pass
    status, *steps = info.split("\n")
    return {
        "time": status if re.fullmatch(r"\d\d:\d\d", status) else "",
        "stats": status,
        "agent": "Агент" in status,
        "steps": [("legacy", line) for line in steps],
    }


def infer_language(text):
    if "\n" not in text:
        return ""
    if re.match(
        r"^\s*(?:def \w+\(|from [\w.]+ import |import \w+|class \w+[:(]|print\()", text
    ):
        return "Python"
    if re.match(r"^\s*(?:const |let |function |var )", text):
        return "JavaScript"
    if re.match(r"^\s*(?:<!DOCTYPE html|<html)", text, re.IGNORECASE):
        return "HTML"
    if re.match(r"^\s*<\?xml", text):
        return "XML"
    if re.match(r'^\s*(?:\{\s*"|\[\s*\{)', text):
        return "JSON"
    if re.match(r"^\s*[.#]?[\w-]+\s*\{\s*[\w-]+:", text):
        return "CSS"
    if re.match(r"^\s*#include", text):
        return "C++"
    if re.match(r"^\s*(?:public class |package \w+;)", text):
        return "Java"
    return ""


class Message(QFrame):
    def __init__(self, role, text="", info="", open_url=None, retry=None):
        super().__init__()
        self.raw = text
        self.user = role == "user"
        self.open_url = open_url
        self.retry = retry
        self.setObjectName("user" if self.user else "paper")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.box = layout(self, pad=16, gap=4)
        self.heading = label("Вы" if self.user else "✦  Luma", 15, "#087565", 700)
        self.clock = label("", 12, "#526d69")
        self.details = note("")
        self.details.hide()
        self.more = button(
            "",
            lambda: self.details.setVisible(self.details.isHidden()),
            "ghost",
            "down",
            "Подробности",
        )
        row(
            self.box,
            self.heading,
            self.clock,
            None,
            self.more,
            copier(lambda: self.raw),
        )
        self.box.addWidget(self.details)
        self.log = QFrame()
        self.logbox = layout(self.log)
        self.log.hide()
        self.toggle = button(
            "",
            lambda: self.log.setVisible(self.log.isHidden()),
            "ghost",
            "down",
            "Журнал действий агента",
        )
        self.toggle.hide()
        self.box.addWidget(self.toggle)
        self.box.addWidget(self.log)
        self.status = note("Подготовка ответа…")
        self.box.addWidget(self.status)
        self.body = SafeText("" if info else text)
        self.box.addWidget(self.body)
        if info:
            self.finish(decode(info))
        elif not self.user:
            self.elapsed = QElapsedTimer()
            self.elapsed.start()
            self.ticker = QTimer(self)
            self.ticker.setInterval(1000)
            self.ticker.timeout.connect(self.tick)
            self.ticker.start()

    def show_usage(self, data):
        if not hasattr(self, "live"):
            self.live = MetricsBar()
            self.box.addWidget(self.live)
        self.live.update_live(data)
        self.live.show()

    def hide_usage(self):
        if hasattr(self, "live"):
            self.live.hide()

    def tick(self):
        text = self.status.text().split("   ·   ")[0]
        self.status.setText(f"{text}   ·   {self.elapsed.elapsed() // 1000} с")

    def append_token(self, text: str) -> None:
        cursor = QTextCursor(self.body.document())
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(text)
        self.raw += text
        self.status.setText("Генерация ответа…")

    def step(self, state, text):
        prefix, color = {
            "ok": ("Выполнено", "#166534"),
            "cancel": ("Отменено", "#92400e"),
            "error": ("Ошибка", "#b42318"),
            "legacy": ("История", "#526d69"),
        }[state]
        item = note(prefix + " · " + text)
        item.setStyleSheet("color:" + color)
        self.logbox.addWidget(item)
        self.toggle.setText(f"Действия агента · {self.logbox.count()}")
        self.toggle.show()
        if state != "ok":
            self.log.show()

    def finish(self, data: dict) -> None:
        self.heading.setText(
            ("Вы" if self.user else "✦  Luma")
            + ("  ·  Codex" if data.get("cloud") else "")
            + ("  ·  Агент" if data.get("agent") else "")
        )
        self.clock.setText(data.get("time", ""))
        if hasattr(self, "ticker"):
            self.ticker.stop()
        self.hide_usage()
        self.status.hide()
        self.details.setText(data.get("stats", ""))
        self.more.setVisible(not self.user and bool(self.details.text()))
        if not self.logbox.count():
            for state, text in data.get("steps", []):
                self.step(state, text)
        if self.user:
            source = parse_source(self.raw)
            if source:
                self.body.setPlainText(
                    self.raw.splitlines()[0] if "\n" in self.raw else source.name
                )
                self.body.fit()
                self.box.addWidget(
                    CodeCard(
                        source.code,
                        FORMATS[Path(source.name).suffix.lower()[1:]],
                        source.name,
                        source.location,
                    )
                )
            elif FENCE.search(self.raw):
                self.body.hide()
                start = 0
                for fence in FENCE.finditer(self.raw):
                    if self.raw[start : fence.start()].strip():
                        self.box.addWidget(SafeText(self.raw[start : fence.start()]))
                    self.box.addWidget(CodeCard(fence[2], fence[1]))
                    start = fence.end()
                if self.raw[start:].strip():
                    self.box.addWidget(SafeText(self.raw[start:]))
            elif language := infer_language(self.raw):
                self.body.hide()
                self.box.addWidget(CodeCard(self.raw, language))
            else:
                self.body.setPlainText(self.raw)
                self.body.fit()
            return
        if data.get("steps") and all(s == "ok" for s, _ in data["steps"]):
            self.toggle.setText(f"Выполнено действий · {len(data['steps'])}")
        self.body.hide()
        self.body.clear()
        chunks = FENCE.split(self.raw)
        if len(chunks) == 1 and (language := infer_language(self.raw)):
            self.box.addWidget(CodeCard(self.raw, language))
            chunks = []
        for i, value in enumerate(chunks):
            if i % 3 == 1:
                self.box.addWidget(CodeCard(chunks[i + 1], value))
            elif i % 3 == 2:
                continue
            elif value.strip():
                w = SafeText()
                w.document().setMarkdown(
                    value.strip(),
                    QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML,
                )
                w.fit()
                self.box.addWidget(w)
        if data.get("saved_file"):
            self.box.addWidget(ResultCard(data["saved_file"]))
        if data.get("error"):
            warning = QLabel()
            warning.setTextFormat(Qt.PlainText)
            warning.setText(data["error"])
            warning.setObjectName("alert")
            warning.setWordWrap(True)
            self.box.addWidget(warning)
            if data["error"].startswith("Нет текста ответа"):
                self.box.addWidget(
                    button(
                        "Настройки модели",
                        lambda: self.window().configure(),
                        "ghost",
                        "settings",
                    )
                )
            if data.get("cloud") and self.retry:
                self.box.addWidget(
                    button(
                        "Переключиться на Ollama",
                        lambda: self.window().switch_provider(0),
                        "ghost",
                    )
                )
            if self.retry:
                self.box.addWidget(
                    button("Вернуть запрос в поле ввода", self.retry, "ghost")
                )
        sources = data.get("sources", [])
        if sources:
            self.box.addWidget(
                label(f"Источники поиска · {len(sources)}", 14, "#087565", 600)
            )
        for i, (title, url) in enumerate(sources, 1):
            name = note(f"{i}. {title}\n{urlsplit(url).hostname}")
            name.setToolTip(url)
            row(
                self.box,
                name,
                None,
                copier(url),
                button(
                    "Открыть",
                    lambda checked=False, u=url: self.open_url(u),
                    "ghost",
                    tip=url,
                ),
            )

        if data.get("metrics"):
            self.metrics = MetricsBar(data["metrics"], self.details)
            self.box.addWidget(self.metrics)
