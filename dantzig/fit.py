"""Does this work fit before its dates? Turn plain tasks into a dated plan and answer in one sentence."""
from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, time, timedelta
from math import ceil
import json
import re
import unicodedata

from . import service

TITLE = ("title", "name", "task", "what", "titulo", "tarea", "summary", "subject", "concept", "label")
DUE = ("due", "due_at", "due_date", "deadline", "date", "when", "at", "end", "requested_by", "entrega", "plazo", "fecha", "limite", "vence")
START = ("start", "from", "release", "desde", "inicio")
HOURS = ("hours", "effort_hours", "estimate_hours", "horas")
MINUTES = ("minutes", "estimate_minutes", "duration_minutes", "duration_min", "estimate_min", "minutos", "print_minutes")
ROWS = ("tasks", "items", "deadlines", "things", "jobs", "tareas", "rows", "commitments")
STEP = 15                                                    # minutes: finer than this only slows the search down
WEEKDAYS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
WEEKDAYS_EN = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SPAN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(h|hora|horas|hour|hours|min|minuto|minutos|minutes|m)\b(?:\s*(\d{1,2})\s*(?:min|m)?\b)?", re.I)
DAY = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b|\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+(?:\[( |x|X)\]\s*)?(.+)$")


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def _first(row: dict, names) -> object:
    found = {_plain(str(key)): value for key, value in row.items()}
    return next((found[name] for name in names if found.get(name) not in (None, "")), None)


def _number(value) -> float | None:
    if isinstance(value, dict):                              # {"min": 4, "max": 8}: the careful end
        value = value.get("max") or value.get("min")
    if isinstance(value, (list, tuple)) and value:
        value = value[-1]
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def span_minutes(text: str) -> float | None:
    match = SPAN.search(text)
    if not match:
        return None
    amount, unit, extra = float(match[1].replace(",", ".")), match[2].lower(), match[3]
    return amount * 60 + float(extra or 0) if unit.startswith("h") else amount


def _when(value, today: date) -> datetime | None:
    """A date without a time lasts until the end of its day."""
    if isinstance(value, dict):
        value = value.get("dateTime") or value.get("date") or value.get("at")
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        moment = moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment
        return moment + timedelta(days=1) if len(text) == 10 else moment
    except ValueError:
        pass
    match = DAY.search(text)
    if match:
        try:
            if match[1]:
                found = date(int(match[1]), int(match[2]), int(match[3]))
            else:
                year = int(match[6]) + (2000 if len(match[6]) == 2 else 0) if match[6] else today.year
                found = date(year, int(match[5]), int(match[4]))
                if not match[6] and found < today - timedelta(days=30):
                    found = found.replace(year=year + 1)
        except ValueError:
            return None
        return datetime.combine(found, time()) + timedelta(days=1)
    words = _plain(text)
    for offset, names in ((1, ("pasado manana", "day after tomorrow")), (0, ("manana", "tomorrow")), (-1, ("hoy", "today"))):
        if any(re.search(rf"\b{name}\b", words) for name in names):
            return datetime.combine(today, time()) + timedelta(days=2 + offset)
    for index, names in enumerate(zip(WEEKDAYS, WEEKDAYS_EN)):
        if any(re.search(rf"\b{name}\b", words) for name in names):
            return datetime.combine(today, time()) + timedelta(days=(index - today.weekday()) % 7 + 1)
    return None


def _from_text(text: str) -> list[dict]:
    rows, plain = [], []
    for line in text.splitlines():
        match = BULLET.match(line)
        if match and (match[1] or "").lower() != "x":
            rows.append(match[2].strip())
        elif line.strip() and not match and SPAN.search(line):
            plain.append(line.strip())
    found = []
    for line in rows or plain:
        day = DAY.search(line)
        due = day[0] if day else next((word for word in re.findall(r"\w+", line) if _plain(word) in {*WEEKDAYS, *WEEKDAYS_EN, "hoy", "manana", "today", "tomorrow"}), None)
        title = SPAN.sub("", line).replace(day[0] if day else "\0", "")
        title = re.sub(rf"\b(?:para|antes de|before|by|due|for)\s+(?:el\s+|the\s+)?{re.escape(due)}\b", "", title) if due and not day else title
        title = re.sub(r"\(\s*[,;:]?\s*\)|\s+(?:para|antes de|before|by|due)(?:\s+(?:el|the))?\s*$", "", " ".join(title.split())).strip(" ,;:.-")
        found.append({"title": title or line, "minutes": span_minutes(line), "due": due})
    return found


def read_tasks(source) -> list[dict]:
    if isinstance(source, str):
        try:
            source = json.loads(source)
        except ValueError:
            return _from_text(source)
    if isinstance(source, dict):
        source = next((source[name] for name in ROWS if isinstance(source.get(name), list)), [source])
    rows = []
    for row in source if isinstance(source, list) else []:
        rows += _from_text("- " + row) if isinstance(row, str) else [row] if isinstance(row, dict) else []
    return rows


def normalise(source, today: date, default_minutes: float) -> list[dict]:
    tasks, taken = [], set()
    for row in read_tasks(source):
        if str(row.get("status") or row.get("state") or "").lower() in ("done", "completed", "closed", "cancelled", "hecho", "accepted"):
            continue
        title = " ".join(str(_first(row, TITLE) or "").split())[:120]
        if not title:
            continue
        name = title
        for index in range(2, 1000):
            if name not in taken:
                break
            name = f"{title} ({index})"
        taken.add(name)
        hours, minutes = _number(_first(row, HOURS)), _number(_first(row, MINUTES))
        length = minutes if minutes is not None else hours * 60 if hours is not None else span_minutes(str(row.get("duration") or row.get("estimate") or ""))
        after = row.get("after") or row.get("depends_on") or []
        tasks.append({"title": name, "minutes": length or default_minutes, "assumed": not length, "due": _when(_first(row, DUE), today),
                      "start": _when(_first(row, START), today), "after": [after] if isinstance(after, str) else [str(item) for item in after],
                      "who": str(row.get("who") or row.get("resource") or row.get("owner") or "").strip(), "uri": row.get("uri") or None})
    return tasks


def _day(moment: datetime, lang: str) -> str:
    names = {"es": (["lun", "mar", "mié", "jue", "vie", "sáb", "dom"], ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]),
             "en": (["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}[lang]
    return f"{names[0][moment.weekday()]} {moment.day} {names[1][moment.month - 1]}, {moment:%H:%M}"


def _hours(minutes: float, lang: str = "es") -> str:
    whole, rest = divmod(int(round(minutes)), 60)
    return f"{whole} h {rest} min" if whole and rest else f"{whole} h" if whole else f"{rest} min"


def _pair(text) -> dict:
    return {"es": text("es"), "en": text("en")}


def plan_tasks(tasks, name: str | None = None, hours_per_day: float = 3, start: str | None = None, days: list[int] | None = None,
               day_start: str = "09:00", source_uri: str | None = None, seconds: float = 5) -> dict:
    """Order the tasks in the hours there are, save the plan and say whether every date is met."""
    begin = datetime.fromisoformat(start) if start else datetime.now().replace(second=0, microsecond=0)
    begin = begin.replace(minute=begin.minute - begin.minute % STEP) if start else begin + timedelta(minutes=(-begin.minute) % STEP)
    if not 0.25 <= hours_per_day <= 24:
        raise ValueError("Las horas al día van de 0,25 a 24.")
    found = normalise(tasks, begin.date(), 60)
    if not found:
        raise ValueError("No hay tareas con nombre en lo que ha llegado.")
    opens = time.fromisoformat(day_start)
    length = min(int(round(hours_per_day * 60 / STEP)) * STEP, 1440 - opens.hour * 60 - opens.minute)
    closes = opens.hour * 60 + opens.minute + length
    shift = {"days": days or list(range(7)), "start": day_start, "end": f"{closes // 60:02d}:{closes % 60:02d}"}
    people = list(OrderedDict.fromkeys(task["who"] or "Yo" for task in found))
    first, last, jobs = {}, {}, []
    for task in found:
        left, pieces = ceil(task["minutes"] / STEP) * STEP, []
        while left > 0:
            pieces.append(min(left, length))
            left -= pieces[-1]
        for index, piece in enumerate(pieces, 1):
            key = task["title"] if len(pieces) == 1 else f"{task['title']} {index}/{len(pieces)}"
            jobs.append({"id": key, "durations": {task["who"] or "Yo": piece}, "after": [last[task["title"]]] if index > 1 else [],
                         "release": max(0, int((task["start"] - begin).total_seconds() // 60)) if task["start"] and index == 1 else 0,
                         "due": max(0, int((task["due"] - begin).total_seconds() // 60)) if task["due"] and index == len(pieces) else None, "family": ""})
            first.setdefault(task["title"], key)
            last[task["title"]] = key
    ready = {job["id"]: job for job in jobs}
    for task in found:
        ready[first[task["title"]]]["after"] += [last[parent] for parent in task["after"] if parent in last and parent != task["title"]]
    total = sum(task["minutes"] for task in found)
    active = len(set(shift["days"])) or 7
    horizon = int((ceil(total / length) + 2) * 7 / active + 14) * 1440
    horizon = max(horizon, *(job["due"] or 0 for job in jobs), *(job["release"] + horizon for job in jobs))
    problem = {"name": name or found[0]["title"], "unit": "minutos", "resources": people, "jobs": jobs, "horizon": horizon,
               "calendar": {"start": begin.isoformat(), "weekly": {"*": [shift]}}}
    run = service.run_problem(problem, seconds)
    rows = {row["job"]: row for row in run["result"]["schedule"]}
    review = []
    for task in found:
        end = rows.get(last[task["title"]])
        finish = begin + timedelta(minutes=end["end"]) if end else None
        late = max(0, (finish - task["due"]).total_seconds() / 60) if finish and task["due"] else 0
        review.append({"title": task["title"], "uri": task["uri"], "minutes": task["minutes"], "assumed": task["assumed"], "late_minutes": int(late),
                       "due": task["due"].isoformat() if task["due"] else None, "finish": finish.isoformat() if finish else None, "job": last[task["title"]]})
    run["fit"] = {"source_uri": source_uri, "hours_per_day": hours_per_day, "tasks": review, "total_minutes": total, "answer": answer(review, found, begin, total, hours_per_day, run["result"])}
    saved = service.save("run", run)
    return {"run_id": saved["id"], "uri": saved["uri"], "name": saved["name"], "status": run["result"]["status"], "answer": run["fit"]["answer"],
            "tasks": review, "total_minutes": total}


def answer(review, found, begin, total, hours_per_day, result) -> dict:
    if not result["schedule"]:
        return {"verdict": "unknown", "text": {"es": "No se ha encontrado un orden posible en el tiempo de cálculo.", "en": "No possible order was found in the time given."}, "facts": []}
    late = sorted((row for row in review if row["late_minutes"]), key=lambda row: -row["late_minutes"])
    finish = max(datetime.fromisoformat(row["finish"]) for row in review)
    dated = [row for row in review if row["due"]]
    # Work that has to be done by the tightest date, against the hours there are until then.
    short = 0.0
    for row in dated:
        due = datetime.fromisoformat(row["due"])
        work = sum(task["minutes"] for task in found if task["due"] and task["due"] <= due)
        short = max(short, work - max(0, (due - begin).total_seconds() / 86400) * hours_per_day * 60)
    if late:
        worst = late[0]
        days = worst["late_minutes"] / 1440
        def text(lang):
            by = (f"{ceil(days)} días" if ceil(days) > 1 else "1 día") if lang == "es" else (f"{ceil(days)} days" if ceil(days) > 1 else "1 day")
            if days < 0.5:
                by = _hours(worst["late_minutes"])
            more = f" y {len(late) - 1} más" if lang == "es" else f" and {len(late) - 1} more"
            others = more if len(late) > 1 else ""
            return (f"No llegas: «{worst['title']}» se pasa {by}{others}." if lang == "es" else f"It does not fit: “{worst['title']}” is {by} late{others}.")
        verdict = "no"
    else:
        def text(lang):
            if not dated:
                return f"Son {_hours(total)} de trabajo: acabas el {_day(finish, lang)}." if lang == "es" else f"It is {_hours(total)} of work: you finish on {_day(finish, lang)}."
            return f"Llegas a todo: acabas el {_day(finish, lang)}." if lang == "es" else f"It all fits: you finish on {_day(finish, lang)}."
        verdict = "yes"
    facts = [{"label": {"es": "Trabajo", "en": "Work"}, "value": _hours(total)},
             {"label": {"es": "Al día", "en": "Per day"}, "value": _hours(hours_per_day * 60)},
             {"label": {"es": "Fin", "en": "Finish"}, "value": _day(finish, "es")}]
    if late and short > 0:
        facts.append({"label": {"es": "Faltan", "en": "Short by"}, "value": _hours(ceil(short / STEP) * STEP)})
    guessed = sum(1 for row in review if row["assumed"])
    if guessed:
        facts.append({"label": {"es": "Sin duración", "en": "No length given"}, "value": f"{guessed} (1 h)"})
    return {"verdict": verdict, "text": _pair(text), "facts": facts}
