import difflib
from html import escape
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHeaderView,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QWidget,
)

from .theme import Dialog, button, copier, label, layout, note, row


def view(text):
    w = QTextEdit()
    w.setReadOnly(True)
    w.setPlainText(text)
    w.setMinimumHeight(144)
    return w


def visible(line):
    return escape(
        line.replace(" ", "·")
        .replace("\t", "→   ")
        .replace("\r", "␍")
        .replace("\n", "␊")
    )


class DiffPreview(QTabWidget):
    def __init__(self, raw, before, after):
        super().__init__()
        left, right = [s.splitlines(True) for s in (before, after)]
        html = []
        self.changes = []
        plus = minus = 0
        for tag, i, j, k, l in difflib.SequenceMatcher(None, left, right).get_opcodes():
            if tag != "equal":
                self.changes.append(len(html))
                minus += j - i
                plus += l - k

            def lines(seq, start, end, mark, bg, fg):
                for n in range(start, end):
                    html.append(
                        f'<p style="margin:0;white-space:pre;background-color:{bg};color:{fg}">{n + 1:4}  {mark}  {visible(seq[n])}</p>'
                    )

            if tag == "equal":
                lines(left, i, j, " ", "#ffffff", "#526d69")
            else:
                lines(left, i, j, "−", "#fdecec", "#991b1b")
                lines(right, k, l, "+", "#e7f7ed", "#166534")
        self.diff = view("")
        self.diff.setStyleSheet("font:14px Consolas;background:white")
        self.diff.setHtml("".join(html))
        self.index = -1
        self.addTab(self.diff, f"Было −{minus}   Стало +{plus}")
        for name, text in [
            ("Было", before),
            ("Станет", after),
            ("Технический diff", str(raw)),
        ]:
            self.addTab(view(text), name)
        self.jump()

    def jump(self):
        if self.changes:
            self.setCurrentIndex(0)
            self.index = (self.index + 1) % len(self.changes)
            self.diff.setTextCursor(
                QTextCursor(
                    self.diff.document().findBlockByNumber(self.changes[self.index])
                )
            )
            self.diff.ensureCursorVisible()


COLORS = ("#087565", "#d49a32", "#3d73b6", "#9a679d", "#45ada1", "#c76745")


class ChartPreview(QWidget):
    def __init__(self, data):
        super().__init__()
        self.values = [float(line[1]) for line in data["rows"][1:]]
        self.pie = data["chart"] == "pie"
        self.setMinimumSize(178, 165)
        self.setToolTip(
            "Схема по выбранным данным. Оформление в Excel может отличаться."
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        w, h = self.width() - 16, self.height() - 16
        painter.translate(8, 8)
        if self.pie:
            size = min(w, h)
            rect = QRectF((w - size) / 2, (h - size) / 2, size, size)
            start = 90 * 16
            total = sum(self.values)
            for i, v in enumerate(self.values):
                painter.setBrush(QColor(COLORS[i % len(COLORS)]))
                angle = round(5760 * v / total)
                painter.drawPie(rect, start, -angle)
                start -= angle
        else:
            top = max(0, max(self.values))
            scale = h / (top - min(0, min(self.values)) or 1)
            step = w / len(self.values)
            for i, v in enumerate(self.values):
                painter.setBrush(QColor(COLORS[i % len(COLORS)]))
                painter.drawRect(
                    QRectF(
                        step * (i + 0.1),
                        (top - max(v, 0)) * scale,
                        step * 0.8,
                        abs(v) * scale,
                    )
                )
            painter.setPen(QColor("#526d69"))
            painter.drawLine(0, int(top * scale), w, int(top * scale))
        painter.end()


def table(data):
    from openpyxl.utils import get_column_letter

    rows = data["rows"]
    n = max(map(len, rows))
    w = QTableWidget(len(rows), n)
    edit = "address" in data
    w.setHorizontalHeaderLabels(
        ["Было", "Станет"] if edit else [get_column_letter(i + 1) for i in range(n)]
    )
    w.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.setMinimumHeight(80 if edit else 160)
    if edit:
        w.verticalHeader().hide()
    for i, values in enumerate(rows):
        for j, value in enumerate(values):
            cell = QTableWidgetItem(
                str(value) if value is not None else ("пусто" if edit else "")
            )
            cell.setToolTip(cell.text())
            if edit and isinstance(value, (int, float)):
                cell.setText(
                    f"{value:,}".replace(",", " ").replace(".", ",")
                    + (" ₽" if data.get("rubles") else "")
                )
                cell.setTextAlignment(Qt.AlignCenter)
            if data.get("chart") and i and j == 0:
                cell.setData(Qt.DecorationRole, QColor(COLORS[(i - 1) % len(COLORS)]))
            w.setItem(i, j, cell)
            if i % 2 == 0 and i > 0:
                cell.setBackground(QColor("#eff7f4"))
            if i == 0:
                cell.setBackground(QColor("#fdecec" if edit and not j else "#d6f3e8"))
    w.horizontalHeader().setMinimumSectionSize(112)
    w.horizontalHeader().setMaximumSectionSize(520)
    w.resizeColumnsToContents()
    if edit or data.get("chart"):
        w.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    w.resizeRowsToContents()
    if edit:
        w.setRowHeight(0, max(52, w.rowHeight(0)))
        w.setFixedHeight(w.horizontalHeader().height() + w.rowHeight(0) + 4)
    return w


class Approval(Dialog):
    def __init__(self, parent, info, agent=True):
        title, target, preview, notice = info
        creating = title.startswith("Создать")
        editing = title.startswith(
            ("Изменить", "Добавить диаграмму", "Оформить таблицу")
        )
        fields = getattr(preview, "details", {})
        action = (
            "Применить изменения"
            if editing
            else "Создать документ"
            if creating and title != "Создать файл"
            else "Отправить запрос"
            if title == "Поиск в интернете"
            else title
        )
        super().__init__(
            parent,
            title,
            action,
            720 if creating or editing else 600,
            512 if "address" in fields else 600 if creating or editing else 528,
            title == "Закрыть окно",
        )
        self.data = getattr(preview, "details", {})
        data = self.data
        box = self.box
        box.addWidget(label("ПОДТВЕРЖДЕНИЕ ДЕЙСТВИЯ", 12, "#087565", 700))
        path = (
            str(preview)
            if title in ("Открыть документ", "Запустить программу", "Открыть сайт")
            else target
        )
        if creating or editing:
            box.addWidget(note(Path(target).name))
        field = QLineEdit(target)
        field.setReadOnly(True)
        field.setToolTip(target)
        field.setCursorPosition(0)
        row(box, field, copier(path))
        if (creating or editing) and "onedrive" in target.lower():
            notice += " · Возможна синхронизация с OneDrive."
        if "target" in data:
            box.addWidget(note(data["target"]))
        if "programs" in data:
            self.choice = QComboBox()
            self.choice.setSizeAdjustPolicy(
                QComboBox.AdjustToMinimumContentsLengthWithIcon
            )
            self.choice.setPlaceholderText("Выберите приложение")
            for app in data["programs"]:
                self.choice.addItem(app.name + " · " + app.source + " · " + app.target)
            self.choice.setCurrentIndex(-1)
            self.ok.setText("Далее")
            self.ok.setEnabled(False)
            box.addWidget(self.choice)
            self.choice.currentIndexChanged.connect(self.choose_program)
        if "windows" in data and len(data["windows"]) > 1:
            self.choice = QComboBox()
            self.choice.setSizeAdjustPolicy(
                QComboBox.AdjustToMinimumContentsLengthWithIcon
            )
            self.choice.setPlaceholderText("Выберите окно")
            for hwnd, pid, name in data["windows"]:
                self.choice.addItem(f"{name} · PID {pid} · {hwnd}")
            self.choice.setCurrentIndex(-1)
            self.ok.setEnabled(False)
            box.addWidget(self.choice)
            preview = ""
            self.choice.currentIndexChanged.connect(self.select)
        if "before" in data and editing:
            if "location" in data:
                box.addWidget(
                    note(f"Абзац {data['location']} · Приблизительное отображение Word")
                )
            body = DiffPreview(preview, data["before"], data["after"])
            row(
                box,
                label("· пробел   → табуляция   ␍ CR   ␊ LF", 13, "#526d69"),
                None,
                button("К изменению", body.jump, "ghost"),
            )
        elif "pages" in data:
            box.addWidget(
                note(
                    "PDF · Текст созданных страниц без исходного оформления. Масштаб меняет размер текста."
                )
            )
            body = view("")
            body.setStyleSheet("background:white;padding:16px;font:16px Georgia")
            pages = QComboBox()
            total = data["offset"] + len(data["pages"])
            for number in range(data["offset"] + 1, total + 1):
                pages.addItem(
                    ("Добавить · " if editing else "") + f"Страница {number} из {total}"
                )
            pages.addItem("Исходный текст")

            def display(index):
                body.setPlainText(
                    data["pages"][index] if index < len(data["pages"]) else str(preview)
                )

            pages.currentIndexChanged.connect(display)
            display(0)
            row(
                box,
                pages,
                None,
                button("−", lambda: body.zoomOut(), tip="Уменьшить"),
                button("+", lambda: body.zoomIn(), tip="Увеличить"),
            )
        elif "rows" in data:
            rows = data["rows"]
            if data.get("summary"):
                box.addWidget(note(data["summary"]))
            if data.get("category") is not None or data.get("field"):
                box.addWidget(
                    note(
                        "    /    ".join(
                            f"{key} · {value}"
                            for key, value in (
                                ("Категория", data.get("category")),
                                ("Столбец", data.get("field")),
                            )
                            if value is not None
                        )
                    )
                )
            box.addWidget(
                note(
                    data["sheet"]
                    + "  ·  "
                    + data.get("address", f"{len(rows)} × {max(map(len, rows))}")
                )
            )
            body = table(data)
            if data.get("chart"):
                group = QWidget()
                r = row(layout(group), ChartPreview(data), body)
                r.setStretch(1, 1)
                body = group
        else:
            body = view(str(preview))
            if "windows" in data:
                body.setPlaceholderText(
                    "Здесь появится полный заголовок выбранного окна"
                )
            if creating or editing:
                ext = Path(target).suffix.lower()
                if ext == ".docx":
                    box.addWidget(note("Word · Приблизительное отображение структуры"))
                    parts = str(preview).splitlines()
                    if parts:
                        body.setHtml(
                            "".join(
                                f'<p style="white-space:pre-wrap; font-size:{21 if i == 0 and len(v) < 90 else 15}px">{escape(v)}</p>'
                                for i, v in enumerate(parts)
                            )
                        )
                elif ext == ".pdf":
                    box.addWidget(
                        note(
                            "PDF · Только текст. Разбиение на страницы и оформление могут отличаться."
                        )
                    )
                    body.setStyleSheet(
                        "background:white;padding:20px;font:16px Georgia"
                    )
                elif creating:
                    box.addWidget(
                        note(
                            f"{ext.upper()}  ·  {len(preview.encode())} байт  ·  строк {len(preview.splitlines())}"
                        )
                    )
        self.body = body
        box.addWidget(body, 1)
        box.addWidget(note(notice))
        box.addWidget(
            note(
                "Разрешение действует один раз."
                + (" Отмена остановит весь запрос агента." if agent else "")
            )
        )

    def choose_program(self, index):
        choice = self.data["programs"][index] if index >= 0 else None
        self.data["chosen"] = choice
        self.body.setPlainText(choice.target if choice else "")
        self.ok.setEnabled(bool(choice))

    def select(self, index):
        self.ok.setEnabled(index >= 0)
        self.data["selected"] = self.data["windows"][index] if index >= 0 else None
        self.body.setPlainText(self.data["selected"][2] if index >= 0 else "")
