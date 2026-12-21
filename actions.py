"""Fixed tool interfaces. Only the UI can authorize an external action."""
import desktop_tools as desktop
import excel_tools as excel
import office_tools as office
import difflib
from review import Preview
import html
import os
from pathlib import Path
import re
import subprocess
import programs
import tempfile
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.request import build_opener, HTTPRedirectHandler, Request
from xml.etree import ElementTree
from uuid import uuid4

SYSTEM = Path(os.environ["SystemRoot"]) / "System32"
APPS = {"calculator": ("Калькулятор", SYSTEM / "calc.exe"),
        "notepad": ("Блокнот", SYSTEM / "notepad.exe"),
        "paint": ("Paint", Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WindowsApps/mspaint.exe")}
APPS.update(desktop.PROGRAMS)
LABELS = {"open_site":"Сайт","window":"Управление окном","document":"Чтение документа","open_document":"Открытие документа","create_file":"Создание файла", "edit_file":"Изменение файла",
          "web_search":"Поиск в интернете", "launch_app":"Запуск программы"}


LABELS.update(excel.LABELS)

def schema(name, description, *args):
    fields = {a:{"type":"string"} for a in args}
    if name=="window": fields["operation"]["enum"]=list(desktop.VERBS)
    if name in ("launch_app","window"):
        fields["app"]["description"]="Название программы или псевдоним из запроса без аргументов и пути."
    return dict(type="function", function=dict(name=name, description=description,
        parameters=dict(type="object", properties=fields, required=list(args), additionalProperties=False)))


TOOLS = [
    *[schema(key,title+" в XLSX. range — Данные!B2:B6 или пусто для автоопределения.","filename","range") for key,title in excel.LABELS.items() if key not in ("excel_chart","excel_edit_cell")],
    schema("excel_chart","Добавить диаграмму Excel, type: bar или pie.","filename","range","type"),
    schema("excel_edit_cell","Изменить ячейку Excel по адресу B5 или Данные!B5.","filename","address","value"),
    schema("document","Читать DOCX (part = номер фрагмента), PDF (номер страницы), XLSX (Лист!A1:C8). По умолчанию part пуст.","filename","part"),
    schema("open_document","Открыть файл docx/xlsx/pdf из notes в стандартной программе.","filename"),
    schema("open_site","Открыть сайт HTTPS в браузере.","url"),
    schema("window","Управление окном. Показать focus, свернуть minimize, развернуть maximize, восстановить restore, закрыть close.","app","operation"),
    schema("create_file","Создать .txt .md .docx .pdf или .xlsx в notes. В XLSX content — строки через перенос, столбцы через точку с запятой.","filename","content"),
    schema("edit_file","Для XLSX old — адрес ячейки B2, new — значение. В DOCX/TXT/MD замени old на new. Для добавления в конец и PDF old пустой.","filename","old","new"),
    schema("web_search","Искать в интернете по короткому запросу. Возвращает заголовки, ссылки и описания.","query"),
    schema("launch_app","Открыть приложение по названию, например Telegram, VS Code, Steam. Если открыто, показать окно.","app")
]


class Declined(Exception):
    pass


def target(folder, name):
    if (not re.fullmatch(r"[\wА-Яа-яЁё][\w .()\-]{0,88}\.(?:md|txt|docx|xlsx|pdf)", name, re.I)
            or os.path.isreserved(name) or not folder.is_dir()
            or folder.is_symlink() or folder.is_junction()):
        raise ValueError("Разрешены только файлы TXT, MD, DOCX, XLSX и PDF внутри notes.")
    path = folder / name
    if path.is_symlink() or path.is_junction() or path.resolve().parent != folder.resolve():
        raise ValueError("Ссылки запрещены")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Требуется обычный файл без ссылок")
    return path


def write(folder, backups, ask, filename, content=None, old=None, new=None):
    path = target(folder, filename)
    creating = content is not None
    if creating:
        if path.exists():
            raise FileExistsError("Файл уже есть. Используйте edit_file.")
        before, after = "", content
        preview = content
    else:
        if not path.is_file() or path.stat().st_size > 65536:
            raise ValueError("Для правки нужен существующий файл до 64 КиБ.")
        raw = path.read_bytes()
        before = raw.decode("utf-8-sig")
        newline = "\r\n" if "\r\n" in before else "\n"
        old, new = (v.replace("\r\n","\n").replace("\n",newline) for v in (old,new))
        if old and before.count(old) != 1:
            raise ValueError("Нужен ровно один совпадающий фрагмент.")
        after = before.replace(old,new,1) if old else before + new
        preview = "\n".join(difflib.unified_diff(before.splitlines(), after.splitlines(),
                             fromfile="До", tofile="После",lineterm="",n=2))
        if not preview:
            preview = f"До: {before!r}\nПосле: {after!r}"
    if not after.strip() or after == before or len(after.encode()) > 65536 or "\0" in after:
        raise ValueError("Пустой текст, нет изменений или превышен лимит 64 КиБ.")
    ask("Создать файл" if creating else "Изменить файл", str(path), Preview(preview,before=before,after=after),
        "Новый файл в папке notes" if creating else "До записи будет сохранена резервная копия")
    if target(folder,filename) != path:
        raise ValueError("Изменился путь")
    if creating:
        with path.open("xb") as file:
            file.write(after.encode())
        return "Файл создан"
    if path.read_bytes() != raw:
        raise ValueError("Содержимое изменилось после предпросмотра. Повторите запрос.")
    backups.mkdir(parents=True,exist_ok=True)
    backup = backups / (uuid4().hex[:12]+"-"+filename)
    with backup.open("xb") as file:
        file.write(raw)
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
        temp = Path(tmp.name)
        tmp.write(after.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"))
    try:
        if target(folder, filename).read_bytes() != raw:
            raise ValueError("Файл изменился во время записи.")
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)
    return "Изменения сохранены. Копия: "+backup.name


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def fetch(url, query):
    req = Request(url+urlencode({"q":query}),headers={
        "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"})
    with build_opener(NoRedirect).open(req, timeout=10) as stream:
        return stream.read(750000).decode("utf-8",errors="replace")


def clean(s):
    return " ".join(html.unescape(re.sub("<[^>]+>","",s)).split())


def duck(query):
    data = fetch("https://html.duckduckgo.com/html/?",query)
    for block in data.split('class="result__a"')[1:]:
        m=re.search(r'href="([^"]+)"[^>]*>(.*?)</a>',block,re.S)
        if not m: continue
        url=html.unescape(m[1])
        url=parse_qs(urlsplit(url).query).get("uddg",[url])[0]
        snippet=re.search(r'class="result__snippet"[^>]*>(.*?)</a>',block,re.S)
        yield clean(m[2]),url,clean(snippet[1]) if snippet else ""


def bing(query):
    data=fetch("https://www.bing.com/search?format=rss&",query)
    if "<!DOCTYPE" in data.upper(): raise ValueError("Неверный RSS")
    for item in ElementTree.fromstring(data).findall("./channel/item"):
        yield tuple(clean(item.findtext(k) or "") for k in ("title","link","description"))


def search(query):
    for provider in (duck,bing):
        found=[]
        try:
            for title,url,summary in provider(query):
                loc=urlsplit(url)
                if (loc.scheme not in ("https","http") or not loc.hostname or loc.username
                    or len(url)>250 or re.search(r'[\s<>\x00-\x1f]',url) or not title):
                    continue
                found.append((title[:90],url,summary[:175]))
                if len(found)==3: break
            if found: return found
        except (OSError,ValueError,ElementTree.ParseError):
            continue
    raise RuntimeError("Поиск недоступен или нет результатов. Попробуйте позже.")


def run_program(catalog,app,operation,ask,stopped):
    def verify(entry):
        catalog.verify(entry)
        if stopped():raise Declined("Запрос остановлен.")
    verify(app)
    if operation or desktop.windows(app):
        result=desktop.control(app,operation or "focus",ask,None,verify)
    else:
        background=desktop.running(app)
        notice=app.source+" · Без аргументов и командной оболочки. Проверьте источник приложения."
        if background:notice+=" Процесс уже работает без доступного окна. Повторный запуск может открыть второй экземпляр."
        ask("Запустить программу",app.name,app.target,notice)
        verify(app)
        if desktop.windows(app) or (not background and desktop.running(app)):raise ValueError("Приложение уже открыто. Повторите запрос для переключения.")
        if stopped():raise Declined("Запрос остановлен.")
        if app.packaged:programs.activate_package(app)
        else:subprocess.Popen([app.target],executable=app.target,cwd=SYSTEM,shell=False)
        result="Команда запуска передана Windows: "+app.name
    if operation in (None,"focus","restore","maximize"):catalog.remember(app)
    return result


def execute(name, args, folder, backups, approve, emit, catalog=None, stopped=lambda:False):
    spec=next(t["function"] for t in TOOLS if t["function"]["name"]==name)
    required=set(spec["parameters"]["required"])
    if name=="excel_analyze" and isinstance(args,dict) and "income" in args:required.add("income")
    if not isinstance(args,dict) or set(args)!=required or not all(
        isinstance(v,str) and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]",v)
        for v in args.values()):
        raise ValueError("Некорректные параметры инструмента")
    def ask(*info):
        if stopped() or not approve or not approve(*info) or stopped():
            raise Declined("Действие отменено. Запрос остановлен.")
    if name=="open_site": return desktop.open_site(args["url"],ask)
    if name in ("launch_app","window"):
        if catalog is None:
            # Standalone callers without a desktop session keep the original allowlist.
            catalog=programs.Catalog(backups.parent,APPS)
            if catalog.prefs is not None:
                for title,path in APPS.values():
                    try:catalog.entries.append(programs.executable(path,"Windows",title))
                    except (OSError,ValueError):continue
                catalog.loaded=True
        app=catalog.find(args["app"],ask)
        if name=="window" and not args["operation"]:raise ValueError("Выберите операцию.")
        return run_program(catalog,app,args.get("operation"),ask,stopped)
    if "filename" in args:
        filename=args["filename"]
        path=target(folder,filename)
        if name in excel.LABELS:
            if path.suffix.lower()!=".xlsx" or not path.is_file():raise ValueError("Нужен существующий файл XLSX в notes.")
            def recheck():
                if stopped():raise Declined("Действие отменено.")
                return target(folder,filename)
            if name=="excel_edit_cell":
                return office.save(path,backups,ask,recheck,args["value"],args["address"])
            raw=office.load(path)
            src=office.checked(raw,".xlsx")
            if name in ("excel_chart","excel_format"):
                result,preview=excel.modify(src,name,args["range"],args.get("type"))
                return office.publish(path,backups,ask,recheck,raw,result,preview)
            return excel.report(src,name,args["range"],args.get("income",""))
        if path.suffix.lower() in office.EXT:
            if name=="document": return office.read(path,args["part"])
            if name=="open_document":
                if not path.is_file(): raise ValueError("Документ не найден.")
                ask("Открыть документ",path.name,str(path),"Открывайте только доверенные файлы.")
                os.startfile(target(folder,filename))
                return "Файл передан Windows"
            return office.save(path,backups,ask,lambda:target(folder,filename),
                               args.get("content",args.get("new")),args.get("old"))
        if name in ("document","open_document"): raise ValueError("Нужен DOCX, XLSX или PDF.")
    if name in ("create_file","edit_file"):
        return write(folder,backups,ask,**args)
    query=args["query"].strip()
    if not 1<=len(query)<=200 or not query.isprintable():
        raise ValueError("Введите запрос до 200 символов в одну строку")
    ask("Поиск в интернете","DuckDuckGo  ·  при недоступности — Bing",query,
        "Поисковику будет передан текст выше. Проверьте личные данные.")
    hits=search(query)
    emit("sources",[(title,url) for title,url,_ in hits])
    return "\n".join(f"[{i}] {title} ({urlsplit(url).hostname}): {snippet}"
                     for i,(title,url,snippet) in enumerate(hits,1))

