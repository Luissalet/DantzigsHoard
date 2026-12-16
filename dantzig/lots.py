"""Material requirements and capacity scenarios for workshop lots."""
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from decimal import Decimal
import json
from urllib.parse import quote
from uuid import uuid4

from . import service
from .models import LotComparison, LotDraft, LotRepeat, PreparationLot, Problem


def demand(quantity, count):
    return float(Decimal(str(quantity)) * count)


def original_plan(key: str) -> dict:
    plan = service.load(key)
    lot = plan.get("lot") or {}
    if plan["kind"] != "problem" or (lot.get("plan") or {}).get("uri") != plan["uri"]:
        raise KeyError(key)
    return plan


def create_draft_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS lot_drafts (
        plan_id TEXT PRIMARY KEY, body TEXT NOT NULL
    )""")


def preparation_choices(exclude: str) -> list[dict]:
    with service.connect() as db:
        create_draft_table(db)
        rows = db.execute("""
            SELECT records.id, COALESCE(json_extract(lot_drafts.body, '$.problem'), records.body)
            FROM records LEFT JOIN lot_drafts ON lot_drafts.plan_id = records.id
            WHERE records.kind = 'problem' AND records.id != ?
              AND json_extract(records.body, '$.lot.plan.uri') = 'hoard://dantzig/plan/' || records.id
            ORDER BY records.rowid DESC
        """, (exclude,)).fetchall()
    choices = []
    for key, body in rows:
        problem = json.loads(body)
        lot = problem["lot"]
        jobs = problem["jobs"]
        choices.append({"id": key, "uri": lot["plan"]["uri"], "name": problem["name"],
                        "quantity": lot["quantity"], "requested_by": lot.get("requested_by"), "jobs": len(jobs),
                        "without_duration": sum(not job["durations"] for job in jobs)})
    return choices


def working_draft(key: str, request: LotDraft | None = None) -> dict | None:
    plan = original_plan(key)
    with service.connect() as db:
        create_draft_table(db)
        if request is None:
            row = db.execute("SELECT body FROM lot_drafts WHERE plan_id=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None
        problem = Problem.model_validate({**request.problem, "lot": plan["lot"]}, context={"editable_lot": True})
        draft = {**request.model_dump(mode="json"), "problem": problem.model_dump()}
        db.execute("""INSERT INTO lot_drafts(plan_id, body) VALUES(?, ?)
                      ON CONFLICT(plan_id) DO UPDATE SET body=excluded.body""",
                   (key, json.dumps(draft, ensure_ascii=False)))
        return draft


def persist_lot(problem: dict) -> dict:
    key = str(uuid4())
    reference = {"uri": service.record_uri("problem", key), "revision": "1"}
    lot = {**problem["lot"], "plan": reference, "flow_id": key}
    draft = Problem.model_validate({**problem, "lot": lot}, context={"editable_lot": True}).model_dump()
    with service.connect() as db:
        return service.insert_record(db, "problem", draft, key=key)


def repeat_lot(key: str, request: LotRepeat) -> dict:
    plan = original_plan(key)
    draft = working_draft(key)
    template = draft["problem"] if draft else {name: value for name, value in plan.items() if name not in ("id", "kind", "uri")}
    lot = plan["lot"]
    repeated = {**template, "name": (request.name or "").strip() or template["name"],
                "lot": {**lot, "origin": lot["plan"], "quantity": request.quantity,
                        "requested_by": request.requested_by.isoformat() if request.requested_by else None}}
    return persist_lot(repeated)


def create_configuration_lot(key: str, request: PreparationLot, *, project=None, scope=None) -> dict:
    draft = service.configuration_draft(key, request.resource, saved_lot=True)
    draft["lot"]["requested_by"] = request.requested_by.isoformat() if request.requested_by else None
    if project:
        draft["source_uri"] = project["uri"]
        draft["lot"].update(project=project, scope=scope)
    return persist_lot(draft)


def latest_comparison(key: str) -> dict | None:
    plan = original_plan(key)
    with service.connect() as db:
        row = db.execute("""
            SELECT comparison.id, json_extract(comparison.body, '$.name'), comparison.created
            FROM records AS comparison
            JOIN records AS baseline ON baseline.id = json_extract(comparison.body, '$.base_id')
            WHERE comparison.kind = 'comparison' AND baseline.kind = 'run'
              AND json_type(comparison.body, '$.lot_review') = 'object'
              AND json_extract(baseline.body, '$.problem.lot.plan.uri') = ?
            ORDER BY comparison.rowid DESC LIMIT 1
        """, (plan["uri"],)).fetchone()
    if row is None:
        return None
    comparison_id, name, created = row
    return {"id": comparison_id, "name": name, "created": created, "uri": service.record_uri("comparison", comparison_id)}


def material_shortages(lot, available_by_line):
    if lot is None:
        raise ValueError("El plan no tiene una lista de materiales")
    missing, quantities = {}, {}
    for part in lot.parts:
        required = demand(part.quantity, lot.quantity)
        available = available_by_line.get(part.line_id, required)
        quantities[part.line_id] = available
        shortfall = Decimal(str(required)) - Decimal(str(available))
        if shortfall > 0:
            missing[part.line_id] = {"line_id": part.line_id, "required": required, "available": available,
                                     "missing": float(shortfall), "unit": part.unit,
                                     "part_ref": part.part_ref.model_dump(exclude_none=True),
                                     **({"label": part.label} if part.label else {})}
    return missing, quantities


def job_shortages(job, missing):
    lines = dict.fromkeys([job["material_line"], *job["material_lines"]])
    return [missing[line] for line in lines if line in missing]


def blocked_orders(jobs, missing):
    direct = {job["id"]: job_shortages(job, missing) for job in jobs}
    dependents = defaultdict(list)
    for job in jobs:
        for predecessor in job["after"]:
            dependents[predecessor].append(job["id"])
    blocked = {job for job, parts in direct.items() if parts}
    queue = deque(blocked)
    while queue:
        for successor in dependents[queue.popleft()]:
            if successor not in blocked:
                blocked.add(successor)
                queue.append(successor)
    return [
        {"job": job["id"], "parts": direct[job["id"]], "waiting_for": [name for name in job["after"] if name in blocked]}
        for job in jobs if job["id"] in blocked
    ]


def readiness(request: LotDraft) -> dict:
    problem = Problem.model_validate(request.problem, context={"editable_lot": True})
    missing, _ = material_shortages(problem.lot, request.available)
    jobs = problem.model_dump()["jobs"]
    return {"job_count": len(jobs), "blocked": blocked_orders(jobs, missing)}


UNIT_SECONDS = {
    **dict.fromkeys(("s", "sec", "seg", "second", "seconds", "segundo", "segundos"), 1),
    **dict.fromkeys(("m", "min", "minute", "minutes", "minuto", "minutos"), 60),
    **dict.fromkeys(("h", "hr", "hour", "hours", "hora", "horas"), 3600),
    **dict.fromkeys(("d", "day", "days", "día", "días", "dia", "dias"), 86400),
}


def apply_requested_date(problem, start, unit_seconds):
    try:
        requested = date.fromisoformat(problem["lot"].get("requested_by") or "")
    except ValueError:
        return [], None
    clock = start.hour * 3600 + start.minute * 60 + start.second
    ticks_left = (((requested - start.date()).days + 1) * 86400 - clock) // unit_seconds
    predecessors = {name for job in problem["jobs"] for name in job["after"]}
    inherited = []
    for job in problem["jobs"]:
        if job["id"] not in predecessors and job["due"] is None:
            job["due"] = max(0, ticks_left)
            inherited.append(job["id"])
    return inherited, requested.isoformat()


def projected_time(origin, ticks, unit_seconds):
    try:
        return origin + timedelta(seconds=ticks * unit_seconds)
    except OverflowError:
        return None


def ical_text(value):
    return value.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def fold_calendar_line(line):
    parts, chars, size = [], [], 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            parts.append("".join(chars))
            chars, size = [" "], 1
        chars.append(char)
        size += width
    parts.append("".join(chars))
    return "\r\n".join(parts)


def variant_calendar(key: str) -> dict:
    record = service.load(key)
    review = record.get("lot_review") or {}
    if not (review.get("calendar") or {}).get("variant_finish"):
        raise KeyError(key)
    run = service.load(record["variant_id"])
    origin = datetime.fromisoformat(review["planning_start"])
    unit_seconds = UNIT_SECONDS[review["unit"].strip().casefold()]
    contents = calendar_text(key, run, origin, unit_seconds)
    return {"filename": "lot-variant.ics", "calendar": contents, "url": f"/api/records/{key}/calendar.ics"}


def calendar_text(key, run, origin, unit_seconds, *, include=None, references=None):
    with service.connect() as db:
        created = db.execute("SELECT created FROM records WHERE id=?", (key,)).fetchone()[0]
    stamp = datetime.fromisoformat(created).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Dantzig//Workshop Schedule//EN", "CALSCALE:GREGORIAN"]
    for index, row in enumerate(run["result"]["schedule"]):
        job = row["job"]
        if include is not None and job not in include:
            continue
        start = projected_time(origin, row["start"], unit_seconds)
        finish = projected_time(origin, row["end"], unit_seconds)
        title, address = references[job] if references else (job, run["uri"] + "#" + quote("job:" + job, safe=""))
        lines.extend([
            "BEGIN:VEVENT", f"UID:{run['id']}-{index}@dantzig", f"DTSTAMP:{stamp}",
            start.strftime("DTSTART:%Y%m%dT%H%M%S"), finish.strftime("DTEND:%Y%m%dT%H%M%S"),
            "SUMMARY:" + ical_text(title), "LOCATION:" + ical_text(row["resource"]),
            "URL:" + address,
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold_calendar_line(line) for line in lines) + "\r\n"


def compare(request: LotComparison) -> dict:
    original = request.problem.model_dump()
    missing, available_by_line = material_shortages(request.problem.lot, request.available)
    for line, shortage in missing.items():
        shortage["available_at"] = request.arrival_by_line.get(line, request.available_at)

    origin = request.planning_start
    unit_seconds = UNIT_SECONDS.get(request.problem.unit.strip().casefold())
    calendar = None
    if origin and unit_seconds:
        origin = origin.replace(microsecond=0)
        inherited, requested = apply_requested_date(original, origin, unit_seconds)
        calendar = {"requested_by": requested, "derived_due_jobs": inherited}

    deferred = blocked_orders(original["jobs"], missing) if request.only_available else []
    deferred_ids = {row["job"] for row in deferred}
    variant_jobs, affected = [], []
    for job in original["jobs"]:
        shortages = job_shortages(job, missing)
        affected.extend({"job": job["id"], **line} for line in shortages)
        if job["id"] in deferred_ids:
            continue
        if shortages:
            release = max(job["release"], *(line["available_at"] for line in shortages))
            job = {**job, "release": release}
        variant_jobs.append(job)
    if not variant_jobs:
        return {"status": "blocked", "deferred": deferred}

    closures = {name: list(periods) for name, periods in original["unavailability"].items()}
    for closure in request.variant_closures:
        if closure.resource not in original["resources"]:
            raise ValueError(f"Recurso desconocido en el cierre de la variante: {closure.resource}")
        closures.setdefault(closure.resource, []).append(closure.model_dump(exclude={"resource"}))

    before = service.run_problem(original, request.seconds)
    after = service.run_problem({**original, "jobs": variant_jobs, "unavailability": closures}, request.seconds)
    baseline, partial = before["result"], after["result"]
    measurable = bool(not deferred and baseline["schedule"] and partial["schedule"])
    review = {"unit": request.problem.unit, "available_at": request.available_at, "available": available_by_line,
              "arrival_by_line": request.arrival_by_line, "shortages": list(missing.values()), "affected": affected,
              "finish_delta": partial["makespan"] - baseline["makespan"] if measurable else None,
              "tardiness_delta": partial["weighted_tardiness"] - baseline["weighted_tardiness"] if measurable else None}
    if request.variant_closures:
        review["variant_closures"] = [closure.model_dump() for closure in request.variant_closures]
    if origin:
        review["planning_start"] = origin.isoformat()
    if calendar is not None:
        for label, result in (("base", baseline), ("variant", partial)):
            finish = projected_time(origin, result["makespan"], unit_seconds) if result["schedule"] else None
            calendar[label + "_finish"] = finish.isoformat() if finish else None
        review["calendar"] = calendar
    if request.only_available:
        review.update(only_available=True, deferred=deferred)
    left = service.save("run", before)
    right = service.save("run", after)
    return service.compare_runs(left["id"], right["id"], original["name"], lot_review=review)
