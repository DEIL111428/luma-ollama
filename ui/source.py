"""Code cards and an explicit, one-shot save dialog shared by chat and agent."""

import os
import re
import subprocess
from pathlib import Path

import win32api
from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QWidget,
)

import engine as e
from source_files import FORMATS, Source, check_folder, create_new, prepare

from .theme import Dialog, button, confirm, copier, label, layout, note, row

LOCATIONS = {
    "desktop": ("Рабочий стол", QStandardPaths.DesktopLocation),
    "documents": ("Документы", QStandardPaths.DocumentsLocation),
    "downloads": ("Загрузки", QStandardPaths.DownloadLocation),
}


def folders(cfg):
    result = {"notes": ("notes", e.NOTES)}
    for key in cfg.get("source_places", ["desktop"]):
        if key in LOCATIONS:
            title, loc = LOCATIONS[key]
            path = QStandardPaths.writableLocation(loc)
            if path:
                result[key] = (title, Path(path))
    for path in cfg.get("source_dirs", []):
        result[path] = (Path(path).name, Path(path))
    return result


class FolderSettings(QFrame):
    def __init__(self, cfg):
        super().__init__()
        box = layout(self)
        box.addWidget(label("Папки для сохранения кода", 16, "#087565", 600))
        box.addWidget(
            note(
                "Папка notes доступна всегда. Дополнительные папки разрешают только создание новых файлов после подтверждения. Агент не получает доступ к чтению."
            )
        )
        self.options = {}
        for key, (name, loc) in LOCATIONS.items():
            check = QCheckBox(name)
            check.setToolTip(QStandardPaths.writableLocation(loc))
            check.setChecked(key in cfg.get("source_places", ["desktop"]))
            self.options[key] = check
        row(box, *self.options.values(), None)
        self.dirs = QComboBox()
        self.dirs.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.dirs.setMinimumContentsLength(12)
        self.dirs.addItems(cfg.get("source_dirs", []))
        row(
            box,
            self.dirs,
            button("Добавить папку", self.add),
            button(
                "Убрать",
                lambda: self.dirs.removeItem(self.dirs.currentIndex()),
                "ghost",
            ),
        )

    def add(self):
        path = QFileDialog.getExistingDirectory(
            self, "Разрешить сохранение кода", options=QFileDialog.DontResolveSymlinks
        )
        if not path:
            return
        try:
            path = str(check_folder(Path(path)))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Недоступная папка", str(exc))
            return
        if self.dirs.findText(path) < 0:
            self.dirs.addItem(path)
        self.dirs.setCurrentText(path)

    def config(self):
        return {
            "source_places": [key for key, c in self.options.items() if c.isChecked()],
            "source_dirs": [self.dirs.itemText(i) for i in range(self.dirs.count())],
        }


class Highlighter(QSyntaxHighlighter):
    pattern = re.compile(
        r"""(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?P<comment>//.*|#.*)|(?P<markup></?[\w:-]+|[\w-]+(?=\s*:))|(?P<keyword>\b(?:if|else|elif|try|except|return|class|def|import|from|for|while|in|as|with|break|function|const|let|var|int|float|void|public|private|static|new|true|false|True|False|None|null|async|await|raise|pass|print|input)\b)|(?P<number>\b\d+(?:\.\d+)?\b)"""
    )

    def highlightBlock(self, text):
        if len(text) > 12000:
            return
        offset = 0
        previous = 0
        for m in self.pattern.finditer(text):
            offset += sum(ord(c) > 65535 for c in text[previous : m.start()])
            previous = m.start()
            color = {
                "string": "#086555",
                "comment": "#647572",
                "keyword": "#6937a4",
                "number": "#9c4312",
                "markup": "#165795",
            }[m.lastgroup]
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            if m.lastgroup == "keyword":
                fmt.setFontWeight(QFont.DemiBold)
            self.setFormat(m.start() + offset, len(m[0].encode("utf-16-le")) // 2, fmt)


class Gutter(QWidget):
    def paintEvent(self, event):
        editor = self.parent()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#e6efed"))
        painter.setPen(QColor("#526d69"))
        painter.setFont(editor.font())
        block = editor.firstVisibleBlock()
        while block.isValid():
            top = round(
                editor.blockBoundingGeometry(block)
                .translated(editor.contentOffset())
                .top()
            )
            if top >= self.height():
                break
            painter.drawText(
                0,
                top,
                self.width() - 7,
                editor.fontMetrics().height(),
                Qt.AlignRight,
                str(block.blockNumber() + 1),
            )
            block = block.next()
        painter.end()


class CodeView(QPlainTextEdit):
    def __init__(self, code):
        super().__init__()
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setStyleSheet(
            "font:14px Consolas;background:#f3f7f6;border:0;padding:0;selection-background-color:#087565"
        )
        self.setPlainText(code)
        self.gutter = Gutter(self)
        self.margin = 18 + 9 * len(str(self.blockCount()))
        self.setViewportMargins(self.margin, 0, 0, 0)
        self.updateRequest.connect(lambda *_: self.gutter.update())
        self.highlight = Highlighter(self.document())
        self.setMinimumWidth(60)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.gutter.setGeometry(0, 0, self.margin, self.viewport().height())


def fullscreen(parent, code, title):
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    box = layout(dlg, pad=16)
    row(
        box,
        label(title, 16, "#087565", 600),
        None,
        copier(code),
        button("Закрыть", dlg.reject),
    )
    box.addWidget(CodeView(code), 1)
    dlg.setWindowState(Qt.WindowFullScreen)
    dlg.exec()
    dlg.deleteLater()


def extension(lang):
    lang = lang.strip().casefold()
    return next(
        (key for key, val in FORMATS.items() if lang in (key, val.casefold())),
        {"c": "h", "c++": "cpp", "javascript": "js", "typescript": "txt"}.get(
            lang, "txt"
        ),
    )


class CodeCard(QFrame):
    def __init__(self, code, language, name="", location="notes"):
        super().__init__()
        self.code = code
        self.location = location
        self.language = language or "Код"
        self.name = name or "code." + extension(language)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        box = layout(self, gap=4)
        self.view = CodeView("")
        self.save_button = button("Сохранить как…", self.save, "ghost", "save")
        self.caption = label(
            f"{self.language[:20]}  ·  {len(code.splitlines())} стр.",
            13,
            "#087565",
            600,
        )
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        controls = row(
            box,
            self.caption,
            self.save_button,
            button(
                "",
                lambda: fullscreen(self, code, self.name),
                "ghost",
                "expand",
                "На весь экран",
            ),
            copier(code),
        )
        controls.setStretch(0, 1)
        box.addWidget(self.view)
        self.expand = button("", self.toggle, "ghost")
        box.addWidget(self.expand)
        self.expand.setVisible(len(code.splitlines()) > 9)
        self.expanded = True
        self.toggle()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.save_button.setText("Сохранить как…" if self.width() >= 400 else "")

    def toggle(self):
        self.expanded = not self.expanded
        self.expand.setText("Свернуть" if self.expanded else "Показать весь код")
        self.view.setPlainText(
            self.code
            if self.expanded or len(self.code.splitlines()) <= 9
            else "\n".join(self.code.splitlines()[:9])
        )
        self.view.setFixedHeight(
            24 + min(self.view.blockCount(), 80) * self.view.fontMetrics().lineSpacing()
        )
        if self.expanded and self.view.blockCount() > 80:
            self.expand.setText("Свернуть · внутри доступна прокрутка")

    def save(self):
        parent = self.window()
        if getattr(parent, "busy", False):
            parent.toast("Дождитесь завершения ответа")
            return
        path = save_dialog(parent, Source(self.name, self.code, self.location))
        if path:
            dialog = Dialog(parent, "Файл создан", "Готово", 600, 310)
            dialog.cfg = parent.cfg
            dialog.cancel.hide()
            dialog.box.addWidget(ResultCard(path))
            dialog.exec()
            dialog.deleteLater()


class SaveSource(Dialog):
    def __init__(self, parent, source):
        super().__init__(parent, "Сохранить исходный код", "Создать файл", 780, 710)
        self.source = source
        self.saved = None
        self.plan = None
        self.places = folders(parent.cfg)
        self.name = QLineEdit(source.name)
        self.name.setAccessibleName("Имя файла с расширением")
        self.place = QComboBox()
        self.place.setMinimumContentsLength(14)
        self.place.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.place.setPlaceholderText("Выберите папку")
        for key, (title, path) in self.places.items():
            self.place.addItem(title, key)
            self.place.setItemData(self.place.count() - 1, str(path), Qt.ToolTipRole)
        self.place.setCurrentIndex(self.place.findData(source.location))
        row(self.box, self.name, self.place)
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        row(self.box, self.path, copier(self.path.text))
        self.error = note("")
        self.error.setStyleSheet("color:#b42318")
        self.box.addWidget(self.error)
        self.meta = label("", 13, "#087565", 600)
        row(
            self.box,
            self.meta,
            None,
            button(
                "",
                lambda: fullscreen(self, source.code, self.name.text()),
                "ghost",
                "expand",
                "На весь экран",
            ),
            copier(source.code),
        )
        self.view = CodeView(source.code)
        self.view.setMinimumHeight(200)
        self.box.addWidget(self.view, 1)
        self.notice = note("")
        self.box.addWidget(self.notice)
        self.name.textChanged.connect(self.validate)
        self.place.currentIndexChanged.connect(self.validate)
        self.validate()

    def validate(self):
        self.ok.setEnabled(False)
        self.plan = None
        name = self.name.text()
        key = self.place.currentData()
        code = self.source.code
        lang = FORMATS.get(Path(name).suffix[1:].lower(), "Код")
        self.meta.setText(
            f"{lang}  ·  UTF-8  ·  {len(code.encode('utf8'))} байт  ·  {len(code.splitlines())} стр."
        )
        self.path.clear()
        self.path.setToolTip("")
        self.notice.clear()
        if key not in self.places:
            self.error.setText(
                "Папка не разрешена или не распознана. Выберите доступную папку или добавьте её в настройках."
            )
            return
        folder = self.places[key][1]
        self.path.setText(str(folder / name))
        self.path.setToolTip(self.path.text())
        self.notice.setText(
            "Одноразовое подтверждение. Файл не будет запущен. Не запускайте непроверенный код."
            + (
                " Возможна синхронизация с OneDrive."
                if "onedrive" in str(folder).lower()
                else ""
            )
        )
        try:
            self.plan = prepare(folder, name, code)
        except (ValueError, OSError) as exc:
            self.error.setText(str(exc))
            return
        self.error.clear()
        self.ok.setEnabled(True)

    def apply(self):
        if self.saved or not self.plan:
            return
        self.ok.setEnabled(False)
        try:
            self.saved = create_new(
                self.plan, [path for _, path in folders(self.parent().cfg).values()]
            )
        except (OSError, ValueError, win32api.error) as exc:
            self.error.setText(str(exc))
            self.plan = None
            return
        self.accept()


def save_dialog(parent, source):
    dlg = SaveSource(parent, source)
    dlg.exec()
    path = dlg.saved
    dlg.deleteLater()
    return path


class ResultCard(QFrame):
    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        box = layout(self)
        box.addWidget(note(str(path)))
        row(
            box,
            button("Открыть папку", self.folder, "ghost"),
            button(
                "В Блокноте", self.editor, "ghost", tip="Открыть как текст в Блокноте"
            ),
            copier(str(path)),
            None,
        )

    def verified(self):
        path = self.path
        if (
            path.parent not in [p for _, p in folders(self.window().cfg).values()]
            or check_folder(path.parent) != path.parent
            or not path.is_file()
            or path.is_symlink()
            or path.is_junction()
            or path.stat().st_nlink != 1
            or path.suffix[1:].lower() not in FORMATS
        ):
            raise ValueError("Путь недоступен или файл изменился.")
        return path

    def folder(self):
        try:
            os.startfile(self.verified().parent)
        except (OSError, ValueError) as ex:
            QMessageBox.warning(self, "Папка", str(ex))

    def editor(self):
        if not confirm(
            self,
            "Открыть как текст?",
            str(self.path) + "\nФайл откроется в Блокноте без запуска кода.",
            "Открыть",
        ):
            return
        try:
            path = self.verified()
            editor = e.actions.SYSTEM / "notepad.exe"
            subprocess.Popen(
                [str(editor), str(path)],
                executable=str(editor),
                cwd=e.actions.SYSTEM,
                shell=False,
            )
        except (OSError, ValueError) as ex:
            QMessageBox.warning(self, "Блокнот", str(ex))
