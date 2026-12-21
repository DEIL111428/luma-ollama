"""Windows application inventory. A model supplies a display name, never a launch target."""

import json
import os
import re
import struct
import tempfile
import threading
import winreg
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import pythoncom
import win32api
import win32com.client
import win32file
from win32com.shell import shell, shellcon

from review import Preview

PACKAGE = re.compile(r"[\w.-]+_[a-z0-9]{13}![\w.-]+", re.ASCII | re.IGNORECASE)
BLOCK = re.compile(
    r"cmd|conhost|wscript|cscript|mshta|powershell(?:_ise)?|pwsh|wt|windowsterminal|bash|sh|wsl|runas|rundll32|regsvr32|msiexec|mmc|regedit|taskmgr|explorer|control|installutil|msbuild|pythonw?[\d.]*|pyw?|node|javaw?s?|pywmanager|msconfig|windbg|termius|dotnet|rubyw?|perl|autoit\d*|autohotkey.*|update|setup|unins.*|install(?:er)?|mintty|putty|ssh|dosbox.*|git-bash",
    re.IGNORECASE,
)
UNSAFE_NAME = re.compile(
    r"terminal|install manager|pythonmanager|windowsPackageManager|commandpalette|термиус|powershell|командная строка|терминал|оболочка|uninstall|удаление|installer|command prompt|script host|linux|ubuntu|debian|kali|shell\b",
    re.IGNORECASE,
)
ALIASES = {
    "telegram": "телеграм|телеграмм|телега|телегу|telegram desktop",
    "discord": "дискорд",
    "code": "vs code|вс код|вс кода|vscode|визуал студио код|visual studio code",
    "chrome": "хром|гугл хром|google chrome",
    "msedge": "edge|эдж|microsoft edge",
    "firefox": "фаерфокс|файрфокс|mozilla firefox",
    "browser": "яндекс браузер|yandex browser|яндекс",
    "steam": "стим",
    "photoshop": "фотошоп|adobe photoshop",
    "winword": "word|ворд|microsoft word",
    "excel": "эксель|эксель таблицы|microsoft excel",
    "notepad": "блокнот",
    "calc": "калькулятор|calculator",
    "mspaint": "paint|пейнт",
    "photos": "фото|фотографии|просмотр фотографий|программа для просмотра фотографий|программу для просмотра фотографий",
    "powerpnt": "презентации|powerpoint",
    "spotify": "спотифай",
    "vlc": "влс",
}
BUILTINS = {
    "microsoft.windowscalculator": "calc",
    "microsoft.windowsnotepad": "notepad",
    "microsoft.paint": "mspaint",
    "microsoft.windows.photos": "photos",
}
CATEGORIES = {
    "браузер": {"chrome", "msedge", "browser", "firefox", "brave", "opera", "vivaldi"},
    "browser": {"chrome", "msedge", "browser", "firefox", "brave", "opera", "vivaldi"},
    "просмотр фото": {"photos", "i_view64", "xnviewmp", "imageglass"},
    "для просмотра фотографий": {"photos", "i_view64", "xnviewmp", "imageglass"},
}


def norm(text):
    return re.sub(r"[^\w+]+|_+", " ", text.casefold().replace("ё", "е")).strip()


def checked_exe(value):
    path = Path(value)
    if (
        not path.is_absolute()
        or len(path.drive) != 2
        or path.suffix.casefold() != ".exe"
        or ":" in str(path)[2:]
        or not str(path).isprintable()
        or win32file.GetDriveType(str(path.anchor)) not in (2, 3)
    ):
        raise ValueError("Выберите локальный EXE-файл.")
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError("Ссылки и перенаправления не поддерживаются.")
    path = path.resolve(strict=True)
    windows = Path(os.environ["SystemRoot"]).resolve()
    if path.is_relative_to(windows) and path.stem.lower() not in {
        "calc",
        "notepad",
        "mspaint",
        "charmap",
        "magnify",
        "snippingtool",
        "write",
        "wmplayer",
    }:
        raise ValueError("Системная утилита недоступна.")
    if (
        not path.is_file()
        or BLOCK.fullmatch(path.stem)
        or UNSAFE_NAME.search(path.stem)
    ):
        raise ValueError("Системные команды, оболочки и установщики запрещены.")
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise ValueError("Неверный формат приложения.")
        f.seek(60)
        offset = int.from_bytes(f.read(4), "little")
        f.seek(offset)
        header = f.read(96)
        if (
            len(header) != 96
            or header[:4] != b"PE\0\0"
            or struct.unpack_from("<H", header, 22)[0] & 0x2000
            or header[92:94] != b"\x02\0"
        ):
            raise ValueError("Разрешены только графические приложения Windows.")
    try:
        pairs = win32api.GetFileVersionInfo(str(path), r"\VarFileInfo\Translation")
        for lang, code in pairs:
            original = win32api.GetFileVersionInfo(
                str(path), rf"\StringFileInfo\{lang:04x}{code:04x}\OriginalFilename"
            )
            if original and BLOCK.fullmatch(Path(original).stem):
                raise ValueError("Системная программа запрещена.")
    except win32api.error:
        pass
    return path


def fingerprint(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@dataclass(frozen=True)
class Program:
    name: str
    target: str
    source: str
    stamp: tuple = ()

    @property
    def key(self):
        return self.target.casefold()

    @property
    def packaged(self):
        return bool(PACKAGE.fullmatch(self.target))

    @property
    def stem(self):
        if self.packaged:
            family = self.key.split("_")[0]
            return BUILTINS.get(family, family.split(".")[-1])
        return Path(self.target).stem.casefold()

    @cached_property
    def terms(self):
        terms = {norm(self.name), norm(self.stem)}
        for key, aliases in ALIASES.items():
            if key in terms or any(
                norm(alias) in terms for alias in aliases.split("|")
            ):
                terms.update(map(norm, aliases.split("|")))
                terms.add(key)
        return terms


def executable(path, source, name=None):
    path = checked_exe(path)
    return Program(name or path.stem, str(path), source, fingerprint(path))


def app_paths():
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(
                    root,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths",
                    0,
                    winreg.KEY_READ | view,
                ) as apps:
                    for n in range(winreg.QueryInfoKey(apps)[0]):
                        try:
                            with winreg.OpenKey(apps, winreg.EnumKey(apps, n)) as entry:
                                raw = winreg.QueryValueEx(entry, None)[0]
                                if isinstance(raw, str):
                                    yield os.path.expandvars(raw.strip('"'))
                        except OSError:
                            continue
            except OSError:
                continue


def shell_apps():
    pythoncom.CoInitialize()
    try:
        folder = win32com.client.Dispatch("Shell.Application").Namespace(
            "shell:AppsFolder"
        )
        for item in folder.Items():
            try:
                name = item.Name.strip()
                if not name or not name.isprintable() or UNSAFE_NAME.search(name):
                    continue
                ident = item.Path
                if PACKAGE.fullmatch(ident):
                    if not UNSAFE_NAME.search(ident) and not BLOCK.fullmatch(
                        ident.split("_")[0].split(".")[-1]
                    ):
                        yield Program(name, ident, "Приложение Windows")
                else:
                    target = item.ExtendedProperty("System.Link.TargetParsingPath")
                    args = item.ExtendedProperty("System.Link.Arguments")
                    if args and args != "--source-shortcut-location=start-menu":
                        continue
                    if target and target.lower().endswith(".exe"):
                        yield executable(target, "Меню «Пуск»", name)
            except (OSError, ValueError, pythoncom.com_error, win32api.error):
                continue
    finally:
        pythoncom.CoUninitialize()


def discover(defaults, manual):
    found = {}
    try:
        for app in shell_apps():
            found[app.key] = app
    except (pythoncom.com_error, AttributeError):
        pass
    built = {app.stem for app in found.values() if app.packaged}
    for source, paths in (
        ("Windows", defaults.values()),
        ("Реестр", ((None, p) for p in app_paths())),
        ("Добавлено вручную", ((None, p) for p in manual)),
    ):
        for name, path in paths:
            try:
                if str(path).casefold() in found:
                    continue
                app = executable(path, source, name)
                if app.stem in built and app.stem in BUILTINS.values():
                    continue
                found.setdefault(app.key, app)
            except (ValueError, OSError, win32api.error):
                continue
    return sorted(found.values(), key=lambda a: a.name.casefold())


def request_command(text, catalog):
    """Recognize only a standalone app request. Longer questions still go to Ollama."""
    match = re.fullmatch(
        r"(открой|открыть|запусти|запустить|покажи|показать|переключись на|сверни|свернуть|разверни|развернуть|восстанови|восстановить|закрой|закрыть) (?:программу |приложение |окно )?(— )?([^\n]+)",
        text.strip().rstrip(".!"),
        re.IGNORECASE,
    )
    if not match or catalog is None:
        return None
    verb, separator, name = match.groups()
    name = name.strip(" «»")
    if not separator:
        if not catalog.loaded:
            return None
        try:
            if not matches(catalog.entries, name):
                return None
        except ValueError:
            return None
    verb = verb.lower()
    if verb.startswith(("откр", "запус")):
        return "launch_app", {"app": name}
    op = next(
        (
            value
            for root, value in (
                ("свер", "minimize"),
                ("развер", "maximize"),
                ("восст", "restore"),
                ("закр", "close"),
            )
            if verb.startswith(root)
        ),
        "focus",
    )
    return "window", {"app": name, "operation": op}


def matches(apps, query, search=False):
    if not search:
        named = [a for a in apps if a.name.casefold() == query.strip().casefold()]
        if named:
            return named
    if not search and (
        not query.strip()
        or len(query) > 200
        or not query.isprintable()
        or re.search(r'[\\/:*?"<>|;&%$]', query)
        or query.lower().endswith((".exe", ".cmd", ".lnk", ".bat"))
    ):
        raise ValueError("Укажите название приложения без пути и аргументов.")
    q = norm(query)
    if not q:
        return list(apps) if search else []
    exact = []
    partial = []
    for app in apps:
        terms = app.terms
        if q in terms or app.stem in CATEGORIES.get(q, ()):
            exact.append(app)
        elif (search or len(q) >= 3) and any(q in term for term in terms):
            partial.append(app)
    return exact + partial if search or not exact else exact


class Catalog:
    """Snapshots are replaced atomically. Permissions are never persisted."""

    def __init__(self, home, defaults):
        self.path = home / "programs.json"
        self.defaults = defaults
        self.lock = threading.RLock()
        self.entries = []
        self.loaded = False
        self.prefs = {"manual": [], "hidden": [], "favorites": [], "recent": []}
        try:
            data = json.loads(self.path.read_text("utf8"))
            for key in self.prefs:
                values = data.get(key, [])
                if not isinstance(values, list) or not all(
                    isinstance(s, str) for s in values
                ):
                    raise ValueError
                self.prefs[key] = values
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            self.prefs = None

    def refresh(self):
        if self.prefs is None:
            raise ValueError("Не удалось прочитать programs.json. Запуск заблокирован.")
        entries = discover(self.defaults, self.prefs["manual"])
        with self.lock:
            self.entries = entries
            self.loaded = True

    def update(self, group, key):
        with self.lock:
            if self.prefs is None:
                raise ValueError("Каталог недоступен.")
            current = self.prefs[group]
            values = [x for x in current if x != key]
            if group == "recent" or key not in current:
                values.insert(0, key)
            data = self.prefs | {group: values[:12] if group == "recent" else values}
            self.path.parent.mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, mode="w", encoding="utf8", delete=False
            ) as f:
                temp = Path(f.name)
                json.dump(data, f, ensure_ascii=False)
            try:
                os.replace(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)
            self.prefs = data

    def visible(self):
        with self.lock:
            if self.prefs is None:
                raise ValueError("Каталог недоступен.")
            return [a for a in self.entries if a.key not in self.prefs["hidden"]]

    def find(self, query, ask):
        if not self.loaded:
            raise ValueError(
                "Каталог программ ещё загружается. Повторите запрос позже."
            )
        if any(
            norm(query) in a.terms and a.key in self.prefs["hidden"]
            for a in self.entries
        ) and not any(norm(query) in a.terms for a in self.visible()):
            raise ValueError("Программа недоступна.")
        results = matches(self.visible(), query)
        if not results:
            raise ValueError("Программа недоступна. Проверьте каталог в инструментах.")
        if len(results) == 1:
            return results[0]
        choice = Preview("", programs=tuple(results), chosen=None)
        ask(
            "Выберите программу",
            query,
            choice,
            "Выбор не запускает программу. Далее потребуется отдельное подтверждение.",
        )
        if choice.details["chosen"] not in results:
            raise ValueError("Программа не выбрана.")
        return choice.details["chosen"]

    def verify(self, app):
        if app not in self.visible():
            raise ValueError("Приложение скрыто или каталог обновился.")
        if app.packaged:
            pythoncom.CoInitialize()
            try:
                item = (
                    win32com.client.Dispatch("Shell.Application")
                    .Namespace("shell:AppsFolder")
                    .ParseName(app.target)
                )
                if not item or item.Path != app.target or item.Name.strip() != app.name:
                    raise ValueError("Регистрация приложения изменилась.")
            finally:
                pythoncom.CoUninitialize()
        elif executable(app.target, app.source, app.name) != app:
            raise ValueError(
                "Программа изменилась. Обновите каталог и повторите запрос."
            )

    def remember(self, app):
        try:
            self.update("recent", app.key)
        except OSError:
            pass


def activate_package(app):
    if not app.packaged:
        raise ValueError("Неверный идентификатор.")
    pythoncom.CoInitialize()
    try:
        pidl = shell.SHParseDisplayName("shell:AppsFolder\\" + app.target, 0)[0]
        shell.ShellExecuteEx(
            fMask=shellcon.SEE_MASK_IDLIST, lpVerb="open", lpIDList=pidl, nShow=1
        )
    finally:
        pythoncom.CoUninitialize()
