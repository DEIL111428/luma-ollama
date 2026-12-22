"""Qt integration tests with a temporary profile. Never use the live assistant."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import desktop_tools as desktop
import engine as e
from luma import STYLE, Approval, Message, Settings, ToolsPanel, Window
from ui.message import SafeText
from ui.theme import Dialog

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(STYLE)


def wait_for(condition, timeout_ms):
    deadline = time.monotonic() + timeout_ms / 1000
    while not condition() and time.monotonic() < deadline:
        QTest.qWait(15)
    return condition()


class UITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        for name, value in [
            ("HOME", self.path),
            ("NOTES", self.path),
            ("models", lambda: ["local"]),
        ]:
            self.enterContext(patch.object(e, name, value))
        db = e.database()
        with db:
            db.execute(
                "insert into config values(1,?)", (json.dumps({"model": "local"}),)
            )
            db.execute(
                "insert into chats values(1,?,?)", ("Название " * 50, "2026-01-01")
            )
            db.execute("insert into messages values(1,'user','Ёжик','11:54')")
            db.execute(
                "insert into messages values(1,'assistant','ответ','local · Агент\nСтарое действие')"
            )
        db.close()
        self.enterContext(patch("programs.discover", return_value=[]))
        self.w = Window()
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        QTest.qWait(50)

    def tearDown(self):
        self.w.close()
        self.assertTrue(wait_for(lambda: not self.w.isVisible(), 4000))
        self.w.deleteLater()
        QTest.qWait(20)

    def show(self, d):
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        QTest.qWait(10)

    def test_drafts_search(self):
        w = self.w
        w.input.setPlainText("новый")
        w.agent.click()
        w.side.search.setText("ёЖ")
        QTest.qWait(300)
        self.assertEqual(w.side.list.count(), 2)
        w.open_chat(1)
        self.assertFalse(w.agent.isChecked())
        self.assertEqual(w.side.search.text(), "ёЖ")
        self.assertEqual(len(w.history), 2)
        w.input.setPlainText("черновик")
        w.reset()
        self.assertEqual(w.input.toPlainText(), "новый")
        w.open_chat(1)
        self.assertEqual(w.input.toPlainText(), "черновик")
        w.input.moveCursor(w.input.textCursor().MoveOperation.End)
        QTest.keyClick(w.input, Qt.Key_Return, Qt.ShiftModifier)
        self.assertTrue(w.input.toPlainText().endswith("\n"))

    def test_performance_window(self):
        w = self.w
        with patch("ui.performance.monitor"):
            w.performance()
            d = w.monitor
            self.assertFalse(d.isModal())
            d.show_sample(
                (
                    "CPU",
                    40,
                    12,
                    {"MemoryLoad": 50, "TotalPhys": 2**34, "AvailPhys": 2**33},
                    "CPU 100 %",
                )
            )
            self.assertEqual(d.meters[2][2].value(), 12)
            w.usage = {
                "rounds": [
                    {
                        "eval_count": 20,
                        "prompt_eval_count": 100,
                        "eval_duration": 2000000000,
                    }
                ],
                "context": 8192,
            }
            d.refresh()
            self.assertEqual(d.bar.gauge.value(), 120)
            self.assertIn("10,0", d.bar.speed.text())
            d.close()
            self.assertIsNone(w.monitor)

    def test_cloud_switch_and_stream(self):
        w = self.w
        original = w.cfg["model"]
        w.switch_provider(1)
        w.on_check(None)
        self.assertEqual(w.provider.currentText(), "Codex")
        self.assertEqual(w.badge.text(), "GPT-6 Luna")
        with (
            patch("codex_bridge.Server") as server,
            patch.object(w, "review", return_value=True),
        ):
            server.return_value.receive.side_effect = [
                {"method": "item/agentMessage/delta", "params": {"delta": "Привет"}},
                {
                    "method": "thread/tokenUsage/updated",
                    "params": {
                        "tokenUsage": {
                            "last": {"inputTokens": 128, "outputTokens": 8},
                            "total": {"outputTokens": 8},
                            "modelContextWindow": 258400,
                        }
                    },
                },
                {
                    "method": "turn/completed",
                    "params": {"turn": {"status": "completed"}},
                },
            ]
            w.input.setPlainText("Привет")
            w.submit()
            self.assertFalse(w.provider.isEnabled())
            self.assertTrue(wait_for(lambda: not w.busy, 4000))
        self.assertEqual(w.reply.metrics.gauge.value(), 136)
        self.assertTrue(w.meta["cloud"])
        cid = w.chat
        w.reset()
        w.open_chat(cid)
        self.assertEqual(w.history[-1]["content"], "Привет")
        w.switch_provider(0)
        self.assertEqual(w.cfg["model"], original)
        self.assertEqual(w.provider.currentText(), "Ollama")

    def test_brand(self):
        w = self.w
        w.side.show()
        brand = w.side.brand
        self.assertEqual(brand.name, "Ollama")
        w.switch_provider(1)
        self.assertEqual(brand.name, "Codex")
        w.switch_provider(0)
        observed = []

        def generate(cfg, history, agent, send, stop, approve):
            send("progress", (1, "Шаг"))
            send("step", ("ok", "Готово"))
            send("error", "Сервер прервал ответ")

        original = brand.set_state

        def record(state):
            original(state)
            observed.append(state)

        with (
            patch.object(brand, "set_state", record),
            patch.object(e, "generate", generate),
        ):
            w.input.setPlainText("Привет")
            w.submit()
            self.assertTrue(wait_for(lambda: not w.busy, 3000))
        self.assertEqual(observed[:4], ["thinking", "action", "thinking", "error"])
        self.assertEqual(brand.state, "error")
        w.reset()
        self.assertEqual(brand.state, "idle")
        w.side.hide()
        self.assertFalse(brand.timer.isActive())

    def test_settings(self):
        d = Settings(self.w)
        self.show(d)
        self.assertEqual(d.model.currentText(), "local")
        d.ctx.setCurrentText("8192")
        d.limit.setValue(2000)
        d.ctx.setCurrentText("2048")
        self.assertEqual(d.limit.value(), 1024)
        d.prompt.setPlainText("я" * 801)
        self.assertFalse(d.ok.isEnabled())
        d.reject()
        self.assertEqual(self.w.cfg["system"], e.DEFAULT["system"])

    def test_offline(self):
        self.w.on_check(None)
        self.w.input.setPlainText("вопрос")
        with patch.object(e, "models", side_effect=OSError):
            self.w.submit()
            QTest.qWait(60)
        self.assertFalse(self.w.online)
        self.assertEqual(self.w.input.toPlainText(), "вопрос")

    def test_tools(self):
        d = ToolsPanel(self.w)
        self.show(d)
        self.assertFalse(d.ok.isEnabled())
        (self.path / "План.xlsx").touch()
        QTest.qWait(450)
        self.assertEqual(d.files.count(), 1)
        d.part.setText("Данные!A1:B101")
        self.assertFalse(d.ok.isEnabled())
        d.part.setText("Данные!A1:C10")
        self.assertTrue(d.ok.isEnabled())
        with patch("os.startfile") as call:
            QTest.keyClick(d.part, Qt.Key_Return)
            call.assert_not_called()
            self.assertTrue(d.isVisible())
        d.tabs.setCurrentIndex(1)
        d.net.setCurrentIndex(1)
        d.url.setText("http://example.com")
        self.assertFalse(d.ok.isEnabled())
        d.url.setText("https://example.com")
        self.assertTrue(d.ok.isEnabled())
        d.close()

    def test_excel_ui(self):
        from openpyxl import Workbook

        from test_excel import ANALYSIS, ROWS

        book = Workbook()
        book.active.title = "Данные"
        for row in ROWS:
            book.active.append(row)
        path = self.path / "Бюджет.xlsx"
        book.save(path)
        book.close()
        original = path.read_bytes()
        panel = ToolsPanel(self.w)
        self.show(panel)
        for i in range(1, 9):
            panel.excel.setCurrentIndex(i)
            self.assertTrue(panel.ok.isEnabled())
            self.assertTrue(e.excel_commands.request(panel.request()))
        panel.op.setCurrentIndex(2)
        panel.part.setText("B5")
        panel.content.setPlainText("2500")
        edit = panel.request()
        self.assertEqual(e.excel_commands.request(edit)[1]["address"], "B5")
        panel.reject()
        w = self.w
        w.on_check(None)
        w.agent.click()
        with patch.object(e, "api", side_effect=AssertionError):
            w.input.setPlainText(ANALYSIS)
            w.submit()
            self.assertTrue(wait_for(lambda: not w.busy, 4000))
            self.assertIn("Питание (B2)", w.reply.raw)
            for cmd in [edit, "Построй круговую диаграмму в Бюджет.xlsx"]:
                w.input.setPlainText(cmd)

                def decline():
                    dialog = app.activeModalWidget()
                    if isinstance(dialog, Approval):
                        QTest.keyClick(dialog.ok, Qt.Key_Return)
                        QTest.keyClick(dialog, Qt.Key_Escape)
                    elif w.busy:
                        QTimer.singleShot(30, decline)

                w.submit()
                QTimer.singleShot(30, decline)
                self.assertTrue(wait_for(lambda: not w.busy, 4000))
                self.assertEqual(w.meta["steps"][-1][0], "cancel")
                self.assertEqual(path.read_bytes(), original)

    def test_approval(self):
        for title in [
            "Создать файл",
            "Изменить файл",
            "Создать файл DOCX",
            "Изменить файл XLSX",
            "Создать файл PDF",
            "Открыть сайт",
            "Открыть документ",
            "Поиск в интернете",
            "Запустить программу",
            "Свернуть окно",
            "Развернуть окно",
            "Восстановить окно",
            "Закрыть окно",
            "Удалить диалог",
        ]:
            d = (
                Approval(self.w, (title, "файл", "значение", "уведомление"))
                if title != "Удалить диалог"
                else Dialog(self.w, title, title, danger=True)
            )
            self.show(d)
            QTest.keyClick(d.cancel, Qt.Key_Tab)
            QTest.keyClick(d.ok, Qt.Key_Return)
            self.assertTrue(d.isVisible())
            QTest.keyClick(d, Qt.Key_Escape)
            self.assertFalse(d.result())
            self.assertFalse(d.isVisible())
            self.show(d)
            d.close()
            self.assertFalse(d.result())
            self.show(d)
            QTest.mouseClick(d.cancel, Qt.LeftButton)
            self.assertFalse(d.result())
            self.show(d)
            QTest.mouseClick(d.ok, Qt.LeftButton)
            self.assertTrue(d.result())
            d.deleteLater()

    def test_windows(self):
        candidates = [(1, 5, "первое"), (2, 7, "второе")]

        def choose(*info):
            d = Approval(self.w, info)
            self.show(d)
            self.assertFalse(d.ok.isEnabled())
            d.choice.setCurrentIndex(1)
            d.ok.click()
            self.assertTrue(d.result())

        with (
            patch.object(desktop, "windows", return_value=candidates) as windows,
            patch.object(desktop.gui, "PostMessage") as post,
        ):
            desktop.control("notepad", "close", choose, e.actions.APPS)
            post.assert_called_once_with(2, desktop.wc.WM_CLOSE, 0, 0)
            windows.side_effect = [candidates, [(2, 8, "второе")]]
            with self.assertRaises(ValueError):
                desktop.control("notepad", "close", choose, e.actions.APPS)
            self.assertEqual(post.call_count, 1)

    def test_live_metrics(self):
        events = []
        payload = {"messages": [{"content": "Тест"}], "options": {"num_ctx": 2048}}
        usage = e.StreamUsage(
            payload, [{"eval_count": 10}], lambda kind, data: events.append(data)
        )
        with patch.object(e, "monotonic", side_effect=[1, 1.1, 1.5, 2]):
            usage.update({"logprobs": [{}, {}]}, {"content": "ab"})
            usage.update({"logprobs": [{}]}, {"content": "c"})
            usage.update({"logprobs": [{}, {}]}, {"content": "de"})
            self.assertEqual(len(events), 3)
            self.assertEqual(events[-1]["generated"], 15)
            self.assertEqual(events[-1]["output"], 5)
            self.assertEqual(events[-1]["speed"], 6)
            self.assertFalse(events[-1]["approx"])
            usage.update({}, {"content": "ответ"})
            self.assertTrue(events[-1]["approx"])
        reply = Message("assistant")
        reply.show_usage(events[1])
        previous = reply.live.gauge.value()
        reply.show_usage(events[2])
        self.assertEqual(reply.live.gauge.value(), previous + 3)
        self.assertIn("6,0 ток/с", reply.live.speed.text())
        reply.finish({"error": "Остановлено"})
        self.assertTrue(reply.live.isHidden())
        self.assertFalse(reply.ticker.isActive())

    def test_metrics_history(self):
        from io import BytesIO

        def response(**fields):
            return BytesIO(json.dumps({"done": True, **fields}).encode())

        tool = {"function": {"name": "calculate", "arguments": {"expression": "1+1"}}}
        replies = [
            response(
                message={"tool_calls": [tool]},
                prompt_eval_count=300,
                eval_count=20,
                eval_duration=1_000_000_000,
            ),
            response(
                message={"content": "Два"},
                prompt_eval_count=994,
                eval_count=30,
                eval_duration=3_000_000_000,
            ),
        ]
        w = self.w
        with patch.object(e, "api", side_effect=replies):
            w.agent.click()
            w.cfg["num_ctx"] = 2048
            w.input.setPlainText("Сколько будет 1+1? Объясни ответ.")
            w.submit()
            self.assertTrue(wait_for(lambda: not w.busy, 3000))
        cid = w.chat
        w.reset()
        w.open_chat(cid)
        message = w.threadbox.itemAt(2).widget()
        bar = message.metrics
        self.assertIn("12,5 ток/с", bar.speed.text())
        self.assertIn("50 ток.", bar.speed.text())
        self.assertEqual(bar.gauge.value(), 1024)
        self.assertEqual(bar.gauge.maximum(), 2048)
        self.assertIn("50 %", bar.usage.text())
        self.assertIn("Вызовов модели — 2", message.details.text())
        w.resize(620, 480)
        if w.side.isHidden():
            w.toggle()
        QTest.qWait(80)
        self.assertFalse(bar.speed.geometry().intersects(bar.context.geometry()))

    def test_missing_counters(self):
        metrics = {
            "context": 2048,
            "limit": 512,
            "elapsed": 1.5,
            "rounds": [{"eval_duration": 0, "eval_count": 3}],
        }
        message = Message("assistant", "Ответ", json.dumps({"metrics": metrics}))
        self.assertTrue(message.metrics.context.isHidden())
        self.assertNotIn("ток/с", message.metrics.speed.text())
        self.assertFalse(hasattr(Message("assistant", "Ответ", "legacy"), "metrics"))

    def test_stream_stop(self):
        def generate(cfg, history, agent, send, stop, approve):
            for _ in range(200):
                if stop():
                    return
                send("text", "ответ\n")
                time.sleep(0.004)

        with patch.object(e, "generate", generate):
            w = self.w
            w.input.setPlainText("вопрос")
            QTest.keyClick(w.input, Qt.Key_Return)
            self.assertTrue(w.busy)
            w.input.setPlainText("дальше")
            QTest.qWait(260)
            w.bar.setValue(0)
            w.stop()
            self.assertTrue(wait_for(lambda: not w.busy, 3000))
            self.assertFalse(w.busy)
            self.assertEqual(w.input.toPlainText(), "дальше")
            self.assertEqual(w.bar.value(), 0)
            self.assertIn("остановлена", w.meta["error"])

    def test_agent_roundtrip(self):
        w = self.w

        def generate(cfg, history, agent, send, stop, approve):
            send("progress", (1, "Создание файла"))
            try:
                result = e.actions.execute(
                    "create_file",
                    {"filename": "test.md", "content": "точный текст"},
                    self.path,
                    self.path / "backup",
                    approve,
                    send,
                )
            except e.actions.Declined:
                send("step", ("cancel", "Отказ"))
                return
            send("step", ("ok", result))
            send("text", "Готово")

        with patch.object(e, "generate", generate):
            for mode in ["reject", "stop", "allow"]:
                decisions = []

                def decide(mode=mode, decisions=decisions):
                    d = app.activeModalWidget()
                    if isinstance(d, Approval):
                        decisions.append(mode)
                        if mode == "stop":
                            w.stop()
                        (d.cancel if mode == "reject" else d.ok).click()
                    elif w.busy:
                        QTimer.singleShot(20, decide)

                w.agent.setChecked(True)
                w.input.setPlainText("Создай файл test.md")
                w.submit()
                QTimer.singleShot(20, decide)
                for _ in range(60):
                    QTest.qWait(20)
                    if not w.busy:
                        break
                self.assertEqual(decisions, [mode])
                self.assertFalse(w.busy)
                self.assertEqual((self.path / "test.md").exists(), mode == "allow")
            self.assertEqual((self.path / "test.md").read_text("utf8"), "точный текст")

    def test_insert(self):
        from ui.composer import insert_prompt

        w = self.w
        for result, expected in [(0, "старое"), (1, "старое\nновое"), (2, "новое")]:
            w.input.setPlainText("старое")
            QTimer.singleShot(
                40, lambda result=result: app.activeModalWidget().done(result)
            )
            insert_prompt(w, "новое", True)
            self.assertEqual(w.input.toPlainText(), expected)

    def test_history_pages(self):
        w = self.w
        with w.db:
            w.db.executemany(
                "insert into messages values(1,'assistant',?,'11:00')",
                [(str(i),) for i in range(28)],
            )
        w.open_chat(1)
        self.assertEqual(len(w.history), 30)
        self.assertEqual(len(w.older), 6)
        w.more.click()
        self.assertFalse(w.older)
        self.assertEqual(w.threadbox.itemAt(30).widget().raw, "27")

    def test_picker(self):
        from programs import Program
        from review import Preview

        inv = self.w.inventory
        self.assertTrue(wait_for(lambda: not inv.running, 2000))
        telegram = Program("Telegram", r"C:\Apps\Telegram.exe", "Тест")
        chrome = Program("Google Chrome", r"C:\Apps\chrome.exe", "Тест")
        inv.catalog.entries = [telegram, chrome]
        with (
            patch("desktop_tools.running", return_value=False),
            patch("desktop_tools.windows", return_value=[]),
        ):
            d = ToolsPanel(self.w)
            self.show(d)
            d.tabs.setCurrentIndex(2)
            p = d.picker
            p.search.setText("телега")
            self.assertEqual(p.list.count(), 1)
            p.list.setCurrentRow(0)
            self.assertEqual(p.request(), "Открыть программу — Telegram")
            p.favorite.click()
            p.filter.setCurrentIndex(1)
            self.assertEqual(p.list.count(), 1)
            p.list.setCurrentRow(0)
            p.hide_button.click()
            self.assertEqual(p.list.count(), 0)
            self.assertFalse(d.ok.isEnabled())
            p.filter.setCurrentIndex(3)
            p.list.setCurrentRow(0)
            self.assertFalse(d.ok.isEnabled())
            p.hide_button.click()
            self.assertIn(telegram, inv.catalog.visible())
            d.close()
            preview = Preview("", programs=(telegram, chrome), chosen=None)
            choice = Approval(self.w, ("Выберите программу", "Тест", preview, "Выбор"))
            self.show(choice)
            self.assertFalse(choice.ok.isEnabled())
            choice.choice.setCurrentIndex(1)
            self.assertEqual(preview.details["chosen"], chrome)
            self.assertTrue(choice.ok.isEnabled())
            QTest.keyClick(choice.ok, Qt.Key_Return)
            self.assertTrue(choice.isVisible())
            choice.close()

    def test_switch_layout(self):
        w = self.w
        w.resize(1120, 720)
        QTest.qWait(40)
        box = w.composer
        self.assertLess(box.switch.geometry().bottom(), box.go.y())
        w.resize(620, 480)
        if w.side.isHidden():
            w.toggle()
        w.agent.click()
        QTest.qWait(60)
        self.assertTrue(box.compact)
        self.assertLess(box.switch.geometry().right(), box.go.x())
        self.assertFalse(box.input.geometry().intersects(box.switch.geometry()))

    def test_delete(self):
        from PySide6.QtWidgets import QMenu, QWidgetAction

        w = self.w
        w.open_chat(1)
        sidebar = w.side
        if sidebar.isHidden():
            w.toggle()
        QTest.qWait(40)

        def choose_delete():
            popup = next(
                menu for menu in sidebar.findChildren(QMenu) if menu.isVisible()
            )
            next(
                a for a in popup.actions() if isinstance(a, QWidgetAction)
            ).defaultWidget().click()

        for allow in (False, True):
            handled = []

            def confirm_delete(allow=allow, handled=handled):
                dialog = app.activeModalWidget()
                if isinstance(dialog, Dialog):
                    QTest.keyClick(dialog, Qt.Key_Return)
                    handled.append(dialog.isVisible())
                    (dialog.ok if allow else dialog.cancel).click()

            QTimer.singleShot(40, choose_delete)
            QTimer.singleShot(140, confirm_delete)
            sidebar.menu(sidebar.list.visualItemRect(sidebar.list.item(1)).center())
            self.assertEqual(handled, [True])
            self.assertEqual(
                w.db.execute("SELECT count(*) FROM chats").fetchone()[0], int(not allow)
            )

    def test_geometry(self):
        w = self.w
        w.open_chat(1)
        w.add(
            Message(
                "assistant",
                "А" * 6000
                + "\n\n|A|B|\n|---|---|\n|1|2|\n\n"
                + chr(96) * 3
                + "py\n"
                + "x" * 500
                + "\n"
                + chr(96) * 3,
                "12:00",
            )
        )
        for width, height in [
            (620, 420),
            (850, 580),
            (1366, 768),
            (1920, 1080),
            (2560, 1440),
        ]:
            w.resize(width, height)
            QTest.qWait(60)
            self.assertTrue(
                w.rect().contains(
                    w.composer.go.mapTo(w, w.composer.go.rect().bottomRight())
                )
            )
            self.assertTrue(w.bar.maximum() > 0)
            for t in w.scroll.findChildren(SafeText):
                if t.isVisible():
                    self.assertLessEqual(t.verticalScrollBar().maximum(), 1)
        w.showMaximized()
        QTest.qWait(40)
        self.assertTrue(w.isMaximized())


if __name__ == "__main__":
    unittest.main()
