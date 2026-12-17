"""Локальная проверка Ollama. Запуск в Windows: py check_ollama.py"""
import json
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk
from urllib.request import build_opener, ProxyHandler, Request

API = "http://127.0.0.1:11434/api/"
MODEL = "qwen3.5:4b"
http = build_opener(ProxyHandler({}))
events = queue.Queue()


def request(path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    return http.open(Request(API + path, data=body,
                             headers={"Content-Type": "application/json"}), timeout=300)


def read(path):
    with request(path) as response:
        return json.load(response)


def run(question):
    try:
        version = read("version")["version"]
        events.put(("version", f"Ollama {version}   /   127.0.0.1:11434"))
        models = {m["name"]: m for m in read("tags")["models"]}
        if MODEL not in models:
            events.put(("status", "Загрузка модели через /api/pull"))
            last = 0
            with request("pull", {"model": MODEL, "stream": True}) as response:
                for line in response:
                    item = json.loads(line)
                    if "error" in item:
                        raise RuntimeError(item["error"])
                    if item.get("total", 0) > 10**8:
                        done, total = item.get("completed", 0), item["total"]
                        if time.monotonic() - last > 0.3:
                            events.put(("progress", (done, total)))
                            last = time.monotonic()
                    elif "total" not in item:
                        events.put(("status", item["status"]))
            models = {m["name"]: m for m in read("tags")["models"]}
        model = models[MODEL]
        events.put(("ready", f'{model["size"]/1e9:.2f} ГБ   •   {model["details"]["quantization_level"]}   •   контекст 2048'))
        start = time.perf_counter()
        first = None
        payload = {"model": MODEL, "messages": [{"role": "user", "content": question}],
                   "think": False, "stream": True, "keep_alive": "2m",
                   "options": {"num_ctx": 2048, "num_predict": 180, "temperature": 0}}
        with request("chat", payload) as response:
            for line in response:
                item = json.loads(line)
                if "error" in item:
                    raise RuntimeError(item["error"])
                part = item.get("message", {}).get("content", "")
                if part:
                    if first is None:
                        first = time.perf_counter() - start
                    events.put(("text", part))
                if item.get("done"):
                    if first is None:
                        raise RuntimeError("Пустой ответ")
                    speed = item["eval_count"] * 1e9 / item["eval_duration"]
                    events.put(("status", f'Первый текст через {first:.1f} с     •     Всего {time.perf_counter()-start:.1f} с     •     {item["eval_count"]} токенов     •     {speed:.1f} токенов/с'))
                    return
            raise RuntimeError("Соединение прервано")
    except Exception as error:
        events.put(("status", "Ошибка запроса. Проверьте, запущена ли Ollama."))
        events.put(("text", str(error)))
    finally:
        events.put(("end", None))


def submit():
    question = entry.get().strip()
    if not question or button.instate(["disabled"]):
        return
    button.config(state="disabled")
    entry.config(state="readonly")
    output.config(state="normal")
    output.delete("1.0", "end")
    status.config(text="Подключение к локальному серверу…")
    threading.Thread(target=run, args=(question,), daemon=True).start()


def update():
    while not events.empty():
        kind, value = events.get()
        if kind == "version":
            server.config(text=value)
        elif kind == "status":
            status.config(text=value)
        elif kind == "progress":
            done, total = value
            status.config(text="Загрузка через /api/pull…")
            bar["value"] = done / total * 100
            details.config(text=f"Текущий файл модели     {done/1e9:.2f} из {total/1e9:.2f} ГБ     •     {done/total:.1%}")
        elif kind == "ready":
            details.config(text=value)
            bar["value"] = 100
            status.config(text="Модель установлена. Ожидание ответа…")
        elif kind == "text":
            output.insert("end", value)
            output.see("end")
        elif kind == "end":
            output.config(state="disabled")
            entry.config(state="normal")
            button.config(state="normal")
    root.after(80, update)


root = tk.Tk()
root.title("Qwen3.5 4B — проверка Ollama на Python")
bg = "#eef3f8"
root.config(bg=bg, padx=26, pady=20)
def label(value, size=11, color="#183047"):
    widget = tk.Label(root, text=value, bg=bg, fg=color, font=("Segoe UI", size), anchor="w")
    widget.pack(fill="x", pady=4)
    return widget

server = label("Ollama   /   локальный сервер", 11, "#006962")
label("Qwen3.5 4B", 20)
details = label("Проверка модели")
bar = ttk.Progressbar(root)
bar.pack(fill="x", pady=6)
label("Запрос", 11)
entry = ttk.Entry(root, font=("Segoe UI", 12), width=78)
entry.insert(0, "Сколько будет 17 × 23? Объясни вычисление по-русски в двух предложениях.")
entry.pack(fill="x", ipady=5)
status = label("", 11, "#006962")
output = tk.Text(root, height=7, width=70, wrap="word", font=("Segoe UI", 12),
                 fg="#183047", relief="flat", padx=12, pady=10)
output.pack(fill="both", expand=True, pady=6)
button = ttk.Button(root, text="Отправить новый запрос", command=submit)
button.pack(anchor="e", pady=5)
root.bind("<Return>", lambda event: submit())
root.after(200, submit)
root.after(80, update)
root.mainloop()


