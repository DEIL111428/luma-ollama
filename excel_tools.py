"""Local, bounded Excel operations. Never evaluate spreadsheet formulas."""

import re
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.chart import BarChart, PieChart, Reference
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.worksheet.table import Table, TableStyleInfo

from review import Preview

LABELS = {
    "excel_sum": "Сумма",
    "excel_max": "Максимум",
    "excel_min": "Минимум",
    "excel_average": "Среднее",
    "excel_analyze": "Анализ Excel",
    "excel_chart": "Диаграмма Excel",
    "excel_edit_cell": "Изменение ячейки Excel",
    "excel_format": "Оформление Excel",
}
CHARTS = {"bar": "Столбчатая", "pie": "Круговая"}
AMOUNT = re.compile(
    r"\b(?:сумма|расходы?|стоимость|цена|сумма расходов|доходы?|затраты|итого|amount|cost|price)\b",
    re.IGNORECASE,
)
TOTALS = {"итог", "итого", "всего", "общая сумма", "total", "grand total"}
MONEY = '#,##0.00" ₽";[Red](#,##0.00" ₽");"–"'
ADDRESS = r"\$?[A-Za-z]{1,3}\$?[1-9]\d{0,6}"
SHEET = r"(?:'[^']+'|[\w.-]+)!"
CELL = rf"(?:{SHEET})?{ADDRESS}"
SPAN = rf"{CELL}(?::{ADDRESS})?"
NUM = r"[+-]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d+)?"


def amount(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    if not isinstance(value, str):
        return None
    value = re.sub(
        r"\s*(?:₽|руб\.?|рублей|рубля|рубль)$", "", value.strip(), flags=re.IGNORECASE
    )
    if not re.fullmatch(NUM, value):
        return None
    return Decimal(re.sub(r"\s", "", value).replace(",", "."))


def fmt(n):
    return f"{n:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00")


def locate(book, reference, *, single=False):
    name, _, ref = reference.strip().rpartition("!")
    if name:
        key = name.strip().strip("'").casefold()
        sheet = next((ws for ws in book.worksheets if ws.title.casefold() == key), None)
        if sheet is None:
            raise ValueError("Лист не найден. Проверьте его название.")
    else:
        if len(book.worksheets) != 1:
            raise ValueError(
                "В книге несколько листов. Укажите лист, например Данные!B5."
            )
        sheet = book.worksheets[0]
    if sheet.sheet_state != "visible":
        raise ValueError("Выберите видимый лист.")
    ref = ref.strip().upper().replace("В", "B")
    if not ref and not single:
        return sheet, ""
    if not re.fullmatch(ADDRESS if single else rf"{ADDRESS}(?::{ADDRESS})?", ref):
        raise ValueError(
            "Укажите одну ячейку, например Данные!B5."
            if single
            else "Укажите диапазон вида Данные!B2:B6."
        )
    ref = ref.replace("$", "")
    a, b, c, d = range_boundaries(ref)
    if not (a <= c <= 16384 and b <= d <= 1048576 and (c - a + 1) * (d - b + 1) <= 200):
        raise ValueError("Проверьте адрес и ограничение в 200 ячеек.")
    return sheet, ref


def is_total(ws, r):
    return str(ws.cell(r, 1).value).strip().lower().rstrip(":") in TOTALS


def select(ws, ref):
    if ref:
        a, start, c, end = range_boundaries(ref)
    else:
        a, start, c, end = 1, 1, ws.max_column, ws.max_row
        if c * end > 200:
            raise ValueError("Укажите диапазон до 200 ячеек, например B2:B100.")
    if a == c:
        col = a
    else:
        candidates = [
            j for j in range(a, c + 1) if AMOUNT.search(str(ws.cell(1, j).value or ""))
        ]
        if not candidates:
            candidates = [
                j
                for j in range(a, c + 1)
                if any(
                    amount(ws.cell(i, j).value) is not None
                    for i in range(start, end + 1)
                )
            ]
        if len(candidates) != 1:
            raise ValueError("Укажите один числовой столбец, например B2:B6.")
        col = candidates[0]
    if (
        start == 1
        and ws.cell(1, col).data_type not in ("f", "e")
        and amount(ws.cell(1, col).value) is None
    ):
        start += 1
    while end >= start and (is_total(ws, end) or ws.cell(end, col).value is None):
        end -= 1
    rows = []
    for i in range(start, end + 1):
        if is_total(ws, i):
            continue
        cell = ws.cell(i, col)
        if cell.value is None:
            continue
        n = amount(cell.value)
        if cell.data_type in ("f", "e") or n is None:
            raise ValueError(
                f"{cell.coordinate} содержит формулу, ошибку или нечисловое значение. Уточните диапазон."
            )
        label = ws.cell(i, 1).value if col > 1 else None
        rows.append((i, str(label or cell.coordinate), n))
    if not rows:
        raise ValueError("Нет числовых значений в выбранном диапазоне.")
    return col, rows


def report(src, kind, ref, income=""):
    book = load_workbook(src, read_only=True, keep_links=False)
    try:
        sheet, ref = locate(book, ref)
        # Materialize the bounded cells once, including labels from column A.
        from openpyxl import Workbook

        ws = Workbook().active
        if ref:
            a, b, c, d = range_boundaries(ref)
        else:
            a, b, c, d = 1, 1, sheet.max_column or 0, sheet.max_row or 0
            if not c or not d or c * d > 200:
                raise ValueError("Укажите диапазон до 200 ячеек, например B2:B100.")
        for left, right in [(a, c)] + ([(1, 1)] if a > 1 else []):
            for r, line in enumerate(
                sheet.iter_rows(min_row=b, max_row=d, min_col=left, max_col=right), b
            ):
                for j, item in enumerate(line, left):
                    ws.cell(r, j).value = item.value
        col, rows = select(ws, ref)
        letter = get_column_letter(col)
        title = sheet.title
        header = str(sheet.cell(1, col).value or "")
        category = str(sheet.cell(1, 1).value or "")
    finally:
        book.close()
    total = sum(v for _, _, v in rows)
    unit = (
        " ₽"
        if income
        or re.search(r"руб|₽", header, re.IGNORECASE)
        or (header.casefold() == "сумма" and category.casefold() == "категория")
        else ""
    )
    lines = [
        f"{title} · {letter}{rows[0][0]}:{letter}{rows[-1][0]} · значений {len(rows)}"
    ]

    def extreme(label, fn):
        value = fn(v for _, _, v in rows)
        names = ", ".join(f"{name} ({letter}{i})" for i, name, v in rows if v == value)
        return f"{label} — {names}: {fmt(value)}{unit}"

    if kind in ("excel_sum", "excel_analyze"):
        lines.append(f"Сумма — {fmt(total)}{unit}")
    if kind in ("excel_max", "excel_analyze"):
        lines.append(extreme("Максимум", max))
    if kind in ("excel_min", "excel_analyze"):
        lines.append(extreme("Минимум", min))
    if kind in ("excel_average", "excel_analyze"):
        lines.append(f"Среднее — {fmt(total / len(rows))}{unit}")
    if income:
        budget = amount(income)
        if budget is None:
            raise ValueError("Укажите числовой доход.")
        result = "Остаток" if budget >= total else "Дефицит"
        lines.append(
            f"{result} при доходе {fmt(budget)} ₽ — {fmt(abs(budget - total))} ₽"
        )
    return "\n\n".join(lines)


def decorate(ws, col, end, rubles=True):
    letter = get_column_letter(col)
    if (
        ws.protection.sheet
        or ws.tables
        or ws.merged_cells.ranges
        or ws.max_column > 40
        or ws.max_row > 500
    ):
        raise ValueError(
            "Оформление доступно для простой таблицы без объединений и защиты."
        )
    headers = [str(c.value or "").strip().casefold() for c in ws[1]]
    if (
        not all(headers)
        or len(set(headers)) != len(headers)
        or not all(c.data_type == "s" for c in ws[1])
    ):
        raise ValueError("Первая строка должна содержать уникальные заголовки.")
    if (
        end != ws.max_row
        or col == 1
        or any(
            ws.cell(i, col).data_type != "n" or ws.cell(i, col).value is None
            for i in range(2, end + 1)
        )
    ):
        raise ValueError(
            "Для итога нужен непрерывный числовой столбец со второй строки без готового итога."
        )
    last = get_column_letter(ws.max_column)
    existing = {
        key.casefold() for sheet in ws.parent.worksheets for key in sheet.tables
    }
    table_name = next(
        "LumaData" + str(i)
        for i in range(1, len(existing) + 2)
        if "lumadata" + str(i) not in existing
    )
    table = Table(displayName=table_name, ref=f"A1:{last}{end}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium4", showRowStripes=True)
    ws.auto_filter.ref = None
    ws.add_table(table)
    ws.cell(end + 1, 1, "Итого")
    ws.cell(end + 1, col, f"=SUM({letter}2:{letter}{end})")
    for cell in ws[end + 1]:
        cell.fill = PatternFill("solid", fgColor="D9F3EA")
        cell.font = Font(name="Calibri", bold=True, color="135653")
    if rubles:
        for i in range(2, end + 2):
            ws.cell(i, col).number_format = MONEY
    ws.column_dimensions[letter].width = max(20, ws.column_dimensions[letter].width)
    ws.freeze_panes = "A2"


def style_new(ws):
    if ws.max_row < 3 or ws.max_column * (ws.max_row + 1) > 200:
        return False
    cols = [c.column for c in ws[1] if AMOUNT.search(str(c.value or ""))]
    if len(cols) != 1 or any(is_total(ws, i) for i in range(2, ws.max_row + 1)):
        return False
    col = cols[0]
    label = str(ws.cell(1, col).value)
    if re.search(r"usd|eur|доллар|евро|\$|€", label, re.IGNORECASE):
        return False
    if not re.search(r"руб|₽|расход", label, re.IGNORECASE) and not re.search(
        r"категори|статья", str(ws["A1"].value), re.IGNORECASE
    ):
        return False
    try:
        decorate(ws, col, ws.max_row)
    except ValueError:
        return False
    return True


def modify(src, kind, ref, chart_type):
    book = load_workbook(src)
    try:
        ws, ref = locate(book, ref)
        if ws.protection.sheet:
            raise ValueError("Лист защищён.")
        col, rows = select(ws, ref)
        letter = get_column_letter(col)
        start, end = rows[0][0], rows[-1][0]
        address = f"{letter}{start}:{letter}{end}"
        if len(rows) != end - start + 1 or any(
            ws.cell(r, col).data_type != "n" for r, _, _ in rows
        ):
            raise ValueError("Нужны непрерывные числовые данные без пустых строк.")
        if kind == "excel_format":
            if start != 2 or (ws.max_row + 1) * ws.max_column > 200:
                raise ValueError(
                    "Для оформления выберите столбец простой таблицы до 200 ячеек со второй строки."
                )
            decorate(ws, col, end)
            description = f"Денежный формат ₽, чередование строк и итог в {letter}{end + 1} · {fmt(sum(v for _, _, v in rows))} ₽"
        else:
            if chart_type not in CHARTS:
                raise ValueError("Выберите столбчатую или круговую диаграмму.")
            if chart_type == "pie" and (
                min(v for _, _, v in rows) < 0 or not any(v for _, _, v in rows)
            ):
                raise ValueError(
                    "Круговая диаграмма требует неотрицательных значений с ненулевой суммой."
                )
            chart = PieChart() if chart_type == "pie" else BarChart()
            if chart_type == "bar":
                chart.type = "col"
            chart.title = (
                str(ws.cell(1, col).value or address) if start > 1 else address
            )
            chart.add_data(Reference(ws, min_col=col, min_row=start, max_row=end))
            if col > 1:
                chart.set_categories(
                    Reference(ws, min_col=1, min_row=start, max_row=end)
                )
            if chart_type == "bar":
                chart.legend = None
            anchor = f"{get_column_letter(min(ws.max_column + 2, 16384))}{2 + len(ws._charts) * 18}"
            ws.add_chart(chart, anchor)
            description = (
                f"{CHARTS[chart_type]} диаграмма · {address} · позиция {anchor}"
            )
        preview = Preview(
            description,
            sheet=ws.title,
            summary=description,
            chart=chart_type if kind == "excel_chart" else None,
            rows=[["Категория / ячейка", "Значение"]]
            + [[name, v] for _, name, v in rows],
        )
        buf = BytesIO()
        book.save(buf)
        return buf.getvalue(), preview
    finally:
        book.close()
