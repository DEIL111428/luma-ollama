import datetime as dt
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Event

from PySide6.QtCore import QRect, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QStyledItemDelegate,
    QWidgetAction,
)

from .brand import Brand
from .theme import button, confirm, icon, label, layout


class HistoryDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        if not index.data(Qt.UserRole):
            painter.save()
            painter.setPen(QColor("#accac6"))
            font = painter.font()
            font.setPixelSize(12)
            painter.setFont(font)
            painter.drawText(
                option.rect.adjusted(8, 0, 0, 0), Qt.AlignVCenter, index.data()
            )
            painter.restore()
            return
        rect = QRect(option.rect)
        option.rect = rect.adjusted(0, 0, -30, 0)
        super().paint(painter, option, index)
        self.more.paint(painter, rect.right() - 24, rect.center().y() - 9, 18, 18)

    def __init__(self, parent):
        super().__init__(parent)
        self.more = icon("more", "#b6dbd3")


class Sidebar(QFrame):
    results = Signal(object, object)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("side")
        box = layout(self, pad=12, gap=8)
        self.brand = Brand()
        box.addWidget(self.brand)
        self.new = button("  Новый диалог", win.reset, "new", "plus")
        box.addWidget(self.new)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по диалогам")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", "#c8e9e4"), QLineEdit.LeadingPosition)
        box.addWidget(self.search)
        self.list = QListWidget()
        self.list.setItemDelegate(HistoryDelegate(self.list))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.menu)
        self.list.itemClicked.connect(self.clicked)
        self.list.itemActivated.connect(self.open)
        self.search.returnPressed.connect(self.open_first)
        self.empty = label("", 13, "#accac6")
        self.empty.setWordWrap(True)
        box.addWidget(self.empty)
        box.addWidget(self.list, 1)
        self.tools = button("  Инструменты", win.tools, "", "tools", color="#b6dbd3")
        self.settings = button(
            "  Настройки", win.configure, "", "settings", color="#b6dbd3"
        )
        self.server = label("", 13, "#99efd2")
        self.retry = button("Повторить проверку", win.check)
        for w in (self.tools, self.settings, self.server, self.retry):
            box.addWidget(w)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.reload)
        self.search.textChanged.connect(lambda: self.timer.start(240))
        self.dbpath = win.db.execute("pragma database_list").fetchone()[2]
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.cancel = Event()
        self.results.connect(self.populate)
        win.db.create_function("fold", 1, str.casefold)

    def open_first(self):
        if self.timer.isActive() or self.pool.activeThreadCount():
            self.list.setFocus()
            return
        if self.list.count() > 1:
            self.open(self.list.item(1))

    def clicked(self, item):
        if (
            self.list.viewport().mapFromGlobal(self.cursor().pos()).x()
            > self.list.viewport().width() - 32
        ):
            self.menu(self.list.visualItemRect(item).center())
        else:
            self.open(item)

    def open(self, item):
        if item and item.data(Qt.UserRole):
            self.win.open_chat(item.data(Qt.UserRole))

    def reload(self):
        self.timer.stop()
        self.cancel.set()
        self.cancel = Event()
        q = self.search.text().casefold()
        sql = "SELECT * FROM chats"
        if q:
            sql += " WHERE instr(fold(title),:q) OR id IN (SELECT chat FROM messages WHERE instr(fold(text),:q))"
        sql += " ORDER BY updated DESC,id DESC"
        token = self.cancel
        if q and self.dbpath:

            def search():
                if token.is_set():
                    return
                try:
                    with closing(sqlite3.connect(self.dbpath, timeout=1)) as db:
                        db.create_function("fold", 1, str.casefold)
                        db.set_progress_handler(token.is_set, 1000)
                        rows = db.execute(sql, {"q": q}).fetchall()
                except sqlite3.Error:
                    rows = None
                if not token.is_set():
                    self.results.emit(token, rows)

            self.pool.start(search)
        else:
            self.populate(token, self.win.db.execute(sql, {"q": q}))

    def populate(self, token, rows):
        if token.is_set():
            return
        self.list.clear()
        group = None
        q = self.search.text()
        if rows is None:
            self.empty.setText("Не удалось выполнить поиск")
            self.empty.show()
            return
        for cid, title, date in rows:
            try:
                age = (dt.date.today() - dt.date.fromisoformat(date[:10])).days
            except (ValueError, TypeError):
                age = 99
            section = (
                "Сегодня"
                if age <= 0
                else "Вчера"
                if age == 1
                else "Последние 7 дней"
                if age < 7
                else "Ранее"
            )
            if section != group:
                header = QListWidgetItem(section.upper(), self.list)
                header.setFlags(Qt.NoItemFlags)
                header.setSizeHint(QSize(0, 36))
                group = section
            item = QListWidgetItem(title, self.list)
            item.setData(Qt.UserRole, cid)
            item.setToolTip(title)
            item.setSizeHint(QSize(0, 38))
            if cid == self.win.chat:
                self.list.setCurrentItem(item)
        self.empty.setText("Ничего не найдено" if q else "Здесь появятся ваши диалоги")
        self.empty.setVisible(not group)

    def menu(self, pos):
        item = self.list.itemAt(pos)
        if not item or not item.data(Qt.UserRole) or self.win.busy:
            return
        cid = item.data(Qt.UserRole)
        title = item.text()
        db = self.win.db
        menu = QMenu(self)
        rename = menu.addAction("Переименовать")
        export = menu.addAction("Экспортировать…")
        menu.addSeparator()
        delete = QWidgetAction(menu)
        red = button("Удалить диалог", lambda: menu.close(), "danger")
        delete.setDefaultWidget(red)
        menu.addAction(delete)
        red.clicked.connect(delete.trigger)
        flag = []
        delete.triggered.connect(lambda: flag.append(True))
        action = menu.exec(self.list.viewport().mapToGlobal(pos))
        menu.deleteLater()
        if action == rename:
            value, ok = QInputDialog.getText(
                self, "Переименовать диалог", "Название", text=title
            )
            if ok and value.strip():
                with db:
                    db.execute(
                        "UPDATE chats SET title=? WHERE id=?", (value.strip(), cid)
                    )
                if cid == self.win.chat:
                    self.win.set_title(value.strip())
                self.win.toast("Диалог переименован")
        elif action == export:
            filename, _ = QFileDialog.getSaveFileName(
                self, "Экспорт диалога", "Диалог", "Markdown (*.md);;Текст (*.txt)"
            )
            if filename:
                try:
                    prefix = "## " if filename.lower().endswith(".md") else ""
                    Path(filename).write_text(
                        "\n\n".join(
                            prefix
                            + ("Вы" if role == "user" else "Luma")
                            + "\n\n"
                            + text
                            for role, text in db.execute(
                                "SELECT role,text FROM messages WHERE chat=? ORDER BY rowid",
                                (cid,),
                            )
                        ),
                        encoding="utf8",
                    )
                    self.win.toast("Диалог экспортирован")
                except OSError as exc:
                    QMessageBox.warning(self, "Ошибка экспорта", str(exc))
        elif (flag or action == delete) and confirm(
            self,
            "Удалить диалог?",
            title
            + "\n\nСообщения и черновик будут удалены без возможности восстановления.",
            "Удалить диалог",
            True,
        ):
            with db:
                db.execute("DELETE FROM messages WHERE chat=?", (cid,))
                db.execute("DELETE FROM chats WHERE id=?", (cid,))
            if self.win.chat == cid:
                self.win.reset()
            self.win.drafts.pop(cid, None)
        self.reload()
