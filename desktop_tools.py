"""Confirmed HTTPS and named application windows."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
import win32api
import win32con as wc
import win32gui as gui
import win32process

OFFICE=Path(os.environ["ProgramFiles"])/"Microsoft Office/Root/Office16"
PROGRAMS={"word":("Microsoft Word",OFFICE/"WINWORD.EXE"),
          "excel":("Microsoft Excel",OFFICE/"EXCEL.EXE")}
EXES={"word":{"winword.exe"},"excel":{"excel.exe"},"calculator":{"calculatorapp.exe","calculator.exe","calc.exe"},
      "notepad":{"notepad.exe"},"paint":{"mspaint.exe","paintstudio.view.exe"}}
VERBS={"minimize":"Свернуть","maximize":"Развернуть","restore":"Восстановить","close":"Закрыть"}


def key_for(app):
    key=app.lower().strip().removesuffix(".exe")
    return {"калькулятор":"calculator","блокнот":"notepad","calc":"calculator","mspaint":"paint",
         "ворд":"word","winword":"word","эксель":"excel","microsoft word":"word","microsoft excel":"excel"}.get(key,key)


def https_url(value):
    url=value.strip()
    if "://" not in url: url="https://"+url
    if len(url)>1800 or not url.isprintable() or re.search(r'[\s\\<>"\x60]',url):
        raise ValueError("Недопустимый адрес сайта.")
    parsed=urlsplit(url)
    host=parsed.hostname or ""
    if (parsed.scheme!="https" or parsed.username is not None or parsed.port not in (443,None)
        or parsed.netloc.lower() not in (host,host+":443")
        or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}",host)
        or host.endswith((".localhost",".local",".internal",".lan"))):
        raise ValueError("Укажите HTTPS-адрес без логина и пароля.")
    return url


def open_site(url,ask):
    url=https_url(url)
    ask("Открыть сайт",urlsplit(url).hostname,url,"Адрес откроется в браузере по умолчанию. Проверьте домен.")
    os.startfile(url)
    return "Адрес передан браузеру"


def process_name(hwnd):
    pid=win32process.GetWindowThreadProcessId(hwnd)[1]
    handle=win32api.OpenProcess(wc.PROCESS_QUERY_INFORMATION|wc.PROCESS_VM_READ,False,pid)
    try: return Path(win32process.GetModuleFileNameEx(handle,0)).name.lower()
    finally: handle.Close()


def belongs(hwnd,key):
    try:
        exe=process_name(hwnd)
        if exe in EXES[key]: return True
        if exe=="applicationframehost.exe":
            children=[]
            def collect(child,_):
                try: children.append(process_name(child))
                except Exception: pass
                return True
            gui.EnumChildWindows(hwnd,collect,None)
            return bool(set(children)&EXES[key])
    except Exception: pass
    return False


def windows(key):
    found=[]
    def visit(h,_):
        if gui.IsWindowVisible(h) and gui.GetWindowText(h) and not gui.GetWindow(h,wc.GW_OWNER) and belongs(h,key):
            found.append((h,win32process.GetWindowThreadProcessId(h)[1],gui.GetWindowText(h)))
        return True
    gui.EnumWindows(visit,None)
    return found


def control(app,operation,ask,programs):
    key=key_for(app)
    op=operation.strip().lower()
    op={v.lower():k for k,v in VERBS.items()}.get(op,op)
    if key not in EXES or op not in VERBS: raise ValueError("Недопустимая программа или операция.")
    candidates=windows(key)
    if not candidates: raise ValueError("Нет открытого окна этой программы.")
    hwnd,pid,title=candidates[0]
    ask(VERBS[op]+" окно",programs[key][0],title,
        "Программа может запросить сохранение. Закрытие не принудительное." if op=="close"
        else "Действие относится только к указанному окну.")
    if (hwnd,pid,title) not in windows(key): raise ValueError("Окно изменилось. Повторите действие.")
    if op=="close":
        gui.PostMessage(hwnd,wc.WM_CLOSE,0,0)
        return "Запрошено закрытие. Проверьте диалог сохранения."
    gui.ShowWindow(hwnd,{"restore":wc.SW_RESTORE,"minimize":wc.SW_MINIMIZE,"maximize":wc.SW_MAXIMIZE}[op])
    status=gui.GetWindowPlacement(hwnd)[1]
    if op=="minimize" and not gui.IsIconic(hwnd): raise ValueError("Окно не свернулось.")
    if op=="maximize" and status!=wc.SW_SHOWMAXIMIZED: raise ValueError("Программа не развернула окно.")
    if op=="restore" and gui.IsIconic(hwnd): raise ValueError("Окно не восстановлено.")
    return {"restore":"Окно восстановлено","minimize":"Окно свёрнуто","maximize":"Окно развёрнуто"}[op]

