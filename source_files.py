"""Local source export. No tool exposed to the language model can invoke this writer."""

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import win32con
import win32file

FORMATS = {
    "py": "Python",
    "html": "HTML",
    "css": "CSS",
    "js": "JavaScript",
    "cpp": "C++",
    "h": "C/C++",
    "java": "Java",
    "json": "JSON",
    "xml": "XML",
    "csv": "CSV",
    "txt": "Текст",
    "md": "Markdown",
}
FENCE = re.compile(
    r"^```([\w.+#-]*)[ \t]*\r?\n(.*?)^```[ \t]*(?:\r?\n|\Z)", re.MULTILINE | re.DOTALL
)
NAME = re.compile(
    r"""(?<![\w./\\:])([\w][\w.()-]{0,110}\.(?:py|html|css|js|cpp|h|java|json|xml|csv|txt|md))(?=$|[\s,:;»"'\x60])""",
    re.IGNORECASE,
)
COMMAND = re.compile(
    r"^\s*(?:пожалуйста,?\s+)?(?:создай|создать|сохрани|сохранить|запиши|записать|save|create)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Source:
    name: str
    code: str
    location: str = "notes"


def parse_source(text: str) -> Source | None:
    """Only the instruction line is parsed. Everything following it is literal."""
    header, sep, body = text.partition("\n")
    if not COMMAND.match(header):
        return None
    header = header.rstrip("\r")
    match = NAME.search(header)
    quoted = re.search(r"""[«"'\x60]([\w][\w. ()-]{0,110}\.\w+)[»"'\x60]""", header)
    if quoted and Path(quoted[1]).suffix[1:].lower() in FORMATS:
        match = quoted
    if not match:
        return None
    name = match[1]
    inline = re.search(r":[ \t]?(.*)$", header[match.end() :])
    if inline and inline[1].strip():
        body = inline[1] + (
            ("\r\n" if text.partition("\n")[0].endswith("\r") else "\n") + body
            if sep
            else ""
        )
    elif not sep:
        return None
    if name.lower().endswith((".md", ".txt")) and not re.search(
        "дословно|встав|содержимым|этот текст|этот код", header, re.IGNORECASE
    ):
        return None
    fence = FENCE.fullmatch(body)
    if (
        fence
        and not name.lower().endswith(".md")
        and "дословно" not in header.lower()
        and len(FENCE.findall(body)) == 1
    ):
        body = fence[2]
    location = "notes"
    destination = header[: match.start()] + header[match.end() :].partition(":")[0]
    for pattern, key in [
        (r"рабоч\w*\s+стол\w*|desktop", "desktop"),
        (r"документ(?:ы|ах)|documents", "documents"),
        (r"загрузк\w*|downloads", "downloads"),
    ]:
        if re.search(pattern, destination, re.IGNORECASE):
            location = key
            break
    if location == "notes" and re.search(
        r"\b(?:в папк[еу]|в каталог|в директори[ию])\s+(?!notes\b)",
        header,
        re.IGNORECASE,
    ):
        location = "choose"
    return Source(name, body, location)


def check_folder(folder: Path) -> Path:
    if (
        not folder.is_absolute()
        or len(folder.drive) != 2
        or folder == folder.parent
        or win32file.GetDriveType(folder.anchor) not in (2, 3)
    ):
        raise ValueError(
            "Выберите локальную папку, а не корень диска или сетевой путь."
        )
    if any(p.is_symlink() or p.is_junction() for p in (folder, *folder.parents)):
        raise ValueError("Папки со ссылками и точками соединения запрещены.")
    if not folder.is_dir():
        raise ValueError("Папка недоступна. Выберите другую.")
    root = folder.resolve(strict=True)
    protected = [
        Path(os.environ[k]).resolve()
        for k in (
            "SystemRoot",
            "ProgramFiles",
            "ProgramFiles(x86)",
            "ProgramData",
            "APPDATA",
            "LOCALAPPDATA",
        )
        if os.environ.get(k)
    ]
    app = Path(__file__).resolve().parent
    if (
        any(root.is_relative_to(p) for p in protected)
        or root == Path.home()
        or (root.is_relative_to(app) and root != app / "notes")
        or any(
            x.casefold()
            in {
                "startup",
                "автозагрузка",
                ".git",
                ".venv",
                "venv",
                "site-packages",
                "system volume information",
                "$recycle.bin",
            }
            for x in root.parts
        )
    ):
        raise ValueError(
            "Системные папки, автозагрузка и каталоги приложения защищены."
        )
    return root


@dataclass(frozen=True)
class Export:
    path: Path
    identity: tuple
    payload: bytes


def prepare(folder: Path, name: str, code: str) -> Export:
    if (
        not re.fullmatch(r"[\w][\w. ()-]{0,110}\.[a-zA-Z]+", name)
        or os.path.isreserved(name)
        or Path(name).suffix[1:].lower() not in FORMATS
        or ".." in name
        or name.casefold() in {"sitecustomize.py", "usercustomize.py", "__init__.py"}
    ):
        raise ValueError(
            "Недопустимое имя или расширение. Укажите только имя файла, без пути."
        )
    payload = code.encode("utf8")
    if not code.strip() or b"\0" in payload or len(payload) > 1024 * 1024:
        raise ValueError("Нужен непустой текст UTF-8 без нулевых символов, до 1 МиБ.")
    root = check_folder(folder)
    path = root / name
    if os.path.lexists(path):
        raise FileExistsError(
            "Файл уже существует. Выберите другое имя. Перезапись отключена."
        )
    stat = root.stat()
    return Export(path, (stat.st_dev, stat.st_ino), payload)


def create_new(plan: Export, allowed: list[Path]) -> Path:
    """Publish an approved byte sequence without replacing a concurrent file (Windows)."""
    root = plan.path.parent
    if os.name != "nt":
        raise ValueError("Создание исходных файлов поддерживается в Windows.")
    if root not in allowed:
        raise ValueError("Папка больше не разрешена.")
    if prepare(root, plan.path.name, plan.payload.decode("utf8")) != plan:
        raise ValueError("Папка изменилась. Проверьте путь повторно.")
    handle = win32file.CreateFile(
        str(root),
        0,
        win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE,
        None,
        win32con.OPEN_EXISTING,
        win32con.FILE_FLAG_BACKUP_SEMANTICS,
        None,
    )
    try:
        if prepare(root, plan.path.name, plan.payload.decode("utf8")) != plan:
            raise ValueError("Папка изменилась.")
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(plan.payload)
            except OSError:
                f.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            if (
                tmp.is_symlink()
                or tmp.stat().st_nlink != 1
                or tmp.read_bytes() != plan.payload
            ):
                raise ValueError("Содержимое изменилось до записи.")
            os.rename(tmp, plan.path)
        finally:
            tmp.unlink(missing_ok=True)
    finally:
        handle.Close()
    return plan.path
