"""Confirmed HTTPS and named application windows."""

import ctypes
import os
import re
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urlsplit

import win32api
import win32con as wc
import win32gui as gui
import win32process

from programs import Program
from review import Preview

OFFICE = Path(os.environ["ProgramFiles"]) / "Microsoft Office/Root/Office16"
PROGRAMS = {
    "word": ("Microsoft Word", OFFICE / "WINWORD.EXE"),
    "excel": ("Microsoft Excel", OFFICE / "EXCEL.EXE"),
}
EXES = {
    "word": {"winword.exe"},
    "excel": {"excel.exe"},
    "calculator": {"calculatorapp.exe", "calculator.exe", "calc.exe"},
    "notepad": {"notepad.exe"},
    "paint": {"mspaint.exe", "paintstudio.view.exe"},
}
VERBS = {
    "focus": "Показать",
    "minimize": "Свернуть",
    "maximize": "Развернуть",
    "restore": "Восстановить",
    "close": "Закрыть",
}


def key_for(app):
    key = app.lower().strip().removesuffix(".exe")
    return {
        "калькулятор": "calculator",
        "блокнот": "notepad",
        "calc": "calculator",
        "mspaint": "paint",
        "ворд": "word",
        "winword": "word",
        "эксель": "excel",
        "microsoft word": "word",
        "microsoft excel": "excel",
    }.get(key, key)


def https_url(value):
    url = value.strip()
    if "://" not in url:
        url = "https://" + url
    if len(url) > 1800 or not url.isprintable() or re.search(r'[\s\\<>"\x60]', url):
        raise ValueError("Недопустимый адрес сайта.")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.port not in (443, None)
        or parsed.netloc.lower() not in (host, host + ":443")
        or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host
        )
        or host.endswith((".localhost", ".local", ".internal", ".lan"))
    ):
        raise ValueError("Укажите HTTPS-адрес без логина и пароля.")
    return url


def open_site(url, ask):
    url = https_url(url)
    ask(
        "Открыть сайт",
        urlsplit(url).hostname,
        url,
        "Адрес откроется в браузере по умолчанию. Проверьте домен.",
    )
    os.startfile(url)
    return "Адрес передан браузеру"


def process_matches(pid, app):
    handle = win32api.OpenProcess(0x1000, False, pid)
    try:
        size = wintypes.DWORD(32768)
        value = ctypes.create_unicode_buffer(size.value)
        if isinstance(app, Program) and app.packaged:
            status = ctypes.windll.kernel32.GetApplicationUserModelId(
                wintypes.HANDLE(int(handle)), ctypes.byref(size), value
            )
            return status == 0 and value.value.casefold() == app.key
        if not ctypes.windll.kernel32.QueryFullProcessImageNameW(
            wintypes.HANDLE(int(handle)), 0, value, ctypes.byref(size)
        ):
            return False
        path = Path(value.value)
        if isinstance(app, Program):
            return str(path).casefold() == app.key
        return path.name.casefold() in EXES[app]
    finally:
        handle.Close()


def identity(hwnd, app):
    return process_matches(win32process.GetWindowThreadProcessId(hwnd)[1], app)


def running(app):
    for pid in win32process.EnumProcesses():
        if not pid:
            continue
        try:
            if process_matches(pid, app):
                return True
        except (OSError, win32api.error):
            continue
    return False


def belongs(hwnd, key):
    try:
        if identity(hwnd, key):
            return True
        if (
            not isinstance(key, Program)
            or not key.packaged
            or gui.GetClassName(hwnd) != "ApplicationFrameWindow"
        ):
            return False
        children = []

        def collect(child, _):
            try:
                if identity(child, key):
                    children.append(child)
            except (OSError, win32api.error):
                pass
            return True

        gui.EnumChildWindows(hwnd, collect, None)
        return bool(children)
    except (OSError, win32api.error):
        return False


def windows(key):
    found = []

    def visit(h, _):
        if (
            gui.IsWindowVisible(h)
            and gui.GetWindowText(h)
            and not gui.GetWindow(h, wc.GW_OWNER)
            and belongs(h, key)
        ):
            found.append(
                (h, win32process.GetWindowThreadProcessId(h)[1], gui.GetWindowText(h))
            )
        return True

    gui.EnumWindows(visit, None)
    return found


def control(app, operation, ask, programs, verify=None):
    key = app if isinstance(app, Program) else key_for(app)
    op = operation.strip().lower()
    op = {v.lower(): k for k, v in VERBS.items()}.get(op, op)
    if (not isinstance(key, Program) and key not in EXES) or op not in VERBS:
        raise ValueError("Недопустимая программа или операция.")
    candidates = windows(key)
    if not candidates:
        raise ValueError("Нет открытого окна этой программы.")
    review = Preview(
        candidates[0][2] if len(candidates) == 1 else "Выберите окно",
        windows=tuple(candidates),
        selected=candidates[0] if len(candidates) == 1 else None,
    )
    if isinstance(key, Program):
        review.details["target"] = key.target
    ask(
        VERBS[op] + " окно",
        key.name if isinstance(key, Program) else programs[key][0],
        review,
        "Проверьте несохранённые данные. Программа может запросить сохранение. Закрытие не принудительное."
        if op == "close"
        else "Действие относится только к указанному окну.",
    )
    if review.details["selected"] not in candidates:
        raise ValueError("Выберите конкретное окно.")
    hwnd, pid, title = review.details["selected"]
    if verify:
        verify(key)
    if (hwnd, pid, title) not in windows(key):
        raise ValueError("Окно изменилось. Повторите действие.")
    if op == "focus":
        if gui.IsIconic(hwnd):
            gui.ShowWindow(hwnd, wc.SW_RESTORE)
        try:
            gui.SetForegroundWindow(hwnd)
        except win32api.error:
            pass
        if gui.GetForegroundWindow() != hwnd:
            gui.FlashWindow(hwnd, True)
            return "Windows ограничила переключение. Окно отмечено на панели задач."
        return "Окно показано"
    if op == "close":
        gui.PostMessage(hwnd, wc.WM_CLOSE, 0, 0)
        return "Запрошено закрытие. Проверьте диалог сохранения."
    gui.ShowWindow(
        hwnd,
        {
            "restore": wc.SW_RESTORE,
            "minimize": wc.SW_MINIMIZE,
            "maximize": wc.SW_MAXIMIZE,
        }[op],
    )
    status = gui.GetWindowPlacement(hwnd)[1]
    if op == "minimize" and not gui.IsIconic(hwnd):
        raise ValueError("Окно не свернулось.")
    if op == "maximize" and status != wc.SW_SHOWMAXIMIZED:
        raise ValueError("Программа не развернула окно.")
    if op == "restore" and gui.IsIconic(hwnd):
        raise ValueError("Окно не восстановлено.")
    return {
        "restore": "Окно восстановлено",
        "minimize": "Окно свёрнуто",
        "maximize": "Окно развёрнуто",
    }[op]
