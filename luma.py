import datetime as dt
import json
import os
import sys
import re
import threading
from urllib.error import HTTPError
from PySide6.QtCore import Qt, Signal, QObject, QTimer, QRectF, QPointF
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QLinearGradient, QIcon, QPixmap, QTextDocument
from PySide6.QtWidgets import (QApplication,QWidget,QLabel,QPushButton,QFrame,QVBoxLayout,QHBoxLayout,
    QLineEdit,QListWidget,QListWidgetItem,QStackedWidget,QTextEdit,QTextBrowser,QScrollArea,
    QTabWidget,QSizePolicy,QDialog,QFormLayout,QComboBox,QSpinBox,QDoubleSpinBox,QCheckBox,QMessageBox,QAbstractItemView)
import engine as e

STYLE = """
* {font-family:'Segoe UI'; font-size:14px; color:#192f34;}
QWidget#main,QDialog {background:#f8faf9;}
QFrame#side {background:#142d32;}
QLabel {background:transparent;}
QPushButton {background:white;border:1px solid #dce5e3;border-radius:10px;padding:9px 14px;font-weight:600;}
QPushButton:hover {background:#e2f4ee;}
QPushButton:disabled {color:#839695;}
QPushButton#primary {background:#087565;color:white;border:0;}
QPushButton#primary:hover {background:#0b8b79;}
QPushButton#new {background:#99efd2;color:#123631;border:0;padding:12px;}
QPushButton#new:hover {background:#c2fce9;}
QPushButton#nav {background:transparent;color:#e3efec;border:0;text-align:left;}
QPushButton#nav:hover {background:#27454a;}
QPushButton:checked {background:#d2f3e8;color:#006655;border:1px solid #8ad5bc;}
QLineEdit,QComboBox,QDoubleSpinBox,QSpinBox,QTextEdit#prompt {background:white;border:1px solid #d7e3df;border-radius:8px;padding:7px;}
QLineEdit#search {color:#ecf5f2;background:#203d42;border:1px solid #315056;padding:9px;}
QListWidget {background:transparent;outline:0;border:none;color:#dae6e4;}
QListWidget::item {border-radius:8px;padding:11px 8px;margin:2px 0;}
QListWidget::item:selected {background:#305055;color:#acf4dd;}
QListWidget::item:hover {background:#28474d;}
QFrame#card,QFrame#compose {background:white;border:1px solid #dbe5e1;border-radius:16px;}
QFrame#compose {border:1px solid #a9c7bf;}
QTextEdit,QScrollArea {border:0;background:transparent;}
QScrollBar:vertical {background:transparent;width:7px;}
QScrollBar::handle:vertical {background:#9db6b2;border-radius:3px;min-height:25px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QCheckBox {spacing:10px;}
"""

def layout(widget, horizontal=False, pad=0, gap=10):
    box=(QHBoxLayout if horizontal else QVBoxLayout)(widget)
    box.setContentsMargins(pad,pad,pad,pad)
    box.setSpacing(gap)
    return box

def label(text,size=14,color="#183b3d",weight=400):
    w=QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(f"font-size:{size}px;color:{color};font-weight:{weight};")
    return w

def button(text,action,name=""):
    w=QPushButton(text)
    w.setObjectName(name)
    w.setCursor(Qt.PointingHandCursor)
    w.clicked.connect(action)
    return w

class Landscape(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(184)
        box=layout(self,pad=26,gap=5)
        box.addWidget(label("L U M A     /     Л О К А Л Ь Н Ы Й   И И",11,"#16665d",700))
        box.addWidget(label("Чем могу помочь?",29,"#113e3d",700))
        box.addWidget(label("Задайте вопрос или выберите пример.",14,"#325c59"))
        box.addStretch()
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        clip=QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()),20,20)
        p.setClipPath(clip)
        w,h=self.width(),self.height()
        grad=QLinearGradient(0,0,w,h)
        grad.setColorAt(0,QColor("#e3f6eb"))
        grad.setColorAt(1,QColor("#99d5c6"))
        p.fillRect(self.rect(),grad)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffedbd"))
        p.drawEllipse(QPointF(w*.79,73),39,39)
        for color,points in [
            ("#83c6b6",[(0,180),(.43,150),(.53,116),(.6,126),(.72,72),(.78,98),(.89,50),(1,88)]),
            ("#4fa593",[(0,181),(.39,153),(.53,138),(.65,101),(.78,128),(.94,67),(1,50)]),
            ("#207c72",[(0,185),(.38,174),(.5,150),(.59,144),(.69,118),(.81,136),(.94,98),(1,90)]),
            ("#10574f",[(0,185),(.52,184),(.68,158),(.8,151),(.91,127),(1,105)])]:
            path=QPainterPath()
            path.moveTo(0,h)
            for x,y in points: path.lineTo(x*w,y)
            path.lineTo(w,h)
            p.fillPath(path,QColor(color))
        p.end()

class Input(QTextEdit):
    send=Signal()
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Return,Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            self.send.emit()
        else: super().keyPressEvent(event)

class SafeText(QTextBrowser):
    def loadResource(self,*args): return None
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit()
    def fit(self):
        self.document().setTextWidth(self.viewport().width())
        self.setFixedHeight(int(self.document().size().height())+6)

class Message(QFrame):
    def __init__(self,role,text="",info=""):
        super().__init__()
        self.setObjectName("card")
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
        self.raw=text
        box=layout(self,pad=15,gap=5)
        head=layout(None,True)
        box.addLayout(head)
        head.addWidget(label("Вы" if role=="user" else "✦   Luma",14,"#167163",700))
        head.addStretch()
        self.meta=label("",11,"#537370")
        head.addWidget(self.meta)
        copy=button("Копировать",lambda:QApplication.clipboard().setText(self.raw))
        copy.setStyleSheet("font-size:11px;padding:3px 7px;")
        head.addWidget(copy)
        self.steps=label("",13,"#096854")
        self.steps.setWordWrap(True)
        self.steps.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(self.steps)
        self.body=SafeText()
        self.body.setMinimumWidth(80)
        self.body.setOpenLinks(False)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.setStyleSheet("font-size:15px;")
        box.addWidget(self.body)
        self.refresh(role,info)
    def refresh(self,role,info,partial=False):
        status,*steps=info.split("\n")
        self.meta.setText(status)
        steps=[s.split("→")[0].strip() if s.startswith("Чтение заметки") and "Ошибка" not in s else s for s in steps]
        self.steps.setVisible(bool(steps))
        self.steps.setText("\n".join(("•  " if "Ошибка" in s or "Отменено" in s else "✓  ")+s for s in steps))
        if role=="user" or partial: self.body.setPlainText(self.raw)
        else:
            pretty=re.sub(r"\$([0-9 .,+*/()=\-\\times]+)\$", lambda m:m[1].replace(r"\times","×"),self.raw)
            self.body.document().setMarkdown(pretty,QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML)
        self.body.fit()

class Settings(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle("Luma — настройки модели")
        self.setFixedWidth(490)
        box=layout(self,pad=24,gap=16)
        box.addWidget(label("Настройки модели",23,"#163b38",700))
        form=QFormLayout()
        form.setSpacing(12)
        box.addLayout(form)
        cfg=parent.cfg
        self.model=QComboBox()
        self.model.addItems(parent.available or [cfg["model"]])
        self.model.setCurrentText(cfg["model"])
        form.addRow("Локальная модель",self.model)
        self.temp=QDoubleSpinBox()
        self.temp.setRange(0,1.5)
        self.temp.setSingleStep(.1)
        self.temp.setValue(cfg["temperature"])
        form.addRow("Температура",self.temp)
        self.ctx=QComboBox()
        self.ctx.addItems(["2048","4096","8192"])
        self.ctx.setCurrentText(str(cfg["num_ctx"]))
        form.addRow("Контекст, токенов",self.ctx)
        self.limit=QSpinBox()
        self.limit.setRange(64,2048)
        self.limit.setSingleStep(64)
        self.limit.setValue(cfg["num_predict"])
        form.addRow("Лимит ответа",self.limit)
        self.think=QCheckBox("Режим рассуждений")
        self.think.setChecked(cfg["think"])
        form.addRow("",self.think)
        box.addWidget(label("Системная инструкция",14,"#285551",600))
        self.prompt=QTextEdit()
        self.prompt.setObjectName("prompt")
        self.prompt.setPlainText(cfg["system"])
        self.prompt.setFixedHeight(94)
        box.addWidget(self.prompt)
        box.addWidget(label("Для 16 ГБ ОЗУ начните с контекста 2048 токенов.",13,"#58736f"))
        row=layout(None,True)
        box.addLayout(row)
        row.addWidget(button("Отмена",self.reject))
        row.addWidget(button("Сохранить",self.save,"primary"))
    def save(self):
        ctx=int(self.ctx.currentText())
        if self.limit.value()>ctx//2 or len(self.prompt.toPlainText())>800:
            QMessageBox.warning(self,"Параметры","Лимит ответа — до половины контекста, инструкция — до 800 символов.")
            return
        self.value=dict(model=self.model.currentText(),temperature=self.temp.value(),num_ctx=ctx,
                        num_predict=self.limit.value(),think=self.think.isChecked(),system=self.prompt.toPlainText())
        self.accept()

class ToolsPanel(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle("Luma — документы и окна")
        self.setFixedWidth(590)
        box=layout(self,pad=22,gap=12)
        box.addWidget(label("Документы и окна",23,"#163b38",700))
        box.addWidget(label("Выберите действие и проверьте запрос перед отправкой.",14,"#436760"))
        tabs=QTabWidget()
        tabs.setStyleSheet("QTabWidget::pane{background:white;border:1px solid #d5e4de;} QTabBar::tab{padding:9px 18px;background:#e8efeb;} QTabBar::tab:selected{background:#136958;color:white;}")
        box.addWidget(tabs)
        def page(title):
            w=QWidget()
            tabs.addTab(w,title)
            return layout(w,pad=18,gap=12)
        doc=page("Документы")
        doc.addWidget(label("Файлы в папке notes",14,"#155951",600))
        self.files=QComboBox()
        def reload_files():
            self.files.clear()
            self.files.addItems(sorted(n for n in e.notes() if n.lower().endswith(e.actions.office.EXT)))
        reload_files()
        doc.addWidget(self.files)
        links=layout(None,True)
        doc.addLayout(links)
        links.addWidget(button("Открыть папку",lambda:os.startfile(e.NOTES)))
        links.addWidget(button("Обновить список",reload_files))
        doc.addWidget(label("Страница PDF, фрагмент Word или диапазон Excel",13))
        part=QLineEdit()
        part.setPlaceholderText("Например, 2 или Данные!A1:C10")
        doc.addWidget(part)
        row=layout(None,True)
        doc.addLayout(row)
        row.addWidget(button("Прочитать",lambda:self.ask_file(False,part.text()),"primary"))
        row.addWidget(button("Открыть документ",lambda:self.ask_file(True,"")))
        doc.addWidget(label("Чтобы добавить документ, скопируйте его в notes и обновите список.",12,"#436760"))
        site=page("Сайты")
        site.addWidget(label("Адрес HTTPS",14,"#155951",600))
        url=QLineEdit("https://www.python.org/")
        site.addWidget(url)
        site.addWidget(label("Откроется браузер Windows по умолчанию.",13))
        site.addStretch()
        site.addWidget(button("Подготовить запрос",lambda:self.finish("Открой сайт "+url.text().strip()+" в браузере."),"primary"))
        apps=page("Окна программ")
        apps.addWidget(label("Программа",14,"#155951",600))
        app=QComboBox()
        app.addItems([v[0] for v in e.actions.APPS.values()])
        apps.addWidget(app)
        apps.addWidget(label("Действие",14,"#155951",600))
        op=QComboBox()
        op.addItems(["Сверни окно","Восстанови окно","Разверни окно","Закрой окно","Запусти программу"])
        apps.addWidget(op)
        apps.addWidget(label("Перед действием проверьте заголовок выбранного окна.",13))
        apps.addStretch()
        apps.addWidget(button("Подготовить запрос",lambda:self.finish(op.currentText()+" программы "+app.currentText()+"." if op.currentIndex()!=4 else "Запусти программу "+app.currentText()+"."),"primary"))
        box.addWidget(button("Назад",self.reject))
    def ask_file(self,opening,part):
        name=self.files.currentText()
        if not name:
            QMessageBox.information(self,"Документы","Сначала добавьте DOCX, XLSX или PDF в папку notes.")
            return
        self.finish("Открой документ "+name+" в стандартном приложении." if opening else
                    "Прочитай документ "+name+(" (часть "+part.strip()+")" if part.strip() else "")+" и кратко перескажи содержимое.")
    def finish(self,text):
        self.parent().example(text,True)
        self.accept()

class Approval(QDialog):
    def __init__(self,parent,info):
        super().__init__(parent)
        title,target,preview,notice=info
        self.setWindowTitle("Luma — подтверждение действия")
        self.setFixedWidth(570)
        box=layout(self,pad=23,gap=12)
        box.addWidget(label("АГЕНТ     /     ПОДТВЕРЖДЕНИЕ",11,"#087565",700))
        box.addWidget(label(title,23,"#163b38",700))
        path=label(target,14,"#325c59",600)
        path.setWordWrap(True)
        box.addWidget(path)
        view=QTextEdit()
        view.setObjectName("prompt")
        view.setReadOnly(True)
        view.setPlainText(preview)
        view.setFixedHeight(170 if "файл" in title else 90)
        box.addWidget(view)
        tip=label(notice,13,"#526e6b")
        tip.setWordWrap(True)
        box.addWidget(tip)
        row=layout(None,True)
        box.addLayout(row)
        cancel=button("Отменить",self.reject)
        allow=button("Разрешить один раз",self.accept,"primary")
        allow.setAutoDefault(False)
        cancel.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(allow)
        cancel.setFocus()

class Bus(QObject):
    approval=Signal(object)
    event=Signal(str,str)

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("main")
        self.setWindowTitle("Luma — локальный ИИ")
        self.setMinimumSize(880,620)
        self.resize(1060,730)
        self.db=e.database()
        row=self.db.execute("SELECT data FROM config WHERE id=1").fetchone()
        self.cfg=e.DEFAULT | (json.loads(row[0]) if row else {})
        self.bus=Bus()
        self.bus.event.connect(self.receive)
        self.bus.approval.connect(self.confirm)
        self.busy=False
        self.chat=None
        self.available=[]
        root=layout(self,True,gap=0)
        side=QFrame()
        side.setObjectName("side")
        side.setFixedWidth(238)
        root.addWidget(side)
        left=layout(side,pad=16,gap=14)
        left.addWidget(label("✦  Luma",27,"#bcfce6",700))
        self.new=button("＋   Новый диалог",self.reset,"new")
        left.addWidget(self.new)
        self.search=QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Поиск по диалогам")
        self.search.textChanged.connect(self.reload)
        left.addWidget(self.search)
        left.addWidget(label("ИСТОРИЯ",11,"#99b6b7",700))
        self.list=QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.itemClicked.connect(self.open_chat)
        self.list.itemActivated.connect(self.open_chat)
        left.addWidget(self.list,1)
        self.remove=button("Удалить диалог",self.delete,"nav")
        left.addWidget(self.remove)
        self.settings=button("⚙   Настройки модели",self.configure,"nav")
        self.tools=button("▤   Документы и окна",lambda:ToolsPanel(self).exec(),"nav")
        left.addWidget(self.tools)
        left.addWidget(self.settings)
        self.server=button("Проверка Ollama…",self.check,"nav")
        self.server.setToolTip("Обновить список моделей")
        left.addWidget(self.server)
        right=layout(None,pad=23,gap=12)
        root.addLayout(right,1)
        header=layout(None,True)
        right.addLayout(header)
        self.title=label("",17,"#173e3c",700)
        header.addWidget(self.title)
        header.addStretch()
        self.badge=label("",13,"#37645f",600)
        header.addWidget(self.badge)
        self.agent=button("✧  Агент",self.mode)
        self.agent.setCheckable(True)
        self.agent.setToolTip("Работа с документами, окнами и сайтами по подтверждению")
        header.addWidget(self.agent)
        self.stack=QStackedWidget()
        right.addWidget(self.stack,1)
        welcome=QWidget()
        self.stack.addWidget(welcome)
        intro=layout(welcome,gap=14)
        intro.addStretch()
        intro.addWidget(Landscape())
        examples=layout(None,True)
        intro.addLayout(examples)
        for name,sub,q,agent in [
          ("Объяснить","Основы Python","Объясни на простом примере, чем список отличается от кортежа в Python.",False),
          ("Посчитать","Калькулятор","Вычисли с помощью калькулятора 1275 * 18 + 940.",True),
          ("Изучить заметки","План проекта","Найди заметку с планом, прочитай её и с помощью калькулятора посчитай стоимость всех работ.",True)]:
            b=button(name+"\n"+sub,lambda checked=False,q=q,a=agent:self.example(q,a))
            b.setStyleSheet("text-align:left;padding:14px;font-size:14px;")
            b.setFixedHeight(78)
            examples.addWidget(b,1)
        shortcuts=layout(None,True)
        intro.addLayout(shortcuts)
        for caption,prompt in [
            ("Создать файл","Создай файл demo.md с текстом «План проекта: разработка интерфейса»."),
            ("Изменить файл","В файле demo.md замени «разработка интерфейса» на «разработка и тестирование интерфейса»."),
            ("Веб-поиск","Найди в интернете по запросу Python sqlite3 documentation, для чего нужен модуль sqlite3. Ответь кратко."),
            ("Запустить","Открой Калькулятор Windows.")]:
            shortcuts.addWidget(button(caption,lambda checked=False,p=prompt:self.example(p,True)),1)
        extra=layout(None,True)
        intro.addLayout(extra)
        for caption,prompt in [
            ("Word","Создай файл План.docx. Заголовок «План проекта Luma». На новой строке напиши «Проверить работу локального ассистента»."),
            ("Excel","Создай файл Задачи.xlsx с таблицей из двух столбцов «Этап» и «Часы». Разработка 6, тестирование 3."),
            ("PDF","Создай файл Итоги.pdf с заголовком «Итоги проекта» и текстом «Ассистент работает на ноутбуке и сохраняет историю диалогов»."),
            ("Открыть сайт","Открой сайт https://www.python.org/ в браузере."),
            ("Окна","Сверни окно программы Калькулятор.")]:
            extra.addWidget(button(caption,lambda checked=False,p=prompt:self.example(p,True)),1)
        intro.addStretch()
        self.scroll=QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack.addWidget(self.scroll)
        self.hint=label("",12,"#4d6c68")
        right.addWidget(self.hint)
        compose=QFrame()
        compose.setObjectName("compose")
        right.addWidget(compose)
        row=layout(compose,True,pad=10)
        self.input=Input()
        self.input.setAcceptRichText(False)
        self.input.setPlaceholderText("Напишите сообщение…")
        self.input.setFixedHeight(67)
        self.input.send.connect(self.submit)
        row.addWidget(self.input,1)
        self.go=button("Отправить  ↑",self.action,"primary")
        row.addWidget(self.go)
        foot=label("Enter — отправить     ·     Shift + Enter — новая строка",12,"#617d79")
        foot.setAlignment(Qt.AlignCenter)
        right.addWidget(foot)
        self.reset()
        QTimer.singleShot(0,self.check)

    def check(self):
        try:
            self.available=e.models()
            self.server.setText("●   Ollama подключена")
            self.server.setStyleSheet("color:#9fe9c8;")
        except Exception:
            self.available=[]
            self.server.setText("↻   Подключить Ollama")
            self.server.setStyleSheet("color:#ffcb98;")
        self.badge.setText(self.cfg["model"]+"   ·   "+str(self.cfg["num_ctx"])+" ток.  ")

    def configure(self):
        self.check()
        dialog=Settings(self)
        if dialog.exec():
            self.cfg=dialog.value
            self.db.execute("INSERT OR REPLACE INTO config VALUES(1,?)",(json.dumps(self.cfg),))
            self.db.commit()
            self.check()

    def mode(self):
        self.hint.setText("Агент  ·  Документы · Поиск · Сайты · Управление окнами  ·  До 4 действий" if self.agent.isChecked()
                          else "Чат  ·  Без доступа к файлам  ·  История хранится на этом компьютере")

    def example(self,text,agent):
        self.agent.setChecked(agent)
        self.mode()
        self.input.setPlainText(text)
        self.input.setFocus()

    def reload(self):
        self.list.clear()
        q=self.search.text().casefold()
        for cid,title,date in self.db.execute("SELECT * FROM chats ORDER BY updated DESC,id DESC"):
            if q and q not in title.casefold() and not any(q in s.casefold() for s, in self.db.execute(
                    "SELECT text FROM messages WHERE chat=?",(cid,))): continue
            item=QListWidgetItem(title)
            item.setData(Qt.UserRole,cid)
            item.setToolTip(date[:16]+"   "+title)
            self.list.addItem(item)
            if cid==self.chat: self.list.setCurrentItem(item)

    def reset(self):
        self.chat=None
        self.history=[]
        self.title.setText("Новый диалог")
        self.remove.hide()
        self.input.clear()
        self.stack.setCurrentIndex(0)
        self.agent.setChecked(False)
        self.mode()
        self.search.clear()
        self.reload()
        panel=QWidget()
        panel.setObjectName("transcript")
        panel.setStyleSheet("QWidget#transcript {background:#f8faf9;}")
        self.threadbox=layout(panel,gap=12)
        self.threadbox.addStretch()
        self.scroll.setWidget(panel)
        self.input.setFocus()

    def open_chat(self,item):
        cid=item.data(Qt.UserRole)
        self.reset()
        self.chat=cid
        self.title.setText("Диалог")
        self.remove.show()
        self.stack.setCurrentIndex(1)
        for role,text,info in self.db.execute("SELECT role,text,info FROM messages WHERE chat=? ORDER BY rowid",(cid,)):
            self.history.append(dict(role=role,content=text))
            self.add(Message(role,text,info))
        self.reload()
        self.bottom()

    def delete(self):
        if self.chat and QMessageBox.question(self,"Удаление","Удалить этот диалог и его сообщения?")==QMessageBox.Yes:
            with self.db:
                self.db.execute("DELETE FROM messages WHERE chat=?",(self.chat,))
                self.db.execute("DELETE FROM chats WHERE id=?",(self.chat,))
            self.reset()

    def add(self,w):
        self.threadbox.insertWidget(self.threadbox.count()-1,w)
    def bottom(self):
        bar=self.scroll.verticalScrollBar()
        QTimer.singleShot(30,lambda:bar.setValue(bar.maximum()))
    def store(self,role,text,info):
        self.history.append(dict(role=role,content=text))
        with self.db:
            self.db.execute("INSERT INTO messages VALUES(?,?,?,?)",(self.chat,role,text,info))
            self.db.execute("UPDATE chats SET updated=? WHERE id=?",(dt.datetime.now().isoformat(" "),self.chat))
    def action(self):
        if self.busy:
            self.cancel.set()
            self.go.setText("Остановка…")
        else: self.submit()

    def confirm(self,req):
        try:
            if not self.cancel.is_set():
                req["ok"]=bool(Approval(self,req["info"]).exec())
        finally:
            req["done"].set()

    def authorize(self,*info):
        req=dict(info=info,ok=False,done=threading.Event())
        self.bus.approval.emit(req)
        while not req["done"].wait(.2):
            if self.cancel.is_set(): return False
        return req["ok"] and not self.cancel.is_set()

    def submit(self):
        text=self.input.toPlainText().strip()
        if self.busy or not text: return
        self.check()
        if self.cfg["model"] not in self.available:
            QMessageBox.warning(self,"Ollama","Запустите Ollama и выберите установленную модель в настройках.")
            return
        if len(text)>self.cfg["num_ctx"]:
            QMessageBox.warning(self,"Объём запроса","Сократите запрос или увеличьте контекст.")
            return
        if not self.chat:
            self.chat=self.db.execute("INSERT INTO chats VALUES(NULL,?,?)",(" ".join(text.split())[:64],"")).lastrowid
        self.input.clear()
        self.store("user",text,self.history_time())
        self.stack.setCurrentIndex(1)
        self.title.setText("Диалог")
        self.remove.show()
        self.add(Message("user",text,self.history_time()))
        self.reply=Message("assistant","","Подготовка ответа…")
        self.add(self.reply)
        self.bottom()
        self.steps=[]
        self.sources=[]
        self.stats=""
        self.search.clear()
        self.reload()
        self.busy=True
        self.go.setText("■  Стоп")
        for w in (self.agent,self.new,self.list,self.remove,self.settings,self.tools,self.search): w.setEnabled(False)
        self.cancel=threading.Event()
        agent=self.agent.isChecked()
        self.source=self.cfg["model"]+("  ·  Агент" if agent else "")
        def work():
            send=self.bus.event.emit
            try:
                e.generate(self.cfg,self.history,agent,send,self.cancel.is_set,self.authorize)
            except HTTPError as ex:
                send("error",ex.read().decode(errors="replace")[:400])
            except Exception as ex:
                send("error",str(ex))
            finally:
                send("end","")
        threading.Thread(target=work,daemon=True).start()

    def history_time(self):
        return dt.datetime.now().strftime("%H:%M")

    def receive(self,kind,data):
        if kind=="step": self.steps.append(data)
        if kind=="sources": self.sources.append(data)
        if kind=="text": self.reply.raw+=data
        if kind=="stats": self.stats=data
        if kind=="error":
            self.stats="Ошибка"
            self.reply.raw+="\nОшибка Ollama. "+data
        if kind=="end":
            if self.sources:
                self.reply.raw+="\n\n**Источники поиска**\n\n"+"\n\n".join(self.sources).replace("\n","  \n")
            if self.cancel.is_set():
                self.stats="Остановлено"
                if not self.reply.raw:self.reply.raw="Генерация остановлена."
            self.busy=False
            self.go.setText("Отправить  ↑")
            for w in (self.agent,self.new,self.list,self.remove,self.settings,self.tools,self.search): w.setEnabled(True)
            self.input.setFocus()
        info="\n".join([self.source+"  ·  "+(self.stats or "Генерация…")]+self.steps)
        self.reply.refresh("assistant",info,self.busy)
        if not self.busy: self.store("assistant",self.reply.raw,info)
        bar=self.scroll.verticalScrollBar()
        if bar.maximum()-bar.value()<100 or not self.busy: self.bottom()

    def closeEvent(self,event):
        if self.busy:
            self.cancel.set()
            event.ignore()
            QTimer.singleShot(400,self.close)
        else:
            self.db.close()
            event.accept()

if __name__=="__main__":
    app=QApplication(sys.argv)
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyleSheet(STYLE)
    win=Window()
    win.show()
    sys.exit(app.exec())



