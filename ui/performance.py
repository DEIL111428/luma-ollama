"""Non-modal Windows performance monitor. No access to prompts or files."""

import json
import threading
from collections import defaultdict

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QProgressBar

import engine as e

from .metrics import MetricsBar, decimal, number, total
from .theme import Dialog, label, note, row


def gpu_load(samples):
    engines = defaultdict(float)
    for name, value in samples.items():
        engines[name.partition("luid_")[2]] += value
    return min(100, max(engines.values())) if engines else None


def placement(model):
    if model is None:
        return "Облако OpenAI · нагрузка ниже относится к этому ПК"
    with e.api("ps", timeout=1) as response:
        models = json.load(response)["models"]
    for entry in models:
        if model in (entry.get("model"), entry.get("name")):
            size = entry.get("size")
            gpu = entry.get("size_vram")
            if not size or gpu is None:
                return "Распределение неизвестно"
            pct = round(100 * gpu / size)
            return (
                f"CPU {100 - pct} %   ·   GPU {pct} %   ·   {decimal(size / 2**30)} ГиБ"
            )
    return "Модель выгружена"


def monitor(done, signal, model):
    from winreg import HKEY_LOCAL_MACHINE, OpenKey, QueryValueEx

    import win32api
    import win32pdh as pdh

    cpu = "Процессор"
    try:
        with OpenKey(
            HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        ) as key:
            cpu = QueryValueEx(key, "ProcessorNameString")[0].strip()
    except OSError:
        pass
    query = pdh.OpenQuery()
    try:
        counters = []
        for path in (
            r"\Processor(_Total)\% Processor Time",
            r"\GPU Engine(*)\Utilization Percentage",
        ):
            try:
                counters.append(pdh.AddEnglishCounter(query, path))
            except pdh.error:
                counters.append(None)
        while not done.is_set():
            load = gpu = None
            try:
                pdh.CollectQueryData(query)
                if counters[0]:
                    load = pdh.GetFormattedCounterValue(
                        counters[0], pdh.PDH_FMT_DOUBLE
                    )[1]
                if counters[1]:
                    gpu = gpu_load(
                        pdh.GetFormattedCounterArray(counters[1], pdh.PDH_FMT_DOUBLE)
                    )
            except pdh.error:
                pass
            memory = win32api.GlobalMemoryStatusEx()
            try:
                status = placement(model)
            except (OSError, ValueError, KeyError):
                status = "Нет данных Ollama"
            if done.is_set():
                return
            try:
                signal.emit((cpu, load, gpu, memory, status))
            except RuntimeError:
                return
            done.wait(1)
    finally:
        pdh.CloseQuery(query)


class Performance(Dialog):
    sampled = Signal(object)

    def __init__(self, parent):
        super().__init__(parent, "Производительность", "Модель и профиль", 520, 580)
        self.cancel.setText("Закрыть")
        self.cloud = parent.cloud()
        self.box.addWidget(
            label(
                "Codex · GPT-6 Luna" if self.cloud else parent.cfg["model"],
                17,
                "#087565",
                600,
            )
        )
        self.placement = note(
            "Вычисления в облаке" if self.cloud else "Проверяем Ollama…"
        )
        self.box.addWidget(self.placement)
        self.bar = MetricsBar()
        self.box.addWidget(self.bar)
        self.context = note("")
        self.box.addWidget(self.context)
        self.box.addWidget(label("Нагрузка системы", 16, "#087565", 600))
        self.meters = []
        for title in (
            "Процессор",
            "Оперативная память",
            "GPU · наиболее загруженный движок",
        ):
            name = label(title)
            value = label("—", 14, "#087565", 600)
            value.setMinimumWidth(60)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row(self.box, name, None, value)
            gauge = QProgressBar()
            gauge.setTextVisible(False)
            gauge.setFixedHeight(8)
            gauge.setAccessibleName(title)
            gauge.setStyleSheet(
                "QProgressBar{border:0;background:#dce9e6;border-radius:4px} QProgressBar::chunk{background:#087565;border-radius:4px}"
            )
            gauge.setValue(0)
            self.box.addWidget(gauge)
            self.meters.append((name, value, gauge))
        self.box.addWidget(
            note(
                (
                    "Вычисления модели идут на сервере OpenAI. "
                    if self.cloud
                    else "Вверху показано распределение модели между CPU и GPU. "
                )
                + "Шкалы учитывают все приложения. Прочерк означает, что счётчик недоступен."
            )
        )
        self.box.addStretch()
        self.sampled.connect(self.show_sample)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.stop_event = threading.Event()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start(250)
        self.stop_event = threading.Event()
        threading.Thread(
            target=monitor,
            args=(
                self.stop_event,
                self.sampled,
                None if self.cloud else self.parent().cfg["model"],
            ),
            daemon=True,
        ).start()

    def hideEvent(self, event):
        self.stop_event.set()
        self.timer.stop()
        super().hideEvent(event)

    def apply(self):
        if not self.parent().busy:
            self.accept()
            self.parent().configure()

    def show_sample(self, data):
        cpu, load, gpu, memory, status = data
        self.placement.setText(status)
        self.meters[0][0].setText(cpu)
        for (_, value, gauge), percent in zip(
            self.meters, (load, memory["MemoryLoad"], gpu)
        ):
            value.setText("—" if percent is None else f"{round(percent)} %")
            gauge.setValue(round(percent or 0))
        size = memory["TotalPhys"]
        self.meters[1][0].setText(
            f"ОЗУ   {decimal((size - memory['AvailPhys']) / 2**30)} из {decimal(size / 2**30)} ГиБ"
        )

    def refresh(self):
        parent = self.parent()
        self.ok.setEnabled(not parent.busy)
        data = parent.usage
        self.bar.setVisible(bool(data))
        if self.cloud:
            self.context.setText("Счётчики Codex появятся после ответа.")
            if data:
                self.bar.update_live(data)
                if (
                    data.get("context")
                    and data.get("prompt") is not None
                    and data.get("output") is not None
                ):
                    self.context.setText(
                        f"Последний вызов · {number(data['prompt'] + data['output'])} из {number(data['context'])} токенов"
                    )
            return
        if not data:
            self.context.setText(
                f"Окно {number(parent.cfg['num_ctx'])} токенов   ·   Ответ до {number(parent.cfg['num_predict'])} токенов"
            )
            return
        if "rounds" in data:
            rounds = data["rounds"]
            last = rounds[-1]
            count = total(rounds, "eval_count")
            duration = total(rounds, "eval_duration")
            if count is None or not duration or "prompt_eval_count" not in last:
                self.bar.hide()
                self.context.setText("Ollama не вернула полную статистику.")
                return
            data = {
                "speed": count * 1e9 / duration,
                "generated": count,
                "approx": False,
                "prompt": last["prompt_eval_count"],
                "output": last["eval_count"],
                "context": data["context"],
            }
        self.bar.update_live(data)
        if "rounds" in parent.usage:
            self.bar.speed.setToolTip(
                "Средняя скорость генерации по счётчикам Ollama за все вызовы ответа."
            )
        state = "Генерация" if parent.busy else "Последний ответ"
        self.context.setText(
            f"{state}   ·   ≈ {number(data['prompt'] + data['output'])} из {number(data['context'])} токенов"
        )
