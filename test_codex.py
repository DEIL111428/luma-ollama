"""Offline checks for the Codex boundary. No live credentials or network."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import codex_bridge as c
import engine as e


def running():
    return False


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.notes = self.home / "notes"
        self.notes.mkdir()
        self.enterContext(patch.object(e, "HOME", self.home))
        self.enterContext(patch.object(e, "NOTES", self.notes))
        self.cfg = e.DEFAULT | {"provider": "codex"}
        self.events = []
        self.enterContext(
            patch.object(e, "api", side_effect=AssertionError("unexpected Ollama call"))
        )
        self.factory = self.enterContext(patch.object(c, "Server"))
        self.server = self.factory.return_value
        self.server.thread = "demo"

    def emit(self, *a):
        self.events.append(a)

    def request(self, q, approve, agent=True):
        e.generate(
            self.cfg,
            [{"role": "user", "content": q}],
            agent,
            self.emit,
            running,
            approve,
        )

    def call(self, name, **args):
        return {
            "method": "item/tool/call",
            "id": 9,
            "params": {"threadId": "demo", "tool": name, "arguments": args},
        }

    def test_denied_before_contact(self):
        preview = Mock(return_value=False)
        self.request("Секрет", preview, False)
        self.assertIn("Секрет", preview.call_args.args[2])
        self.factory.assert_not_called()

    def test_local_shortcut(self):
        self.request("Вычисли 7*8", None)
        self.factory.assert_not_called()
        self.assertIn(("text", "56"), self.events)

    def test_chat_has_no_tools(self):
        self.server.receive.return_value = self.call(
            "create_file", filename="x.txt", content="x"
        )
        self.request("Создай файл", lambda *_: True, False)
        self.assertEqual(self.server.start.call_args.args[1], [])
        self.server.send.assert_not_called()
        self.assertFalse((self.notes / "x.txt").exists())
        self.server.close.assert_called_once()

    def test_document_disclosure_denied(self):
        (self.notes / "x.txt").write_text("private", encoding="utf8")
        self.server.receive.return_value = self.call("read_note", filename="x.txt")
        approvals = Mock(side_effect=[True, False])
        self.request("Прочитай заметку x.txt", approvals)
        self.assertEqual(approvals.call_args.args[2], "private")
        self.server.send.assert_not_called()
        self.assertNotIn("private", str(self.events))
        self.server.close.assert_called_once()

    def test_edit_approval_and_backup(self):
        path = self.notes / "x.txt"
        path.write_bytes(b"one")
        self.server.receive.side_effect = [
            self.call("edit_file", filename="x.txt", old="one", new="two")
        ] * 2 + [
            {"method": "item/agentMessage/delta", "params": {"delta": "OK"}},
            {"method": "turn/completed", "params": {"turn": {"status": "completed"}}},
        ]
        self.request("Замени one на two в файле x.txt", Mock(side_effect=[True, False]))
        self.assertEqual(path.read_bytes(), b"one")
        self.server.send.assert_not_called()
        self.request("Замени one на two в файле x.txt", Mock(side_effect=[True, True]))
        self.assertEqual(path.read_bytes(), b"two")
        self.assertEqual(next((self.home / "backups").iterdir()).read_bytes(), b"one")
        self.assertNotIn(str(path), str(self.server.send.call_args))

    def test_four_step_limit(self):
        self.server.receive.return_value = self.call("calculate", expression="3+2")
        self.request("Вычисли сумму чисел", lambda *_: True)
        self.assertEqual(self.server.send.call_count, 4)
        self.assertTrue(any(k == "error" for k, _ in self.events))

    def test_missing_isolation_blocks_turn(self):
        session = Mock()
        session.rpc.side_effect = [
            {},
            {"account": {"type": "chatgpt"}},
            {"isolatedDynamicTools": False},
        ]
        with self.assertRaises(c.CloudError):
            ActualServer.start(session, "secret", [])
        self.assertEqual(session.rpc.call_count, 3)
        self.assertNotIn("secret", str(session.rpc.call_args_list))

    def test_offline(self):
        self.factory.side_effect = OSError()
        self.request("Привет", lambda *_: True, False)
        self.assertEqual(self.events[-1][0], "error")


ActualServer = c.Server
