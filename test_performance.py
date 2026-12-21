import io
import json
import unittest
from unittest.mock import patch

import engine as e
import routing
from ui.performance import gpu_load


class PerformanceTests(unittest.TestCase):
    def test_isolation(self):
        names = routing.chosen("Прочитай данные в Бюджет.xlsx")
        self.assertIn("document", names)
        self.assertFalse(names & {"launch_app", "open_site", "web_search", "edit_file"})
        self.assertEqual(routing.chosen("Привет"), set())
        self.assertIn("open_site", routing.chosen("Открой сайт example.org"))

    def test_no_model(self):
        for query, result in [
            ("Вычисли 2,5 * (3+1)", "10.0"),
            ("Сколько будет 1+1?", "2"),
        ]:
            events = []
            with patch.object(e, "api") as api:
                e.generate(
                    e.DEFAULT,
                    [{"role": "user", "content": query}],
                    True,
                    lambda *a, events=events: events.append(a),
                    lambda: False,
                )
                api.assert_not_called()
            self.assertIn(("text", result), events)
        self.assertIsNone(routing.simple("1+2 и открой файл"))
        self.assertIsNone(routing.simple("вычисли __import__('os')"))

    def test_no_invented_action(self):
        call = {"function": {"name": "launch_app", "arguments": {"app": "Paint"}}}
        response = io.BytesIO(
            json.dumps({"done": True, "message": {"tool_calls": [call]}}).encode()
        )
        with (
            patch.object(e, "api", return_value=response),
            patch.object(e.actions, "execute") as execute,
        ):
            with self.assertRaisesRegex(RuntimeError, "недоступен"):
                e.generate(
                    e.DEFAULT,
                    [{"role": "user", "content": "Привет"}],
                    True,
                    lambda *a: None,
                    lambda: False,
                )
            execute.assert_not_called()

    def test_history(self):
        history = [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": str(i) + " слово" * 80,
            }
            for i in range(101)
        ]
        saved = json.dumps(history)
        messages, omitted, condensed = e.context_messages(e.DEFAULT, history, True, [])
        self.assertTrue(condensed)
        self.assertGreater(omitted, 0)
        self.assertEqual(messages[1]["role"], "assistant")
        self.assertEqual(messages[2:], history[omitted:])
        self.assertEqual(messages[2]["role"], "user")
        self.assertEqual(json.dumps(history), saved)

    def test_gpu(self):
        self.assertIsNone(gpu_load({}))
        self.assertEqual(
            gpu_load(
                {
                    "pid_1_luid_0_eng_1": 20,
                    "pid_2_luid_0_eng_1": 30,
                    "pid_1_luid_0_eng_2": 45,
                }
            ),
            50,
        )
