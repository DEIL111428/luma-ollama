"""Parse a single explicit Excel request, independently of model output."""

import re

from excel_tools import NUM, SPAN

REF = re.compile(rf"(?<![\w!])({SPAN})(?!\w)", re.IGNORECASE)
FILE = re.compile(
    r"""[«"\x60]([^«»"\x60\\/\n]+?\.xlsx)[»"\x60]|(?<![\w./\\:])([\w][\w.()-]*\.xlsx)\b""",
    re.IGNORECASE,
)
EDIT = re.compile(
    r"\b(?:измени(?:ть)?|замени(?:ть)?|установи(?:ть)?|поставь|запиши|обнови(?:ть)?|впиши|присвой)\b",
    re.IGNORECASE,
)


def request(text):
    if ".xlsx" not in text.lower():
        return None
    files = list(FILE.finditer(text))
    if len(files) != 1:
        return None
    match = files[0]
    filename = match[1] or match[2]
    prefix = re.sub(
        r"\b(?:в\s+(?:файле|книге|таблице)|в|из файла|файл)\s*$",
        "",
        text[: match.start()],
        flags=re.IGNORECASE,
    )
    query = (prefix + " " + text[match.end() :]).strip()
    query = re.sub(r"(?<!\w)[Вв](?=\d+\b)", "B", query)
    lower = query.lower().replace("ё", "е")
    if re.search(r"\b(?:открой|открыть|запусти)\b", lower):
        return None
    refs = list(REF.finditer(query))
    ref = refs[0][1] if refs else ""
    sheet = re.search(
        r"""\b(?:на листе|лист)\s+[«"']?([\w.-]+)""", query, re.IGNORECASE
    )
    if sheet and "!" not in ref:
        ref = sheet[1] + "!" + ref
    if EDIT.search(query) and (refs or "ячей" in lower):
        if not refs or ":" in ref:
            raise ValueError("Укажите одну ячейку, например B5.")
        following = query[refs[0].end() :].strip()
        if not following:
            before = query[: refs[0].start()].strip()
            reverse = re.search(
                r"(?:запиши|впиши|установи)\s+(.+?)\s+в\s+(?:ячейку)?$",
                before,
                re.IGNORECASE,
            )
            if reverse:
                following = "на " + reverse[1]
        following = re.sub(
            r"^(?:в файле|в книге|в таблице|в)\s+(?=на\s|=|:)",
            "",
            following,
            flags=re.IGNORECASE,
        )
        value = re.search(
            r"^(?:(?:с\s+.+?\s+)?(?:на|в|равн(?:о|ым))\s+|[:=]\s*)(?:значение\s+)?(.+)$",
            following,
            re.IGNORECASE,
        )
        if not value:
            raise ValueError(
                "Пример команды «Измени в файле Бюджет.xlsx значение ячейки B5 на 2500»."
            )
        new = value[1].strip()
        if re.fullmatch(rf"{NUM}\s*(?:₽|руб\.?|рублей)?[.!]?", new, re.IGNORECASE):
            new = (
                re.match(NUM, new)[0]
                .replace(" ", "")
                .replace("\u00a0", "")
                .replace("\u202f", "")
                .replace(",", ".")
            )
        elif new.startswith(("«", '"', "'")) and new.rstrip(".").endswith(
            {"«": "»", '"': '"', "'": "'"}[new[0]]
        ):
            new = new.rstrip(".")[1:-1]
        elif len(refs) > 1 or re.search(
            r"\s+и\s+(?:измени|сохрани|открой|построй)", new, re.IGNORECASE
        ):
            raise ValueError("Изменяйте по одной ячейке за запрос.")
        return "excel_edit_cell", {"filename": filename, "address": ref, "value": new}
    args = {"filename": filename, "range": ref}
    if len(refs) > 1 or (not refs and "диапазон" in lower and "прочитай" not in lower):
        raise ValueError("Укажите один диапазон Excel, например B2:B6.")
    if re.search("диаграмм|график", lower) and re.search(
        "постро|созда|добав|нарис", lower
    ):
        return "excel_chart", args | {"type": "pie" if "кругов" in lower else "bar"}
    if re.search(r"\b(?:оформи|отформатируй|добавь (?:строку )?итог)", lower):
        return "excel_format", args
    if re.search(r"\bсозда", lower):
        return None
    income = re.search(
        rf"(?:доход\w*|бюджет\w*)\s*(?:в\s+|равен\s+|[=:]\s*)?({NUM})", lower
    )
    if income:
        return "excel_analyze", args | {"income": income[1]}
    kinds = [
        name
        for name, pattern in (
            ("excel_analyze", r"анализ|сводк|статистик|разбери"),
            ("excel_sum", r"сумм|сложи|итог|общ\w+ расход|всего|сколько потрачено"),
            (
                "excel_max",
                r"максим|наибольш|сам\w+ (?:затрат|дорог|больш)|больше всего",
            ),
            ("excel_min", r"миним|наименьш|сам\w+ (?:дешев|маленьк)|меньше всего"),
            ("excel_average", r"средн"),
        )
        if re.search(pattern, lower)
    ]
    if kinds:
        return (kinds[0] if len(kinds) == 1 else "excel_analyze"), args
    return None
