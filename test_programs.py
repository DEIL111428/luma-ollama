import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import actions
import engine
import programs
from programs import Catalog, Program, request_command
from review import Preview


class ProgramTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.catalog = Catalog(self.root, {})
        self.app = Program("Telegram", r"C:\Programs\Telegram.exe", "Пуск")
        self.chrome = Program("Google Chrome", r"C:\Programs\chrome.exe", "Пуск")
        self.edge = Program("Microsoft Edge", r"C:\Programs\msedge.exe", "Пуск")
        self.catalog.entries = [self.app, self.chrome, self.edge]
        self.catalog.loaded = True
        self.launch = self.enterContext(patch("actions.subprocess.Popen"))
        self.activate = self.enterContext(patch("programs.activate_package"))
        self.running = self.enterContext(
            patch("actions.desktop.running", return_value=False)
        )
        self.windows = self.enterContext(
            patch("actions.desktop.windows", return_value=[])
        )
        self.verify = self.enterContext(patch.object(self.catalog, "verify"))

    def execute(self, query, approve):
        return actions.execute(
            "launch_app",
            {"app": query},
            self.root,
            self.root / "backup",
            approve,
            None,
            self.catalog,
        )

    def test_exact_and_alias(self):
        for name, expected in [
            ("телега", "Telegram"),
            ("дискорд", "Discord"),
            ("вс код", "Visual Studio Code"),
            ("хром", "Google Chrome"),
            ("стим", "Steam"),
            ("яндекс браузер", "Yandex Browser"),
            ("фотошоп", "Adobe Photoshop"),
        ]:
            sample = Program(expected, "X.exe", "test")
            self.assertEqual(programs.matches([sample], name), [sample])
        self.assertFalse(
            programs.matches([Program("Notepad++", "notepad++.exe", "test")], "блокнот")
        )

    def test_rejected_targets(self):
        for invalid in [
            r"C:\Windows\System32\cmd.exe",
            "chrome --flag",
            "cmd",
            "telegram.exe",
            "telegram /c",
            "powershell",
            "telegram;calc",
            "not installed",
        ]:
            with self.assertRaises(ValueError):
                self.execute(invalid, lambda *_: True)
        self.launch.assert_not_called()
        for filename in ("cmd.exe", "wscript.exe", "mshta.exe", "rundll32.exe"):
            with self.assertRaises(ValueError):
                programs.checked_exe(actions.SYSTEM / filename)

    def test_ambiguity(self):
        events = []

        def approve(title, name, preview, notice):
            events.append(title)
            if isinstance(preview, Preview):
                self.assertIsNone(preview.details["chosen"])
                preview.details["chosen"] = self.edge
            else:
                self.assertEqual(preview, self.edge.target)
            return True

        self.execute("браузер", approve)
        self.assertEqual(events, ["Выберите программу", "Запустить программу"])
        self.launch.assert_called_once_with(
            [self.edge.target],
            executable=self.edge.target,
            cwd=actions.SYSTEM,
            shell=False,
        )
        self.assertEqual(self.catalog.prefs["recent"], [self.edge.key])

    def test_no_implicit_choice(self):
        with self.assertRaises(ValueError):
            self.execute("браузер", lambda *_: True)
        with self.assertRaises(actions.Declined):
            self.execute("хром", lambda *_: False)
        self.launch.assert_not_called()

    def test_hidden_persistent(self):
        self.catalog.update("favorites", self.app.key)
        self.catalog.update("hidden", self.app.key)
        loaded = Catalog(self.root, {})
        self.assertEqual(loaded.prefs, self.catalog.prefs)
        for alias in ("Telegram", "телега"):
            with self.assertRaises(ValueError):
                self.execute(alias, lambda *_: True)
        self.launch.assert_not_called()
        self.catalog.update("hidden", self.app.key)
        self.assertIn(self.app, self.catalog.visible())

    def test_program_changed(self):
        self.verify.side_effect = [None, ValueError("changed")]
        with self.assertRaises(ValueError):
            self.execute("Telegram", lambda *_: True)
        self.launch.assert_not_called()

    def test_existing_window(self):
        self.windows.return_value = [(12, 34, "Тест")]
        with (
            patch("desktop_tools.gui.IsIconic", return_value=False),
            patch("desktop_tools.gui.SetForegroundWindow") as show,
            patch("desktop_tools.gui.GetForegroundWindow", return_value=12),
        ):
            self.execute("телега", lambda title, *_: title == "Показать окно")
            show.assert_called_once_with(12)
        self.launch.assert_not_called()

    def test_background(self):
        self.running.return_value = True
        with self.assertRaises(actions.Declined):
            self.execute("Telegram", lambda *info: "второй экземпляр" not in info[3])
        self.launch.assert_not_called()

    def test_packaged(self):
        app = Program(
            "Калькулятор", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", "Windows"
        )
        self.catalog.entries = [app]
        with self.assertRaises(actions.Declined):
            self.execute("calculator", lambda *_: False)
        self.activate.assert_not_called()
        self.execute("calculator", lambda *_: True)
        self.activate.assert_called_once_with(app)
        self.launch.assert_not_called()

    def test_direct(self):
        self.assertIsNone(request_command("Объясни как открыть Telegram", self.catalog))
        self.assertEqual(
            request_command("Свернуть окно — Telegram", self.catalog),
            ("window", {"app": "Telegram", "operation": "minimize"}),
        )
        events = []
        with patch("engine.api", side_effect=AssertionError):
            engine.generate(
                {"_catalog": self.catalog},
                [{"role": "user", "content": "Открой телегу"}],
                True,
                lambda k, v: events.append((k, v)),
                lambda: False,
                lambda *_: False,
            )
        self.assertEqual(events[-1], ("stats", "Отменено"))
        self.launch.assert_not_called()

    def test_approval_stop(self):
        with self.assertRaises(actions.Declined):
            actions.execute(
                "launch_app",
                {"app": "Telegram"},
                self.root,
                self.root,
                None,
                None,
                self.catalog,
                lambda: True,
            )
        self.launch.assert_not_called()

    def test_portable(self):
        from shutil import copyfile

        target = self.root / "Portable Test.exe"
        copyfile(actions.SYSTEM / "calc.exe", target)
        entry = programs.executable(target, "Добавлено вручную")
        self.catalog.update("manual", entry.target)
        loaded = Catalog(self.root, {})
        with (
            patch("programs.shell_apps", return_value=[]),
            patch("programs.app_paths", return_value=[]),
        ):
            loaded.refresh()
            self.assertEqual(loaded.visible(), [entry])
            with target.open("ab") as f:
                f.write(b"changed")
            with self.assertRaises(ValueError):
                loaded.verify(entry)
            loaded.update("manual", entry.target)
            loaded.refresh()
            self.assertFalse(loaded.visible())
            self.assertTrue(target.exists())

    def test_invalid_preferences(self):
        self.catalog.path.write_text("{", "utf8")
        with self.assertRaises(ValueError):
            Catalog(self.root, {}).refresh()

    def test_real_check_local(self):
        app = programs.executable(actions.SYSTEM / "calc.exe", "Windows")
        self.catalog.entries = [app]
        Catalog.verify(self.catalog, app)
        self.catalog.update("hidden", app.key)
        with self.assertRaises(ValueError):
            Catalog.verify(self.catalog, app)
