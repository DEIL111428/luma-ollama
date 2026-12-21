import os
import re
from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QTimer
from PySide6.QtWidgets import QComboBox, QLineEdit, QTabWidget, QTextEdit, QWidget

import actions
import engine as e
from source_files import FORMATS

from .composer import SourceEdit
from .programs import ProgramPicker
from .theme import Dialog, button, layout, note, row


def combo(*items):
    w = QComboBox()
    w.addItems(items)
    w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(12)
    return w


def field(hint):
    w = QLineEdit()
    w.setPlaceholderText(hint)
    w.setAccessibleName(hint)
    return w


class ToolsPanel(Dialog):
    def __init__(self, parent):
        super().__init__(parent, "Инструменты", "Вставить запрос", 660, 644)
        self.box.addWidget(
            note("Проверьте запрос в поле ввода перед отправкой агенту.")
        )
        self.tabs = QTabWidget()
        self.box.addWidget(self.tabs, 1)

        def page(title):
            w = QWidget()
            self.tabs.addTab(w, title)
            return layout(w, pad=16, gap=12)

        doc = page("Документы")
        self.op = combo(
            "Прочитать документ",
            "Создать документ",
            "Изменить документ",
            "Открыть в Windows",
        )
        row(doc, self.op, button("Открыть папку", self.folder, "ghost"))
        self.files = combo()
        doc.addWidget(self.files)
        self.path = note("")
        doc.addWidget(self.path)
        self.name = field("Имя без расширения")
        self.fmt = combo("TXT", "MD", "DOCX", "XLSX", "PDF")
        row(doc, self.name, self.fmt)
        self.excel = combo(
            "Прочитать диапазон",
            "Анализ Excel",
            "Сумма",
            "Максимум",
            "Минимум",
            "Среднее",
            "Столбчатая диаграмма",
            "Круговая диаграмма",
            "Оформить расходы и добавить итог",
        )
        doc.addWidget(self.excel)
        self.part = field("")
        doc.addWidget(self.part)
        self.hint = note("")
        doc.addWidget(self.hint)
        self.content = QTextEdit()
        self.content.setAcceptRichText(False)
        self.content.setMinimumHeight(90)
        doc.addWidget(self.content)
        doc.addStretch()
        web = page("Интернет")
        self.net = combo("Веб-поиск", "Открыть сайт")
        web.addWidget(self.net)
        self.query = field("Поисковый запрос")
        self.url = field("https://example.com")
        web.addWidget(self.query)
        web.addWidget(self.url)
        self.online = note("")
        web.addWidget(self.online)
        web.addStretch()
        apps = page("Программы")
        self.picker = ProgramPicker(parent.inventory)
        apps.addWidget(self.picker)
        self.picker.changed.connect(self.validate)
        code = page("Исходный код")
        self.source_name = field("Имя без расширения")
        self.language = combo(*[suffix.upper() for suffix in FORMATS])
        row(code, self.source_name, self.language)
        self.source_input = SourceEdit()
        self.source_input.setAcceptRichText(False)
        self.source_input.setPlaceholderText("Вставьте готовый код…")
        self.source_input.setStyleSheet("font:14px Consolas")
        self.source_input.setMinimumHeight(140)
        code.addWidget(self.source_input, 1)
        code.addWidget(
            note(
                "Имя, папку и точное содержимое можно проверить перед созданием. Код не будет выполняться."
            )
        )
        self.source_name.textChanged.connect(self.validate)
        self.source_input.textChanged.connect(self.validate)
        self.language.currentIndexChanged.connect(self.validate)
        self.error = note("")
        self.error.setStyleSheet("color:#b42318")
        self.box.addWidget(self.error)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.reload)
        self.watch = QFileSystemWatcher(self)
        self.watch.directoryChanged.connect(lambda: self.delay.start(240))
        self.reload()
        for w in (
            self.excel,
            self.fmt,
            self.files,
            self.op,
            self.net,
            self.tabs,
        ):
            w.currentChanged.connect(
                self.update_form
            ) if w == self.tabs else w.currentIndexChanged.connect(self.update_form)
        for w in (self.name, self.part, self.content, self.query, self.url):
            w.textChanged.connect(self.validate)
        self.op.currentIndexChanged.connect(self.part.clear)
        self.files.currentIndexChanged.connect(self.part.clear)
        self.update_form()

    def event(self, event):
        if event.type() == QEvent.WindowActivate and hasattr(self, "watch"):
            self.reload()
        return super().event(event)

    def folder(self):
        try:
            if e.NOTES.is_symlink() or e.NOTES.is_junction():
                raise ValueError("Ссылки запрещены")
            os.startfile(e.NOTES)
        except (ValueError, OSError) as ex:
            self.error.setText(str(ex))

    def reload(self):
        if (
            not self.watch.directories()
            and e.NOTES.is_dir()
            and not e.NOTES.is_symlink()
            and not e.NOTES.is_junction()
        ):
            self.watch.addPath(str(e.NOTES))
        try:
            files = sorted(e.notes(), key=str.casefold)
        except OSError:
            files = []
        current = self.files.currentText()
        self.files.blockSignals(True)
        self.files.clear()
        self.files.addItems(files)
        if current:
            self.files.setCurrentIndex(self.files.findText(current))
        self.files.blockSignals(False)
        self.update_form()

    def update_form(self):
        op = self.op.currentIndex()
        name = self.files.currentText()
        ext = Path(name).suffix.lower()
        create = op == 1
        edit = op == 2
        read = op == 0
        self.excel.setVisible(read and ext == ".xlsx")
        self.name.setVisible(create)
        self.fmt.setVisible(create)
        self.files.setVisible(not create and bool(self.files.count()))
        self.path.setText(
            str(e.NOTES)
            if create
            else str(e.NOTES / name)
            if name
            else "Выберите документ"
            if self.files.count()
            else "В папке пока нет документов\nДобавьте поддерживаемый файл в папку notes."
        )
        self.files.setToolTip(self.path.text())
        self.path.setToolTip(self.path.text())
        self.path.setMinimumWidth(0)
        self.content.setVisible(create or edit)
        self.content.setPlaceholderText(
            "Опишите содержимое документа"
            if create
            else "Новое значение"
            if ext == ".xlsx"
            else "Опишите нужные изменения или текст для добавления"
        )
        guide = {
            ".xlsx": "Лист и диапазон · до 200 ячеек, до 1000 символов",
            ".docx": "Номер фрагмента · по 1000 символов",
            ".pdf": "Номер страницы · до 1000 символов",
        }
        part = (read and ext in guide) or (edit and ext == ".xlsx")
        self.part.setVisible(part)
        self.part.setPlaceholderText(
            ("Данные!B2" if edit else "Данные!A1:C10") if ext == ".xlsx" else "1"
        )
        hint = (
            guide.get(ext, "Заметка UTF-8 · до 1200 символов")
            if read
            else "Откроется в стандартной программе Windows."
        )
        if edit:
            hint = (
                "Только добавление страниц в конец PDF"
                if ext == ".pdf"
                else "Лист и адрес ячейки"
                if ext == ".xlsx"
                else "Замена одного фрагмента или добавление в конец"
            )
        if create:
            hint = "Новый файл будет сохранён в notes."
        if read and ext == ".xlsx" and self.excel.currentIndex():
            self.part.setPlaceholderText("Например, Данные!B2:B6")
            hint = "Оставьте поле пустым для автоматического выбора столбца. До 200 ячеек. Формулы не вычисляются."
            if self.excel.currentIndex() >= 6:
                hint += (
                    " Изменения потребуют подтверждения. Сохранится резервная копия."
                )
        if create and self.fmt.currentText() == "XLSX":
            hint += " Для таблиц «Категория / Сумма» доступны рубли, чередование строк и итог."
        self.hint.setText(hint if name or create else "")
        site = self.net.currentIndex() == 1
        self.query.setVisible(not site)
        self.url.setVisible(site)
        self.online.setText(
            "HTTPS-сайт откроется в браузере по умолчанию после подтверждения."
            if site
            else "После подтверждения текст получит DuckDuckGo или резервный поисковик Bing. Не указывайте личные данные."
        )
        self.validate()

    def request(self) -> str:
        if self.tabs.currentIndex() == 3:
            name = self.source_name.text().strip()
            if not re.fullmatch(r"[\w][\w. ()-]{0,110}", name) or ".." in name:
                raise ValueError("Укажите имя файла без пути.")
            code = self.source_input.source_text()
            if not code.strip():
                raise ValueError("Вставьте код.")
            suffix = self.language.currentText().lower()
            return f"Сохрани файл «{name}.{suffix}» дословно с кодом:\n" + code
        if self.tabs.currentIndex() == 1:
            if self.net.currentIndex():
                return (
                    "Открой сайт "
                    + actions.desktop.https_url(self.url.text())
                    + " в браузере"
                )
            query = self.query.text().strip()
            if not 1 <= len(query) <= 200 or not query.isprintable():
                raise ValueError("Введите запрос до 200 символов.")
            return "Найди в интернете: " + query
        if self.tabs.currentIndex() == 2:
            return self.picker.request()
        op = self.op.currentIndex()
        name = self.files.currentText()
        part = self.part.text().strip()
        text = self.content.toPlainText().strip()
        if op == 1:
            if not self.name.text().strip():
                raise ValueError("Введите имя файла.")
            name = self.name.text().strip() + "." + self.fmt.currentText().lower()
            if actions.target(e.NOTES, name).exists():
                raise ValueError("Такой файл уже существует.")
        elif not name or not actions.target(e.NOTES, name).is_file():
            raise ValueError("Выберите существующий файл.")
        ext = Path(name).suffix.lower()
        if op == 3:
            if ext not in actions.office.EXT:
                raise ValueError("Открытие доступно для Word, Excel и PDF.")
            return f"Открой документ {name} в Windows"
        excel_mode = ext == ".xlsx" and op == 0 and self.excel.currentIndex()
        if ext == ".xlsx" and op != 1 and (part or not excel_mode):
            from openpyxl.utils import range_boundaries

            sheet, _, ref = part.rpartition("!")
            if (
                (not sheet and not excel_mode and op != 2)
                or not re.fullmatch(
                    r"[A-Za-z]{1,3}[1-9]\d{0,6}(:[A-Za-z]{1,3}[1-9]\d{0,6})?", ref
                )
                or (op == 2 and ":" in ref)
            ):
                raise ValueError("Укажите лист и адрес по образцу.")
            a, b, c, d = range_boundaries(ref)
            if not (
                a <= c <= 16384
                and b <= d <= 1048576
                and (c - a + 1) * (d - b + 1) <= 200
            ):
                raise ValueError("Проверьте границы диапазона и лимит 200 ячеек.")
        if excel_mode:
            verb = (
                "",
                "Проанализируй",
                "Вычисли сумму",
                "Найди максимум",
                "Найди минимум",
                "Вычисли среднее",
                "Построй столбчатую диаграмму",
                "Построй круговую диаграмму",
                "Оформи расходы и добавь итог",
            )[excel_mode]
            if part and " " in sheet:
                part = f"'{sheet}'!{ref}"
            return f"{verb} в файле «{name}»" + (f", диапазон {part}" if part else "")
        if op == 0:
            if ext in (".docx", ".pdf"):
                part = part or "1"
                if not re.fullmatch("[1-9][0-9]{0,6}", part):
                    raise ValueError("Номер должен быть целым и положительным.")
            return (
                f"Прочитай документ {name}"
                + (
                    f" (part={part})"
                    if ext in actions.office.EXT
                    else " через read_note"
                )
                + " и кратко перескажи содержимое."
            )
        if not text:
            raise ValueError("Опишите содержимое.")
        if op == 1:
            return f"Создай файл {name}: {text}"
        if ext == ".pdf":
            return f"Добавь страницы в конец файла {name}: {text}"
        if ext == ".xlsx":
            if " " in sheet:
                part = f"'{sheet}'!{ref}"
            return f"Измени файл «{name}», ячейка {part}: {text}"
        return f"Измени файл {name}: {text}"

    def validate(self):
        try:
            self.request()
        except (ValueError, OSError) as exc:
            self.error.setText(
                ""
                if self.tabs.currentIndex() == 0
                and not self.files.count()
                and self.op.currentIndex() != 1
                else str(exc)
            )
            self.ok.setEnabled(False)
        else:
            self.error.clear()
            self.ok.setEnabled(True)

    def apply(self):
        self.validate()
        if self.ok.isEnabled():
            try:
                self.value = self.request()
            except (ValueError, OSError) as exc:
                self.error.setText(str(exc))
                self.ok.setEnabled(False)
                return
            self.accept()
