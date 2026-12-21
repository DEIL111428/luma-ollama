"""Conservative routing for the current user turn only."""

import re

RULES = {
    "calculate": r"счит|посч|вычисл|сколько|сумм|процент|калькулятор|\d\s*[-+*/×]",
    "current_time": r"врем|час|дат[ауые]|сегодня|день|сейчас|завтра|число",
    "list_notes": r"замет|файл|документ|notes|список|проч[ти]|найди|папк",
    "read_note": r"замет|\.txt\b|\.md\b|проч[ти]|содержим|файл|notes",
    "document": r"документ|таблиц|\.?(?:xlsx|docx|pdf)|эксел|ворд|excel|word|страниц",
    "open_document": r"откр\w* .*?(?:документ|файл|таблиц|xlsx|docx|pdf)",
    "create_file": r"созда|запиш|сохран|состав|сформир|оформи|экспорт",
    "edit_file": r"измен|обнов|исправ|добав|замен|допиш|отредакт|встав|заполни",
    "web_search": r"интернет|поиск|поищи|найди|новост|в сети|загугл",
    "open_site": r"сайт|https?://|браузер|ссылк|\.(?:com|ru|рф|org|net|io|dev)\b",
    "launch_app": r"откр|запус|приложен|программ|блокнот|калькулятор|paint",
    "window": r"окн[оауе]|переключ|сверн|развер|восстанов|закро|покажи",
}


def chosen(query):
    q = query.casefold()
    names = {name for name, pattern in RULES.items() if re.search(pattern, q)}
    if names.intersection({"open_document", "open_site"}) and not re.search(
        "запус|приложен|программ", q
    ):
        names.discard("launch_app")
    if (
        "document" in names
        and re.search(r"\.(?:docx|xlsx|pdf)\b", q)
        and not re.search(r"\.(?:txt|md)\b|замет", q)
    ):
        names.discard("read_note")
    if (
        "найди" in q
        and re.search("замет|файл|документ|notes", q)
        and not re.search("интернет|сайт|в сети", q)
    ):
        names.discard("web_search")
    if re.search("xlsx|excel|эксел|таблиц", q):
        for suffix, pattern in {
            "edit_cell": "ячей",
            "chart": "диаграм|график",
            "format": "оформ|формат",
            "analyze": "анализ|итог|расход|бюджет",
            "sum": "сумм|итог",
            "average": "средн",
            "min": "миним|наименьш",
            "max": "максим|наибольш",
        }.items():
            if re.search(pattern, q):
                names.add("excel_" + suffix)
    return names


def simple(query):
    text = query.strip().lower().rstrip("?!").strip()
    if re.fullmatch(
        r"(?:который час|сколько (?:сейчас )?времени|какое сегодня число|какая сегодня дата|текущее время)",
        text,
    ):
        return "current_time", {}
    if re.fullmatch(
        r"(?:(?:покажи|выведи) )?(?:список (?:заметок|файлов(?: в notes)?)|все заметки)",
        text,
    ):
        return "list_notes", {}
    m = re.fullmatch(
        r"(?:(?:вычисли|посчитай|рассчитай|сколько будет)\s*:?\s*)?([-+*/(),.\d ]{1,160})",
        text,
    )
    if m and re.search(r"\d\s*[-+*/]", m[1]):
        return "calculate", {"expression": m[1].replace(",", ".")}
