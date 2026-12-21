"""All writing is confined to a temporary desktop substitute."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QMimeData, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import engine
from luma import STYLE, Message, Settings, ToolsPanel, Window
from source_files import (
    FORMATS,
    Source,
    check_folder,
    create_new,
    parse_source,
    prepare,
)
from ui.source import CodeCard, ResultCard, SaveSource

app = QApplication.instance() or QApplication([])
app.setStyleSheet(STYLE)


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.desktop = self.root / "Desktop"
        self.desktop.mkdir()
        self.notes = self.root / "notes"
        self.notes.mkdir()
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=os.environ["SystemRoot"]))
        self.enterContext(patch.object(engine, "HOME", self.root))
        self.enterContext(patch.object(engine, "NOTES", self.notes))
        self.enterContext(
            patch(
                "ui.source.QStandardPaths.writableLocation",
                return_value=str(self.desktop),
            )
        )
        self.enterContext(patch.object(engine, "models", return_value=[]))
        self.enterContext(patch("programs.discover", return_value=[]))
        self.code = "\r\n# Тест\u00a0№1\r\ndef example():  \r\n\treturn '🪐'  \r\n\r\n"
        self.command = (
            "создай на рабочем столе файл calculator.py и вставь туда этот код:\r\n"
        )

    def window(self):
        w = Window()
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        QTest.qWait(60)
        self.addCleanup(self.close, w)
        return w

    def close(self, w):
        w.close()
        QTest.qWait(100)

    def test_parse(self):
        self.assertEqual(
            parse_source(self.command + self.code),
            Source("calculator.py", self.code, "desktop"),
        )
        self.assertEqual(
            parse_source("Сохрани файл «Мой код.py» в документах:\n" + self.code),
            Source("Мой код.py", self.code, "documents"),
        )
        self.assertEqual(
            parse_source("Создай a.py: print(1)\n  pass  ").code, "print(1)\n  pass  "
        )
        self.assertEqual(
            parse_source(self.command + "```python\r\n" + self.code + "```\r\n").code,
            self.code,
        )
        self.assertIsNone(parse_source("Расскажи про файл x.py\nprint(1)"))

    def test_formats(self):
        for ext in FORMATS:
            target = create_new(
                prepare(self.desktop, "file." + ext, self.code), [self.desktop]
            )
            self.assertEqual(target.read_bytes(), self.code.encode("utf8"))

    def test_protected(self):
        for name in [
            "../bad.py",
            "C:\\bad.py",
            "bad.exe",
            "bad.py.cmd",
            "NUL.py",
            "x:y.py",
            "sitecustomize.py",
            ".gitconfig",
            "bad\u202epy.py",
        ]:
            with self.assertRaises(ValueError):
                prepare(self.desktop, name, "test")
        for p in [Path(os.environ["SystemRoot"]), Path.cwd(), Path.home()]:
            with self.assertRaises(ValueError):
                check_folder(p)
        with self.assertRaises(ValueError):
            create_new(prepare(self.desktop, "a.py", "test"), [self.notes])
        self.assertFalse(list(self.desktop.iterdir()))

    def test_target_race(self):
        plan = prepare(self.desktop, "a.py", self.code)
        plan.path.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            create_new(plan, [self.desktop])
        self.assertEqual(plan.path.read_bytes(), b"existing")

    def test_changed_dir(self):
        plan = prepare(self.desktop, "a.py", self.code)
        self.desktop.rename(self.root / "before")
        self.desktop.mkdir()
        with self.assertRaises(ValueError):
            create_new(plan, [self.desktop])
        self.assertFalse(plan.path.exists())

    def test_ui_approval(self):
        w = self.window()
        for action in ["escape", "cross", "refuse", "yes"]:
            dialog = SaveSource(w, Source("calc.py", self.code, "desktop"))
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            dialog.show()
            QTest.qWait(30)
            self.assertEqual(dialog.plan.path, self.desktop / "calc.py")
            QTest.keyClick(dialog.ok, Qt.Key_Return)
            self.assertTrue(dialog.isVisible())
            self.assertFalse(list(self.desktop.iterdir()))
            if action == "escape":
                QTest.keyClick(dialog, Qt.Key_Escape)
            elif action == "cross":
                dialog.close()
            elif action == "refuse":
                dialog.cancel.click()
            else:
                dialog.ok.click()
            self.assertEqual((self.desktop / "calc.py").exists(), action == "yes")
        duplicate = SaveSource(w, Source("calc.py", self.code, "desktop"))
        self.assertFalse(duplicate.ok.isEnabled())
        w.cfg["source_places"] = []
        disabled = SaveSource(w, Source("other.py", self.code, "desktop"))
        self.assertFalse(disabled.ok.isEnabled())
        self.assertIn("Папка", disabled.error.text())

    def test_agent_offline(self):
        w = self.window()
        w.agent.click()
        original = self.command + self.code * 80
        mime = QMimeData()
        mime.setText(original)
        w.input.insertFromMimeData(mime)
        self.assertEqual(w.input.source_text(), original)
        with (
            patch("engine.generate") as model,
            patch("subprocess.Popen") as launch,
            patch("os.startfile") as start,
        ):
            QTimer.singleShot(60, lambda: app.activeModalWidget().reject())
            w.submit()
            self.assertEqual(w.input.source_text(), original)
            self.assertFalse(list(self.desktop.iterdir()))
            QTimer.singleShot(60, lambda: app.activeModalWidget().ok.click())
            w.submit()
            model.assert_not_called()
            launch.assert_not_called()
            start.assert_not_called()
        self.assertEqual(
            (self.desktop / "calculator.py").read_bytes(), (self.code * 80).encode()
        )
        self.assertTrue(w.input.toPlainText() == "")
        w.open_chat(w.chat)
        self.assertEqual(w.scroll.findChild(CodeCard).code, self.code * 80)
        self.assertIsNotNone(w.scroll.findChild(ResultCard))

    def test_result_editor(self):
        w = self.window()
        path = create_new(
            prepare(self.desktop, "example.py", self.code), [self.desktop]
        )
        result = ResultCard(path)
        result.setParent(w)
        with (
            patch("subprocess.Popen") as launch,
            patch("os.startfile") as start,
            patch("ui.source.confirm", side_effect=[False, True]),
        ):
            result.editor()
            launch.assert_not_called()
            result.editor()
            launch.assert_called_once()
            self.assertEqual(
                launch.call_args.args[0],
                [str(engine.actions.SYSTEM / "notepad.exe"), str(path)],
            )
            self.assertFalse(launch.call_args.kwargs["shell"])
            start.assert_not_called()

    def test_saved_history_action(self):
        w = self.window()
        msg = Message("user", self.command + self.code, "10:00")
        msg.setParent(w)
        with patch("ui.source.save_dialog", return_value=None) as save:
            msg.findChild(CodeCard).save_button.click()
            save.assert_called_once_with(
                w, Source("calculator.py", self.code, "desktop")
            )
        self.assertIsNone(parse_source("Создай файл план.md: составь план на день"))

    def test_cards(self):
        self.window()
        msg = Message("assistant", "```python\n" + self.code + "```", "10:00")
        self.assertEqual(msg.findChild(CodeCard).code, self.code)
        card = Message("user", "def test():\n" + "    pass\n" * 19, "10:00")
        view = card.findChild(CodeCard)
        self.assertEqual(view.view.blockCount(), 9)
        view.expand.click()
        self.assertGreater(view.view.blockCount(), 19)

    def test_tools_profiles(self):
        w = self.window()
        d = ToolsPanel(w)
        d.tabs.setCurrentIndex(3)
        d.source_name.setText("мой пример")
        d.source_input.setPlainText(self.code)
        self.assertEqual(parse_source(d.request()), Source("мой пример.py", self.code))
        settings = Settings(w)
        settings.set_profile(3)
        settings.folders.options["downloads"].setChecked(True)
        settings.apply()
        self.assertEqual(settings.value["num_ctx"], 8192)
        self.assertEqual(settings.value["temperature"], 0.2)
        self.assertEqual(settings.value["num_predict"], 2048)
        self.assertIn("downloads", settings.value["source_places"])
        self.assertNotIn("source_places", w.cfg)
