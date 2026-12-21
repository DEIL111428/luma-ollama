"""Run with the names of installed local models. No chat data or tools."""

import json
import sys
import time

import engine as e


def compare(name, ctx):
    if name not in e.models():
        raise ValueError(f"Модель не установлена локально: {name}")
    for i in range(4):
        body = {
            "model": name,
            "stream": True,
            "think": False,
            "logprobs": True,
            "keep_alive": "15m",
            "options": {
                "num_ctx": ctx,
                "num_predict": 96 if i else 4,
                "temperature": 0.3,
                "seed": 42,
            },
            "messages": [
                {"role": "system", "content": e.DEFAULT["system"]},
                {
                    "role": "user",
                    "content": f"Номер {i}. Перечисли 20 способов ускорить программу на Python. Поясни каждый пункт.",
                },
            ],
        }
        start = time.perf_counter()
        first = None
        with e.api("chat", body) as response:
            for line in response:
                data = json.loads(line)
                if data.get("error"):
                    raise RuntimeError(data["error"])
                if first is None and data.get("message", {}).get("content"):
                    first = time.perf_counter() - start
        if not data.get("done") or first is None:
            raise RuntimeError("Нет ответа")
        print(
            name,
            ctx,
            i,
            data["eval_count"],
            round(data["eval_count"] * 1e9 / data["eval_duration"], 2),
            round(first, 2),
            round(time.perf_counter() - start, 2),
            flush=True,
        )


if __name__ == "__main__":
    print("model context run tokens tok/s first_s total_s")
    for model in sys.argv[1:]:
        compare(model, 8192)
