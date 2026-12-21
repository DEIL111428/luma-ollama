"""Regression tests for the Russian prompts, XLSX round trips and write guards."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import actions
import engine
import excel_commands

ROWS = [
    ["Категория", "Сумма", "Комментарий"],
    ["Питание", 15000, "Продукты"],
    ["Транспорт", 5000, "Метро"],
    ["Связь", 3000, "Телефон"],
    ["Развлечения", 8000, "Кино"],
    ["Обучение", 12000, "Курсы"],
]
ANALYSIS = "Прочитай файл Бюджет.xlsx, вычисли общую сумму расходов с помощью калькулятора и определи самую затратную категорию."
EDIT = "Измени в файле Бюджет.xlsx значение ячейки B5 на 2500."


class ExcelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.backups = self.root / "backups"
        self.path = self.root / "Бюджет.xlsx"
        self.enterContext(patch.object(engine, "NOTES", self.root))
        self.enterContext(patch.object(engine, "HOME", self.root))
        self.net = self.enterContext(
            patch.object(
                engine, "api", side_effect=AssertionError("unexpected model call")
            )
        )
        self.previews = []
        self.data(ROWS)

    def data(self, rows):
        book = Workbook()
        sheet = book.active
        sheet.title = "Данные"
        for row in rows:
            sheet.append(row)
        book.save(self.path)
        book.close()

    def approve(self, *info):
        self.previews.append(info[2].details)
        return True

    def run_command(self, text, allow=None):
        events = []
        engine.generate(
            engine.DEFAULT,
            [{"role": "user", "content": text}],
            True,
            lambda *ev: events.append(ev),
            lambda: False,
            allow or self.approve,
        )
        self.net.assert_not_called()
        return " ".join(str(v) for k, v in events if k in ("text", "step"))

    def test_prompts(self):
        before = self.path.read_bytes()
        output = self.run_command(ANALYSIS)
        for fragment in (
            "43 000",
            "Питание (B2): 15 000",
            "Связь (B4): 3 000",
            "8 600",
        ):
            self.assertIn(fragment, output)
        self.assertFalse(self.previews)
        self.assertIn("2500", self.run_command(EDIT))
        self.assertEqual(self.previews[0]["category"], "Развлечения")
        self.assertEqual(self.previews[0]["rows"], [[8000, 2500]])
        self.assertEqual(next(self.backups.iterdir()).read_bytes(), before)
        self.assertEqual(load_workbook(self.path).active["B5"].value, 2500)
        result = self.run_command(
            "Прочитай обновлённый файл Бюджет.xlsx и рассчитай, сколько денег останется при ежемесячном доходе 40 000 рублей."
        )
        self.assertIn("37 500", result)
        self.assertIn("2 500 ₽", result)

    def test_edit_formats(self):
        for cmd in [
            "Измени ячейку B5 на 2500 в файле Бюджет.xlsx",
            "Измени файл «Бюджет.xlsx», ячейка Данные!B5: 2500",
            "Измени в файле Бюджет.xlsx ячейку В5 на 2 500 ₽.",
            "Замени B5 в Бюджет.xlsx на 2500.",
        ]:
            name, args = excel_commands.request(cmd)
            self.assertEqual(name, "excel_edit_cell")
            self.assertEqual(args["value"], "2500")
            self.assertTrue(args["address"].endswith("B5"))

    def test_ranges(self):
        for key, expected in [
            ("Сумма", "16 000"),
            ("Минимум", "Связь"),
            ("Максимум", "Развлечения"),
            ("Среднее", "5 333,33"),
        ]:
            self.assertIn(
                expected, self.run_command(f"{key} в Бюджет.xlsx Данные!B3:B5")
            )

    def test_new_budget(self):
        self.path.unlink()
        actions.execute(
            "create_file",
            {
                "filename": self.path.name,
                "content": "\n".join(";".join(map(str, row)) for row in ROWS),
            },
            self.root,
            self.backups,
            self.approve,
            None,
        )
        book = load_workbook(self.path)
        sheet = book.active
        self.assertEqual(sheet["B7"].value, "=SUM(B2:B6)")
        self.assertIn("₽", sheet["B2"].number_format)
        self.assertTrue(next(iter(sheet.tables.values())).tableStyleInfo.showRowStripes)
        self.assertEqual(self.previews[0]["rows"][-1][1], "=SUM(B2:B6)")
        self.assertIn("43 000", self.run_command(ANALYSIS))
        self.run_command(EDIT)
        self.assertIn("37 500", self.run_command(ANALYSIS))
        self.assertEqual(load_workbook(self.path).active["B7"].value, "=SUM(B2:B6)")

    def test_chart_and_format(self):
        for cmd in [
            "Оформи расходы в Бюджет.xlsx",
            "Добавь столбчатую диаграмму в Бюджет.xlsx",
            "Построй круговую диаграмму в Бюджет.xlsx",
        ]:
            before = self.path.read_bytes()
            self.assertIn("Копия", self.run_command(cmd))
            self.assertIn(before, [f.read_bytes() for f in self.backups.iterdir()])
        sheet = load_workbook(self.path).active
        self.assertEqual(len(sheet._charts), 2)
        for ch in sheet._charts:
            self.assertIn("$B$2:$B$6", ch.series[0].val.numRef.f)
            self.assertIn("$A$2:$A$6", ch.series[0].cat.numRef.f)

    def test_deny(self):
        before = self.path.read_bytes()
        for cmd in [EDIT, "Построй диаграмму в Бюджет.xlsx", "Оформи Бюджет.xlsx"]:
            self.assertIn("cancel", self.run_command(cmd, lambda *_: False))
            self.assertEqual(before, self.path.read_bytes())
        self.assertFalse(self.backups.exists())

    def test_conflict(self):
        def replace(*_):
            self.path.write_bytes(b"other")
            return True

        self.assertIn("изменён", self.run_command(EDIT, replace))
        self.assertEqual(self.path.read_bytes(), b"other")

    def test_multiple_sheets(self):
        book = load_workbook(self.path)
        book.create_sheet("Лист два")["B5"] = 7
        book.save(self.path)
        self.assertIn("несколько листов", self.run_command(EDIT))
        self.assertIn(
            "2500",
            self.run_command("Измени файл «Бюджет.xlsx», ячейка 'Лист два'!B5: 2500"),
        )
        updated = load_workbook(self.path)
        self.assertEqual(updated["Лист два"]["B5"].value, 2500)
        self.assertEqual(updated.active["B5"].value, 8000)

    def test_bounds_and_formulas(self):
        for ref in ["B1:B201", "XFE2", "B1048577"]:
            self.assertIn("error", self.run_command(f"Сумма в Бюджет.xlsx {ref}"))
        self.data([["Категория", "Сумма"], ["Строка", "=1+1"]])
        self.assertIn("формул", self.run_command(ANALYSIS))
        self.assertIn("формул", self.run_command("Измени B2 на 3 в файле Бюджет.xlsx"))
        self.assertFalse(self.previews)

    def test_number_text_and_ties(self):
        self.data(
            [
                ["Категория", "Сумма"],
                ["А", "1 200,50 ₽"],
                ["Б", 1200.5],
                ["В", 0],
                ["Г", -200],
                ["Итого", 2201],
            ]
        )
        result = self.run_command(ANALYSIS)
        for piece in ("2 201", "А (B2), Б (B3)", "Г (B5): -200", "550,25"):
            self.assertIn(piece, result)

    def test_malformed(self):
        for cmd in [
            "Измени ячейку B5:B8 на 10 в файле Бюджет.xlsx",
            "Измени ячейку в файле Бюджет.xlsx на 10",
        ]:
            self.assertIn("error", self.run_command(cmd))
        self.assertFalse(self.previews)
