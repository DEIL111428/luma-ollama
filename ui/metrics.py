"""Live and final generation statistics."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QProgressBar

from .theme import label, layout, row


def decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def number(value: int) -> str:
    return f"{value:,}".replace(",", "\u202f")


def total(rounds, key):
    if all(key in part for part in rounds):
        return sum(part[key] for part in rounds)
    return None


class MetricsBar(QFrame):
    def __init__(self, data=None, details=None):
        super().__init__()
        box = layout(self, gap=4)
        box.setContentsMargins(0, 8, 0, 0)
        self.speed = label("", 13, "#526d69")
        self.line = row(box, self.speed, None)
        self.context = QFrame()
        group = layout(self.context, True, gap=8)
        self.line.addWidget(self.context)
        self.usage = label("", 13, "#087565", 600)
        group.addWidget(self.usage)
        self.gauge = QProgressBar()
        self.gauge.setTextVisible(False)
        self.gauge.setFixedSize(72, 6)
        group.addWidget(self.gauge)
        self.color = None
        if data is not None:
            self.finalize(data, details, box)

    def cloud_usage(self, data):
        final = "elapsed" in data
        parts = []
        if data.get("speed") is not None:
            parts.append("≈ " + decimal(data["speed"]) + " ток/с")
        if data.get("generated") is not None:
            parts.append(("" if final else "≈ ") + number(data["generated"]) + " ток.")
        if final:
            if data.get("generated") and data["elapsed"] > 0:
                parts.insert(
                    0, "≈ " + decimal(data["generated"] / data["elapsed"]) + " ток/с"
                )
            parts.append(decimal(data["elapsed"]) + " с")
        self.speed.setText("  ·  ".join(parts) or "Codex")
        self.speed.setToolTip(
            "Во время ответа показана оценка по тексту. Итоговая скорость — выходные токены Codex за всё время запроса, включая сеть, инструменты и ожидание разрешений."
        )
        ready = bool(
            data.get("context")
            and data.get("prompt") is not None
            and data.get("output") is not None
        )
        self.context.setVisible(ready)
        if ready:
            self.set_context(data["prompt"], data["output"], data["context"], True)
            self.context.setToolTip(
                f"Последний вызов Codex · вход {data['prompt']} + выход {data['output']} из {data['context']} токенов"
            )
        self.arrange()

    def update_live(self, data):
        if data.get("cloud"):
            self.cloud_usage(data)
            return
        rate = data["speed"]
        speed = f"{decimal(rate)} ток/с" if rate is not None else "— ток/с"
        prefix = "≈ " if data["approx"] else ""
        self.speed.setText(f"{speed}  ·  {prefix}{number(data['generated'])} ток.")
        self.speed.setToolTip(
            "Скорость за последние 3 секунды генерации и число полученных токенов по всем вызовам модели. Знак ≈ означает оценку по тексту."
        )
        self.set_context(data["prompt"], data["output"], data["context"], True)
        self.arrange()

    def set_context(self, prompt, output, capacity, live=False):
        used = prompt + output
        percent = min(100, 100 * used / capacity)
        color = (
            "#b42318" if percent >= 95 else "#92400e" if percent >= 80 else "#087565"
        )
        value = f"Контекст ≈ {decimal(percent) if live else round(percent)} %"
        self.gauge.setRange(0, capacity)
        self.gauge.setValue(min(used, capacity))
        self.usage.setText(value)
        self.gauge.setAccessibleName(value)
        if self.color != color:
            self.color = color
            self.usage.setStyleSheet(f"font-size:13px;color:{color};font-weight:600")
            self.gauge.setStyleSheet(
                "QProgressBar{background:#dce9e6;border:none;border-radius:3px} QProgressBar::chunk{background:"
                + color
                + ";border-radius:3px}"
            )
        explanation = f"Вход {number(prompt)} + генерация {number(output)} из {number(capacity)} токенов. Свободно примерно {number(max(0, capacity - used))}."
        self.context.setToolTip(
            explanation
            + "\nОценка для последнего вызова с учётом настроенного окна. Модель может сдвигать контекст."
        )
        if live:
            self.context.setToolTip(
                "Предварительная оценка входа и генерации. После ответа Luma уточнит данные по счётчикам Ollama.\n"
                + explanation
            )
        return explanation

    def finalize(self, data, details, box):
        if data.get("cloud"):
            self.cloud_usage(data)
            extra = [
                details.text(),
                f"До начала текста — {decimal(data['first_text'])} с.",
            ]
            if data.get("omitted"):
                extra.append(f"Ранних сообщений вне окна — {data['omitted']}.")
            details.setText("\n".join(extra))
            return
        rounds = data["rounds"]
        last = rounds[-1]
        generated = total(rounds, "eval_count")
        duration = total(rounds, "eval_duration")
        summary = []
        extra = [details.text()]
        if generated is not None:
            if duration:
                summary.append(f"{decimal(generated * 1e9 / duration)} ток/с")
            summary.append(f"{number(generated)} ток.")
        summary.append(f"{decimal(data['elapsed'])} с")
        self.speed.setText("  ·  ".join(summary))
        self.speed.setToolTip(
            "Средняя скорость генерации, всего сгенерировано токенов и время запроса, включая действия агента и ожидание подтверждения."
        )
        if len(rounds) > 1:
            extra.append(
                f"Вызовов модели — {len(rounds)}. Скорость и время суммарные, контекст показан для последнего вызова."
            )
        if "prompt_eval_count" in last and "eval_count" in last and data.get("context"):
            prompt = last["prompt_eval_count"]
            output = last["eval_count"]
            capacity = data["context"]
            explanation = self.set_context(prompt, output, capacity)
            extra.append(explanation)
            if "prompt_eval_cached_count" in last:
                extra.append(
                    f"Из кэша — {number(last['prompt_eval_cached_count'])} входных токенов."
                )
        else:
            self.context.hide()
            extra.append("Ollama не вернула все счётчики для оценки контекста.")
        if data.get("omitted"):
            extra.append(
                f"Ранних сообщений вне окна — {data['omitted']}. Они сохранены в истории."
                + (
                    " Переданы краткие выдержки диалога."
                    if data.get("condensed")
                    else ""
                )
            )
        if data.get("first_text") is not None:
            extra.append(f"До начала текста — {decimal(data['first_text'])} с.")
        for key, name in (
            ("load_duration", "Загрузка модели"),
            ("prompt_eval_duration", "Обработка входа"),
            ("eval_duration", "Генерация"),
            ("total_duration", "Всего в Ollama"),
        ):
            ns = total(rounds, key)
            if ns is not None:
                extra.append(f"{name} — {decimal(ns / 1e9)} с.")
        extra.append(f"Лимит генерации на вызов — {number(data['limit'])} токенов.")
        if data.get("limited"):
            box.addWidget(label("Достигнут лимит генерации", 13, "#92400e", 600))
        details.setText("\n".join(extra))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        if self.context.isHidden():
            return
        compact = (
            self.width()
            < self.speed.sizeHint().width() + self.context.sizeHint().width() + 24
        )
        self.line.setDirection(
            self.line.Direction.TopToBottom
            if compact
            else self.line.Direction.LeftToRight
        )
        self.line.setSpacing(4 if compact else 8)
        self.line.setAlignment(self.context, Qt.AlignLeft if compact else Qt.AlignRight)
