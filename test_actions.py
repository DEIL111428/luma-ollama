import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import actions


class ToolsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.backups = self.root / "backup"
        self.path = self.root / "note.md"

    def run_action(self, name, args, allow=lambda *a: True):
        return actions.execute(name,args,self.root,self.backups,allow,lambda *a:None)

    def test_create_and_modify(self):
        self.run_action("create_file",dict(filename="note.md",content="первая\nвторая"))
        self.run_action("edit_file",dict(filename="note.md",old="вторая",new="новая"))
        self.assertEqual(self.path.read_text(encoding="utf-8"),"первая\nновая")
        self.assertEqual(next(self.backups.iterdir()).read_text(encoding="utf-8"),"первая\nвторая")
        self.run_action("edit_file",dict(filename="note.md",old="",new="!"))
        self.assertTrue(self.path.read_bytes().endswith(b"!"))
        with self.assertRaises(FileExistsError):
            self.run_action("create_file",dict(filename="note.md",content="different"))

    def test_denied(self):
        with patch("actions.search") as search, patch("actions.subprocess.Popen") as launch:
            for name,args in [("web_search",dict(query="test")),("launch_app",dict(app="calculator")),
                              ("create_file",dict(filename="note.md",content="ok"))]:
                with self.assertRaises(actions.Declined):
                    self.run_action(name,args,lambda *a:False)
            search.assert_not_called()
            launch.assert_not_called()
            self.assertFalse(self.path.exists())

    def test_paths_and_app(self):
        for name in ("../note.md",r"C:\note.md","test.exe","NUL.txt","a:b.md","a.cmd"):
            with self.assertRaises(ValueError):
                self.run_action("create_file",dict(filename=name,content="x"))
        with self.assertRaises(ValueError):
            self.run_action("launch_app",dict(app="other"))

    def test_change_during_review(self):
        self.path.write_bytes(b"abc")
        def changed(*a):
            self.path.write_bytes(b"other")
            return True
        with self.assertRaises(ValueError):
            self.run_action("edit_file",dict(filename="note.md",old="abc",new="xyz"),changed)
        self.assertEqual(self.path.read_bytes(),b"other")

if __name__=="__main__":
    unittest.main()

