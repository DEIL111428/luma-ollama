from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QSpinBox, QTextEdit

import engine as e

from .source import FolderSettings
from .theme import Dialog, button, confirm, label, note, row


class Settings(Dialog):
    def __init__(self, parent):
        super().__init__(parent, "Настройки модели", "Сохранить", 640, 760)
        box = self.box
        if parent.cfg.get("provider") == "codex":
            box.addWidget(
                note(
                    "Активен Codex · GPT-6 Luna. Системная инструкция общая. Параметры Ollama ниже задают локальную модель и объём истории, который Luma подготовит для предпросмотра. Параметрами генерации в облаке управляет Codex."
                )
            )
        self.model = QComboBox()
        self.model.setMinimumContentsLength(14)
        self.model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row(box, label("Ollama"), self.model, button("Обновить", parent.check))
        self.status = note("")
        box.addWidget(self.status)
        self.profile = QComboBox()
        self.profile.addItems(["Свои параметры", "Быстрый", "Баланс", "Качество"])
        self.profile.activated.connect(self.set_profile)
        row(box, label("Профиль"), self.profile)
        box.addWidget(label("Память и длина ответа", 16, "#087565", 600))
        self.ctx = QComboBox()
        self.ctx.addItems(["2048", "4096", "8192"])
        self.limit = QSpinBox()
        self.limit.setRange(64, 2048)
        self.limit.setSingleStep(64)
        row(box, label("Контекст"), self.ctx, None, label("Ответ, токенов"), self.limit)
        self.keep = QSpinBox()
        self.keep.setRange(0, 60)
        self.keep.setSuffix(" мин")
        self.keep.setSpecialValueText("Выгружать сразу")
        row(box, label("Держать модель в памяти после ответа"), None, self.keep)
        self.hint = note("")
        box.addWidget(self.hint)
        box.addWidget(label("Дополнительные параметры", 16, "#087565", 600))
        self.temp = QDoubleSpinBox()
        self.temp.setRange(0, 1.5)
        self.temp.setSingleStep(0.1)
        self.think = QCheckBox("Режим рассуждений")
        row(box, label("Температура"), self.temp, None, self.think)
        box.addWidget(
            note(
                "Чем выше температура, тем разнообразнее ответы. Рассуждения требуют времени и поддерживаются не всеми моделями."
            )
        )
        self.count = label("", 13)
        row(
            box,
            label("Системная инструкция", 16, "#087565", 600),
            None,
            self.count,
            button(
                "Восстановить",
                lambda: self.prompt.setPlainText(e.DEFAULT["system"]),
                "ghost",
            ),
        )
        self.prompt = QTextEdit()
        self.prompt.setAcceptRichText(False)
        self.prompt.setMinimumHeight(112)
        box.addWidget(self.prompt, 1)
        self.footer.insertWidget(0, button("Сбросить настройки", self.reset, "ghost"))
        self.ctx.currentTextChanged.connect(self.validate)
        self.prompt.textChanged.connect(self.validate)
        self.model.currentTextChanged.connect(self.validate)
        parent.modelsChanged.connect(self.refresh)
        self.folders = FolderSettings(parent.cfg)
        box.addWidget(self.folders)
        self.load(parent.cfg)
        for signal in (
            self.ctx.currentIndexChanged,
            self.limit.valueChanged,
            self.temp.valueChanged,
            self.think.toggled,
        ):
            signal.connect(self.sync_profile)
        self.sync_profile()

    presets = ((4096, 512, 0.3), (8192, 1024, 0.3), (8192, 2048, 0.2))

    def sync_profile(self):
        selected = (int(self.ctx.currentText()), self.limit.value(), self.temp.value())
        self.profile.setCurrentIndex(
            self.presets.index(selected) + 1
            if selected in self.presets and not self.think.isChecked()
            else 0
        )

    def set_profile(self, index):
        if index:
            ctx, limit, temp = self.presets[index - 1]
            self.ctx.setCurrentText(str(ctx))
            self.limit.setValue(limit)
            self.temp.setValue(temp)
            self.think.setChecked(False)
        self.sync_profile()

    def refresh(self):
        current = self.model.currentText() or self.parent().cfg["model"]
        self.model.clear()
        self.model.addItems(list(dict.fromkeys([current] + self.parent().available)))
        self.validate()

    def validate(self):
        p = self.parent()
        name = self.model.currentText()
        self.status.setText(
            "Проверяем Ollama…"
            if p.checking
            else "Ollama недоступна"
            if not p.online
            else "Модель установлена"
            if name in p.available
            else "Модель не установлена"
        )
        maximum = min(2048, int(self.ctx.currentText()) // 2)
        self.limit.setMaximum(maximum)
        self.hint.setText(
            f"Контекст определяет объём памяти диалога. Большое окно требует больше ОЗУ. Ответ от 64 до {maximum} токенов."
        )
        n = len(self.prompt.toPlainText())
        self.count.setText(f"{n} / 800")
        self.count.setStyleSheet("color:#b42318" if n > 800 else "color:#526d69")
        self.ok.setEnabled(n <= 800 and bool(name))

    def load(self, c):
        self.model.clear()
        self.model.addItem(c["model"])
        self.refresh()
        self.ctx.setCurrentText(str(c["num_ctx"]))
        self.validate()
        self.keep.setValue(c.get("keep_alive", 15))
        self.limit.setValue(c["num_predict"])
        self.temp.setValue(c["temperature"])
        self.think.setChecked(c["think"])
        self.prompt.setPlainText(c["system"])

    def reset(self):
        if confirm(
            self,
            "Сбросить настройки?",
            "Значения по умолчанию вступят в силу после сохранения.",
            "Сбросить",
        ):
            self.load(e.DEFAULT)

    def apply(self):
        self.validate()
        if self.ok.isEnabled():
            self.value = (
                self.parent().cfg
                | self.folders.config()
                | {
                    "model": self.model.currentText(),
                    "num_ctx": int(self.ctx.currentText()),
                    "num_predict": self.limit.value(),
                    "temperature": self.temp.value(),
                    "keep_alive": self.keep.value(),
                    "think": self.think.isChecked(),
                    "system": self.prompt.toPlainText(),
                }
            )
            self.accept()
