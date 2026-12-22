"""Luma desktop shell. All widget and SQLite access stays on the GUI thread."""

import datetime as dt
import json
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

import engine as e
from source_files import parse_source
from ui.approval import Approval
from ui.composer import Composer, insert_prompt
from ui.message import Message
from ui.performance import Performance
from ui.programs import Inventory
from ui.settings import Settings
from ui.sidebar import Sidebar
from ui.source import save_dialog
from ui.theme import STYLE, button, icon, label, layout, note, row, scroll
from ui.tools_panel import ToolsPanel
from ui.welcome import Landscape


class Window(QWidget):
    modelsChanged = Signal()
    checked = Signal(object)
    received = Signal(str, object)
    approval = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName("main")
        self.setWindowTitle("Luma — локальный ИИ")
        self.setMinimumSize(620, 420)
        size = self.screen().availableGeometry().size()
        self.resize(min(1150, size.width() - 32), min(780, size.height() - 60))
        self.db = e.database()
        self.inventory = Inventory(self, e.HOME)
        record = self.db.execute("SELECT data FROM config WHERE id=1").fetchone()
        self.cfg = e.DEFAULT | (json.loads(record[0]) if record else {})
        self.chat = None
        self.drafts = {}
        self.available = []
        self.busy = self.checking = self.online = self.closing = False
        self.checked.connect(self.on_check)
        self.received.connect(self.receive)
        self.approval.connect(self.confirm)
        self.flush_timer = QTimer(self)
        self.flush_timer.setInterval(55)
        self.flush_timer.timeout.connect(self.flush)
        root = layout(self, True, gap=0)
        self.side = Sidebar(self)
        root.addWidget(self.side)
        column = layout(None, pad=16, gap=12)
        root.addLayout(column, 1)
        self.title = label("", 18, "#192f34", 600)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.badge = button("", self.configure, "ghost", "down", "Настройки модели")
        self.panel = button("", self.toggle, "ghost", "panel", "Боковая панель")
        self.usage = None
        self.monitor = None
        self.performance_button = button(
            "", self.performance, "ghost", "pulse", "Производительность (Ctrl+Shift+P)"
        )
        self.provider = QComboBox()
        self.provider.addItems(["Ollama", "Codex"])
        self.provider.setAccessibleName("Источник модели")
        self.provider.setToolTip(
            "Ollama — локально. Codex — через интернет с подтверждением отправки."
        )
        self.provider.setCurrentIndex(int(self.cloud()))
        self.provider.activated.connect(self.switch_provider)
        top = row(
            column,
            self.panel,
            self.title,
            self.performance_button,
            self.provider,
            self.badge,
        )
        top.setStretch(1, 1)
        content = QWidget()
        content.setMaximumWidth(948)
        content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        wrap = row(column, None, content, None)
        wrap.setStretch(1, 100)
        column.setStretch(1, 1)
        box = layout(content, gap=8)
        self.stack = QStackedWidget()
        box.addWidget(self.stack, 1)
        home, hero = scroll()
        self.stack.addWidget(home)
        hero.addStretch()
        self.art = Landscape()
        hero.addWidget(self.art)
        self.cards = layout(None, True, gap=12)
        hero.addLayout(self.cards)
        for key, title, desc, action in [
            (
                "book",
                "Объяснить тему",
                "Разобраться в сложном вопросе",
                lambda: insert_prompt(self, "Объясни простыми словами: ", False),
            ),
            (
                "calc",
                "Посчитать",
                "Вычисления и расчёты",
                lambda: insert_prompt(self, "Вычисли: ", True),
            ),
            ("doc", "Изучить документ", "Найти главное в файле", self.tools),
        ]:
            card = button("", action, "task", tip=title)
            card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            inner = layout(card, pad=16)
            symbol = label("")
            symbol.setPixmap(icon(key).pixmap(22, 22))
            inner.addWidget(symbol)
            inner.addWidget(label(title, 15, "#192f34", 600))
            inner.addWidget(note(desc))
            inner.addStretch()
            for child in card.findChildren(QWidget):
                child.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.cards.addWidget(card, 1)
        row(hero, None, button("Все возможности", self.tools, "ghost", "tools"), None)
        hero.addStretch()
        self.scroll, self.threadbox = scroll()
        self.stack.addWidget(self.scroll)
        self.latest = button("К последнему сообщению", self.bottom, "ghost", "down")
        self.latest.hide()
        row(box, None, self.latest, None)
        self.bar = self.scroll.verticalScrollBar()
        self.follow = True
        self.bar.valueChanged.connect(self.scrolled)
        self.bar.rangeChanged.connect(self.range_changed)
        self.composer = Composer(self)
        box.addWidget(self.composer)
        self.agent = self.composer.agent
        self.input = self.composer.input
        self.notification = label("")
        self.notification.setObjectName("toast")
        self.notification.setStyleSheet("")
        self.notification.hide()
        self.notification.setParent(self)
        self.notification.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.notification.hide)
        for keys, action in [
            ("Ctrl+N", self.reset),
            ("Ctrl+F", self.search),
            ("Ctrl+L", self.input.setFocus),
            ("Ctrl+,", self.configure),
            ("Ctrl+Shift+P", self.performance),
            ("Esc", self.stop),
        ]:
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(action)
        self.compact = None
        self.reset()
        self.check()

    def toast(self, text):
        w = self.notification
        w.setText(text)
        w.adjustSize()
        w.move((self.width() - w.width()) // 2, 12)
        w.show()
        w.raise_()
        self.timeout.start(2200)

    def set_title(self, title):
        self.title.setToolTip(title)
        self.elide()
        QTimer.singleShot(0, self, self.elide)

    def elide(self):
        self.title.setText(
            self.title.fontMetrics().elidedText(
                self.title.toolTip(), Qt.ElideRight, max(0, self.title.width() - 4)
            )
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 850
        if compact != self.compact:
            self.side.setVisible(not compact)
            self.compact = compact
        self.adapt()

    def adapt(self):
        self.side.setFixedWidth(
            256 if self.width() >= 1200 else 232 if self.width() >= 1000 else 196
        )
        width = self.width() - (0 if self.side.isHidden() else self.side.width())
        self.art.setFixedHeight(max(128, min(184, int(self.height() * 0.24))))
        self.cards.setDirection(
            self.cards.Direction.TopToBottom
            if width < 636
            else self.cards.Direction.LeftToRight
        )
        self.composer.adjust()
        QTimer.singleShot(0, self, self.elide)

    def toggle(self):
        self.side.setVisible(self.side.isHidden())
        self.adapt()
        self.side.reload()

    def search(self):
        if self.busy:
            return
        if self.side.isHidden():
            self.toggle()
        self.side.search.setFocus()
        self.side.search.selectAll()

    def check(self):
        if self.checking or self.closing:
            return
        self.checking = True
        self.status()

        def run():
            try:
                models = e.models()
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                models = None
            self.checked.emit(models)

        threading.Thread(target=run, daemon=True).start()

    def on_check(self, models):
        self.checking = False
        self.online = models is not None
        if self.online:
            self.available = models
        self.status()

    def cloud(self):
        return self.cfg.get("provider") == "codex"

    def switch_provider(self, index):
        if self.busy or index == int(self.cloud()):
            self.provider.setCurrentIndex(int(self.cloud()))
            return
        if self.monitor:
            self.monitor.close()
        self.usage = None
        self.side.brand.set_state("idle")
        self.provider.setCurrentIndex(index)
        self.cfg["provider"] = "codex" if index else "ollama"
        self.persist_config()
        self.status()
        if not index:
            self.check()
        self.toast(
            "Codex · отправка только с подтверждением"
            if index
            else "Ollama · локальная модель"
        )

    def persist_config(self):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO config VALUES(1,?)", (json.dumps(self.cfg),)
            )

    def status(self):
        model = self.cfg["model"]
        ok = self.online and model in self.available
        state = (
            "Проверяем Ollama…"
            if self.checking
            else "Ollama недоступна"
            if not self.online
            else "Ollama подключена"
            if ok
            else "Модель не установлена"
        )
        cloud = self.cloud()
        self.setWindowTitle("Luma — Codex · облако" if cloud else "Luma — локальный ИИ")
        self.input.setPlaceholderText(
            "Сообщение для Codex · облако…" if cloud else "Напишите сообщение…"
        )
        if cloud:
            model = "GPT-6 Luna"
            state = "Codex · облако"
        self.side.brand.provider(cloud, ok, self.checking)
        self.side.server.setText("●  " + state)
        self.side.server.setWordWrap(True)
        self.side.server.setStyleSheet(
            "font-size:13px;color:"
            + ("#abdafa" if cloud else "#99efd2" if ok else "#ffd194")
        )
        self.side.retry.setVisible(not cloud and not ok and not self.checking)
        self.badge.setText(
            self.badge.fontMetrics().elidedText(model, Qt.ElideRight, 168)
        )
        self.badge.setToolTip(f"{model} · {self.cfg['num_ctx']} токенов · {state}")
        if cloud:
            self.badge.setToolTip(
                "Codex · GPT-6 Luna · Вход ChatGPT проверяется при запросе"
            )
        self.modelsChanged.emit()

    def performance(self):
        if self.monitor is None:
            self.monitor = Performance(self)
            self.monitor.finished.connect(self.monitor_closed)
        self.monitor.show()
        self.monitor.raise_()
        self.monitor.activateWindow()

    def monitor_closed(self):
        self.monitor.deleteLater()
        self.monitor = None

    def configure(self):
        if self.busy:
            return
        self.check()
        d = Settings(self)
        if d.exec():
            if self.monitor:
                self.monitor.close()
            self.usage = None
            self.cfg = d.value
            self.persist_config()
            self.status()
            self.toast("Настройки сохранены")
        d.deleteLater()

    def tools(self):
        if self.busy:
            return
        d = ToolsPanel(self)
        if d.exec():
            insert_prompt(self, d.value, True)
        d.deleteLater()

    def reset(self):
        self.open_chat(None)

    def open_chat(self, cid: int | None) -> None:
        if self.busy:
            return
        self.side.brand.set_state("idle")
        if cid and self.compact and not self.side.isHidden():
            self.toggle()
        self.drafts[self.chat] = self.input.source_text()
        self.chat = cid
        self.history = []
        self.composer.chat.setChecked(True)
        self.input.setPlainText(self.drafts.get(cid, ""))
        self.input.setFocus()
        self.set_title(
            self.db.execute("SELECT title FROM chats WHERE id=?", (cid,)).fetchone()[0]
            if cid
            else "Новый диалог"
        )
        panel = QWidget()
        panel.setObjectName("page")
        self.threadbox = layout(panel, gap=12)
        self.threadbox.addStretch()
        self.scroll.setWidget(panel)
        self.stack.setCurrentIndex(int(bool(cid)))
        if cid:
            self.older = list(
                self.db.execute(
                    "SELECT role,text,info FROM messages WHERE chat=? ORDER BY rowid",
                    (cid,),
                )
            )
            self.history = [
                {"role": role, "content": text} for role, text, _ in self.older
            ]
            self.more = button("Загрузить предыдущие сообщения", self.previous, "ghost")
            self.threadbox.insertWidget(0, self.more)
            self.previous()
        self.side.reload()
        self.bottom()

    def previous(self):
        # Keep the engine context independent of which widgets have been built.
        anchor = self.threadbox.itemAt(1).widget()
        old_y = anchor.y() if anchor else 0
        for role, text, info in reversed(self.older[-24:]):
            self.add(Message(role, text, info, self.open_url), 1)
        del self.older[-24:]
        self.more.setVisible(bool(self.older))
        if anchor:
            old_value = self.bar.value()
            QTimer.singleShot(
                0, anchor, lambda: self.bar.setValue(old_value + anchor.y() - old_y)
            )

    def add(self, w, index=None):
        if w.user:
            frame = QWidget()
            r = row(layout(frame, gap=0), None, w)
            r.setStretch(0, 1)
            r.setStretch(1, 4)
            w = frame
        self.threadbox.insertWidget(
            self.threadbox.count() - 1 if index is None else index, w
        )

    def scrolled(self, value):
        self.follow = self.bar.maximum() - value <= 6
        self.latest.setVisible(not self.follow and bool(self.chat))

    def range_changed(self, low, high):
        if self.follow:
            self.bar.setValue(high)

    def bottom(self):
        self.follow = True
        self.latest.hide()
        self.bar.setValue(self.bar.maximum())

    def store(self, role, text, meta):
        self.history.append({"role": role, "content": text})
        with self.db:
            self.db.execute(
                "INSERT INTO messages VALUES(?,?,?,?)",
                (self.chat, role, text, json.dumps(meta, ensure_ascii=False)),
            )
            self.db.execute(
                "UPDATE chats SET updated=? WHERE id=?",
                (dt.datetime.now().isoformat(" "), self.chat),
            )

    def action(self):
        if self.busy:
            self.stop()
        else:
            self.submit()

    def stop(self):
        if self.busy:
            self.cancel.set()
            self.reply.status.setText("Остановка…")

    def review(self, info, agent=True):
        d = Approval(self, info, agent)
        allowed = d.exec()
        d.deleteLater()
        return bool(allowed)

    def open_url(self, url):
        try:
            e.actions.desktop.open_site(url, self.ask_site)
        except e.actions.Declined:
            pass
        except (OSError, ValueError) as exc:
            self.toast(str(exc))

    def ask_site(self, *info):
        if not self.review(info, False):
            raise e.actions.Declined()

    def confirm(self, req):
        try:
            if req["cancel"] is self.cancel and not self.cancel.is_set():
                self.reply.status.setText("Ожидание подтверждения…")
                req["ok"] = self.review(req["info"])
                self.reply.status.setText("Выполнение…" if req["ok"] else "Отмена…")
        finally:
            req["done"].set()

    def local_source(self, text, source):
        self.side.brand.set_state("action")
        try:
            path = save_dialog(self, source)
        finally:
            self.side.brand.set_state("idle")
        if not path:
            self.input.setFocus()
            return
        self.drafts.pop(self.chat, None)
        if not self.chat:
            title = "Сохранение " + path.name
            self.chat = self.db.execute(
                "INSERT INTO chats VALUES(NULL,?,?)", (title, "")
            ).lastrowid
            self.set_title(title)
        meta = {"agent": True, "time": dt.datetime.now().strftime("%H:%M")}
        reply = "Файл создан без запуска кода."
        result = meta | {
            "saved_file": str(path),
            "stats": "Локальное сохранение · UTF-8",
        }
        self.stack.setCurrentIndex(1)
        for role, value, info in [("user", text, meta), ("assistant", reply, result)]:
            self.store(role, value, info)
            self.add(Message(role, value, json.dumps(info)))
        self.input.clear()
        self.side.reload()
        self.bottom()
        self.input.setFocus()

    def submit(self):
        raw = self.input.source_text()
        text = raw if "\n" in raw else raw.strip()
        if self.busy or not text.strip():
            return
        if self.agent.isChecked() and (source := parse_source(raw)):
            self.local_source(raw, source)
            return
        local_command = False
        if self.agent.isChecked():
            try:
                local_command = (
                    e.direct_command(text, self.inventory.catalog) is not None
                )
            except ValueError:
                local_command = True
        if (
            not local_command
            and not self.cloud()
            and (not self.online or self.cfg["model"] not in self.available)
        ):
            self.toast(
                "Проверяем Ollama…"
                if self.checking
                else "Ollama недоступна"
                if not self.online
                else "Выберите установленную модель в настройках"
            )
            self.check()
            return
        estimate = round(
            e.estimated_tokens(text) + e.estimated_tokens(self.cfg["system"])
        )
        if not local_command and (
            estimate > self.cfg["num_ctx"] or len(text) > self.cfg["num_ctx"] * 6
        ):
            from ui.theme import confirm

            if confirm(
                self,
                "Запрос слишком длинный",
                f"Оценка входа — около {estimate} токенов при окне {self.cfg['num_ctx']}. Сократите запрос или выберите большее окно контекста. Черновик сохранён.",
                "Настройки",
            ):
                self.configure()
            return
        self.drafts.pop(self.chat, None)
        if not self.chat:
            title = " ".join(text.split())[:64]
            self.chat = self.db.execute(
                "INSERT INTO chats VALUES(NULL,?,?)", (title, "")
            ).lastrowid
            self.set_title(title)
        agent = self.agent.isChecked()
        meta = {"time": dt.datetime.now().strftime("%H:%M"), "agent": agent}
        self.store("user", text, meta)
        self.input.clear()
        self.stack.setCurrentIndex(1)
        self.add(Message("user", text, json.dumps(meta)))
        self.reply = Message(
            "assistant",
            open_url=self.open_url,
            retry=lambda: insert_prompt(self, text, agent),
        )
        self.reply.heading.setText("✦  Luma  ·  Агент" if agent else "✦  Luma")
        self.add(self.reply)
        self.bottom()
        self.side.reload()
        provider = (
            "Локальная команда"
            if local_command
            else "Codex · GPT-6 Luna"
            if self.cloud()
            else self.cfg["model"]
        )
        self.meta = meta | {
            "steps": [],
            "sources": [],
            "stats": provider,
            "cloud": self.cloud() and not local_command,
        }
        self.pending = []
        self.usage = None
        self.side.brand.set_state("action" if local_command else "thinking")
        self.busy = True
        self.cancel = threading.Event()
        self.lock()
        self.flush_timer.start()
        threading.Thread(
            target=self.work,
            args=(
                self.cfg | {"_catalog": self.inventory.catalog},
                self.history.copy(),
                agent,
                self.cancel,
            ),
            daemon=True,
        ).start()

    def lock(self):
        self.composer.state()
        self.side.setEnabled(not self.busy)
        self.badge.setEnabled(not self.busy)
        self.provider.setEnabled(not self.busy)
        self.input.setFocus()

    def work(
        self, cfg: dict, history: list[dict], agent: bool, cancel: threading.Event
    ) -> None:
        def authorize(*info):
            req = {
                "info": info,
                "cancel": cancel,
                "ok": False,
                "done": threading.Event(),
            }
            self.approval.emit(req)
            while not req["done"].wait(0.2):
                if cancel.is_set():
                    return False
            return req["ok"] and not cancel.is_set()

        send = self.received.emit
        try:
            e.generate(cfg, history, agent, send, cancel.is_set, authorize)
        except HTTPError as exc:
            send("error", exc.read().decode(errors="replace")[:400])
        except Exception as exc:  # noqa: BLE001 - report worker failures to the GUI
            send("error", str(exc))
        finally:
            send("end", "")

    def flush(self):
        if self.pending:
            self.reply.append_token("".join(self.pending))
            self.pending.clear()

    def receive(self, kind: str, data: object) -> None:
        if kind == "live":
            if not self.cancel.is_set():
                self.usage = data
                self.reply.show_usage(data)
            return
        if kind == "text":
            self.pending.append(data)
            return
        self.flush()
        if kind == "progress":
            self.side.brand.set_state("action")
            self.reply.hide_usage()
            self.reply.status.setText(f"Шаг {data[0]} из 4 · {data[1]}…")
        elif kind == "step":
            self.side.brand.set_state(
                {"error": "error", "cancel": "idle"}.get(data[0], "thinking")
            )
            self.meta["steps"].append(data)
            self.reply.step(*data)
            self.reply.status.setText("Подготовка ответа…")
        elif kind == "sources":
            self.meta["sources"].extend(data)
        elif kind == "notice":
            self.toast(data)
        elif kind == "metrics":
            self.usage = data
            self.meta["metrics"] = data
        elif kind == "stats":
            self.meta["stats"] += " · " + data
        elif kind == "error":
            self.side.brand.set_state("error")
            self.meta["stats"] += " · " + data
            self.meta["error"] = (
                data
                if data.startswith(
                    (
                        "Codex",
                        "Нет текста",
                        "Превышен",
                        "Сервер прервал",
                        "Инструмент недоступен",
                    )
                )
                else "Сбой Codex. Проверьте журнал и выберите Ollama для локальной работы."
                if self.cloud()
                else "Не удалось получить ответ. Проверьте Ollama и выбранную модель."
            )
            self.check()
        elif kind == "end":
            self.flush_timer.stop()
            if self.cancel.is_set():
                self.meta["error"] = "Генерация остановлена."
            if self.meta["steps"] and self.meta["steps"][-1][0] == "error":
                self.meta["error"] = "Действие не выполнено. Проверьте журнал агента."
            failed = self.meta.get("error") and not self.cancel.is_set()
            self.side.brand.set_state("error" if failed else "idle")
            self.reply.finish(self.meta)
            self.store("assistant", self.reply.raw, self.meta)
            self.busy = False
            self.lock()

    def closeEvent(self, event):
        self.closing = True
        if self.busy or self.checking:
            self.stop()
            event.ignore()
            QTimer.singleShot(200, self, self.close)
        else:
            if self.monitor:
                self.monitor.close()
            self.inventory.close()
            self.side.timer.stop()
            self.side.cancel.set()
            self.side.pool.waitForDone()
            self.db.close()
            event.accept()


if __name__ == "__main__":
    if sys.platform == "win32":
        from ctypes import windll

        # Give Luma its own taskbar group instead of inheriting pythonw.exe's.
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("Luma.Desktop.Assistant")
    app = QApplication(sys.argv)
    app.setApplicationName("Luma")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("ui") / "luma.ico")))
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyleSheet(STYLE)
    win = Window()
    win.show()
    sys.exit(app.exec())
