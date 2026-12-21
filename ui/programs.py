"""Catalog worker and program picker. Shell icons never require running the target."""

import os
from pathlib import Path

import pythoncom
import win32gui
from PySide6.QtCore import (
    QFileSystemWatcher,
    QObject,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QWidget,
)
from win32com.shell import shell, shellcon

import actions
import programs

from .theme import button, confirm, icon, layout, note, row


def app_image(app):
    target = "shell:AppsFolder\\" + app.target if app.packaged else app.target
    pidl = shell.SHParseDisplayName(target, 0)[0]
    handle = shell.SHGetFileInfo(pidl, 0, shellcon.SHGFI_PIDL | shellcon.SHGFI_ICON)[1][
        0
    ]
    if handle:
        try:
            return QImage.fromHICON(handle)
        finally:
            win32gui.DestroyIcon(handle)


class Inventory(QObject):
    changed = Signal()
    scanned = Signal(str)
    image = Signal(str, QImage)

    def __init__(self, parent, home):
        super().__init__(parent)
        self.catalog = programs.Catalog(home, actions.APPS)
        self.icons = {}
        self.running = False
        self.closed = False
        self.error = ""
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.scanned.connect(self.done)
        self.image.connect(self.store_icon)
        self.watch = QFileSystemWatcher(self)
        for root in ("APPDATA", "PROGRAMDATA"):
            path = Path(os.environ[root]) / "Microsoft/Windows/Start Menu/Programs"
            if path.exists():
                self.watch.addPath(str(path))
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.refresh)
        self.watch.directoryChanged.connect(lambda: self.delay.start(900))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(300000)
        self.refresh()

    def refresh(self):
        if self.closed or self.running:
            return
        self.running = True
        self.changed.emit()

        def scan():
            try:
                self.catalog.refresh()
            except Exception as exc:  # noqa: BLE001
                self.scanned.emit(str(exc))
                return
            self.scanned.emit("")

        self.pool.start(scan)

    def done(self, error):
        self.running = False
        self.error = error
        if self.closed:
            return
        self.changed.emit()
        pending = [a for a in self.catalog.entries if a.key not in self.icons]

        def images():
            pythoncom.CoInitialize()
            try:
                for app in pending:
                    if self.closed:
                        return
                    try:
                        value = app_image(app)
                        if value and not value.isNull():
                            self.image.emit(app.key, value)
                    except (OSError, pythoncom.com_error, win32gui.error, ValueError):
                        continue
            finally:
                pythoncom.CoUninitialize()

        if pending:
            self.pool.start(images)

    def store_icon(self, key, value):
        self.icons[key] = QIcon(QPixmap.fromImage(value))

    def close(self):
        self.closed = True
        self.timer.stop()
        self.delay.stop()
        self.pool.clear()
        self.pool.waitForDone()


class ProgramPicker(QWidget):
    changed = Signal()

    def __init__(self, inventory):
        super().__init__()
        self.inventory = inventory
        self.catalog = inventory.catalog
        self.items = {}
        box = layout(self)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Поиск по названию или псевдониму")
        self.search.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.filter = QComboBox()
        self.filter.addItems(["Все", "Избранные", "Недавние", "Скрытые"])
        self.reload = button(
            "", inventory.refresh, "ghost", "refresh", "Обновить каталог"
        )
        row(box, self.search, self.filter, self.reload)
        self.list = QListWidget()
        self.list.setObjectName("programs")
        self.list.setIconSize(QSize(24, 24))
        self.list.setMinimumHeight(164)
        self.list.setMaximumHeight(256)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        box.addWidget(self.list, 1)
        self.status = note("")
        box.addWidget(self.status)
        self.favorite = button(
            "В избранное", lambda: self.change("favorites"), "ghost", "star"
        )
        self.hide_button = button("Скрыть", lambda: self.change("hidden"), "ghost")
        self.add = button(
            "Добавить EXE",
            self.add_program,
            "ghost",
            "plus",
            "Добавить локальную программу вручную",
        )
        self.remove = button(
            "Убрать",
            lambda: self.change("manual"),
            "ghost",
            tip="Убрать из каталога без удаления файла",
        )
        row(box, self.favorite, self.hide_button, self.remove, None, self.add)
        self.operation = QComboBox()
        self.operation.addItems(
            [
                "Открыть программу",
                "Показать окно",
                "Свернуть окно",
                "Восстановить окно",
                "Развернуть окно",
                "Закрыть окно",
            ]
        )
        self.operation.insertSeparator(5)
        box.addWidget(self.operation)
        self.list.currentItemChanged.connect(self.select)
        self.search.textChanged.connect(self.populate)
        self.filter.currentIndexChanged.connect(self.populate)
        self.operation.currentIndexChanged.connect(self.select)
        inventory.changed.connect(self.populate)
        inventory.image.connect(self.update_icon)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.select)
        self.populate()

    def showEvent(self, event):
        super().showEvent(event)
        self.poll.start(3000)
        self.select()

    def hideEvent(self, event):
        self.poll.stop()
        super().hideEvent(event)

    def update_icon(self, key, image):
        if key in self.items:
            self.items[key].setIcon(self.inventory.icons[key])

    def current(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def populate(self):
        previous = self.current()
        prefs = self.catalog.prefs
        if prefs is None:
            self.status.setText("Каталог недоступен. Проверьте programs.json.")
            self.add.setEnabled(False)
            return
        self.reload.setEnabled(not self.inventory.running)
        self.add.setEnabled(not self.inventory.running)
        group = self.filter.currentIndex()
        apps = [
            app
            for app in self.catalog.entries
            if (app.key in prefs["hidden"]) == (group == 3)
        ]
        if group in (1, 2):
            keys = prefs["favorites" if group == 1 else "recent"]
            apps = sorted(
                (a for a in apps if a.key in keys), key=lambda a: keys.index(a.key)
            )
        apps = programs.matches(apps, self.search.text(), True)
        self.list.blockSignals(True)
        self.list.clear()
        self.items.clear()
        fallback = icon("tools")
        for app in apps:
            text = app.name + ("    ★" if app.key in prefs["favorites"] else "")
            item = QListWidgetItem(self.inventory.icons.get(app.key, fallback), text)
            item.setData(Qt.UserRole, app)
            item.setToolTip(f"{app.name}\n{app.source}\n{app.target}")
            self.list.addItem(item)
            self.items[app.key] = item
            if app == previous:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.select()

    def select(self):
        app = self.current()
        prefs = self.catalog.prefs
        hidden = self.filter.currentIndex() == 3
        self.favorite.setEnabled(bool(app) and not hidden)
        self.hide_button.setEnabled(bool(app))
        self.hide_button.setText("Показать агенту" if hidden else "Скрыть")
        self.favorite.setText(
            "Из избранного" if app and app.key in prefs["favorites"] else "В избранное"
        )
        self.remove.setVisible(bool(app and app.target in prefs["manual"]))
        self.operation.setEnabled(bool(app) and not hidden)
        self.remove.setEnabled(not self.inventory.running)
        self.operation.setStyleSheet(
            "color:#b42318" if self.operation.currentText() == "Закрыть окно" else ""
        )
        self.has_window = None
        if self.inventory.error:
            status = self.inventory.error
        elif not app:
            status = (
                "Обновляем каталог…"
                if self.inventory.running
                else f"Приложений в списке · {self.list.count()}. Выберите программу."
                if self.list.count()
                else "Здесь пока нет приложений."
            )
        elif hidden:
            status = "Скрыто от агента. Запуск и управление окнами запрещены."
        else:
            status = app.source
            if self.isVisible():
                try:
                    count = len(actions.desktop.windows(app))
                    self.has_window = bool(count)
                    status += " · " + (
                        f"Открытых окон · {count}. Выбор при подтверждении."
                        if count
                        else "Работает в фоне"
                        if actions.desktop.running(app)
                        else "Нет доступных окон"
                    )
                except (OSError, win32gui.error):
                    status += " · Статус недоступен"
        self.status.setText(status)
        self.status.setToolTip(app.target if app else "")
        self.changed.emit()

    def change(self, group):
        app = self.current()
        if not app:
            return
        try:
            self.catalog.update(group, app.target if group == "manual" else app.key)
            if group == "manual":
                self.inventory.refresh()
            self.populate()
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))

    def add_program(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите доверенное приложение", "", "Программы Windows (*.exe)"
        )
        if not path:
            return
        try:
            app = programs.executable(path, "Добавлено вручную")
            if app.key in {a.key for a in self.catalog.entries}:
                raise ValueError("Эта программа уже есть в каталоге.")
            if not confirm(
                self,
                "Добавить программу?",
                app.target
                + "\n\nДобавляйте только доверенные файлы. Каждый запуск потребует подтверждения.",
                "Добавить",
            ):
                return
            if app.target not in self.catalog.prefs["manual"]:
                self.catalog.update("manual", app.target)
            self.filter.setCurrentIndex(0)
            self.search.setText(app.name)
            self.inventory.refresh()
        except (OSError, ValueError, programs.win32api.error) as exc:
            self.status.setText(str(exc))

    def request(self):
        app = self.current()
        if (
            not app
            or self.filter.currentIndex() == 3
            or app not in self.catalog.visible()
        ):
            raise ValueError("")
        if self.operation.currentIndex() and self.has_window is False:
            raise ValueError("Нет доступного окна. Выберите «Открыть программу».")
        return self.operation.currentText() + " — " + app.name
