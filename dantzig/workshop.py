"""Compare saved lots with independent and shared workshop capacity."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, time, timedelta
import io
from math import gcd
from urllib.parse import quote

from . import handoffs, lots, service
from .models import FamilyRef, Problem, SharedWorkshop, SharedWorkshopPurchase, SharedWorkshopVariant


def material_snapshot(key, lot, saved, refresh):
    entries = handoffs.outgoing_for_plan(key)
    reserved = handoffs.reservation_quantities(entries)
    available = {**{line: float(value) for line, value in reserved.items()}, **saved}
    if not refresh:
        return available, None

    progress = handoffs.purchase_progress(lot, lot["plan"], entries)
    received = {line["line_id"]: line["received"] for line in progress["lines"]}
    details = []
    for line in progress["coverage"]:
        line_id = line["line_id"]
        if line_id not in reserved and line_id not in received and not line["checking"]:
            continue
        estimated = bool(line["checking"] and line_id in saved)
        if not estimated:
            available[line_id] = line["available"]
        details.append({"line_id": line_id, "unit": line["unit"], "available": available[line_id],
                        "reserved": float(reserved.get(line_id, 0)), "received": received.get(line_id, 0),
                        "checking": line["checking"], "estimated": estimated,
                        "sources": progress["sources"].get(line_id, [])})
    return available, {"lines": details, "unread": progress["unread"]}


def load_preparation(key, refresh_materials=False):
    record = lots.original_plan(key)
    draft = lots.working_draft(key)
    problem = draft["problem"] if draft else {name: value for name, value in record.items()
                                               if name not in ("id", "kind", "uri")}
    if any(not job["durations"] for job in problem["jobs"]):
        raise ValueError(f"{problem['name']}: completa y guarda las duraciones de sus pedidos.")
    options = draft or {}
    available, materials = material_snapshot(key, problem["lot"], options.get("available", {}), refresh_materials)
    missing, _ = lots.material_shortages(Problem.model_validate(problem).lot, available)
    for line, shortage in missing.items():
        shortage["available_at"] = options.get("arrival_by_line", {}).get(line, options.get("available_at", 0))
    for job in problem["jobs"]:
        job["release"] = max([job["release"], *(row["available_at"] for row in lots.job_shortages(job, missing))])
    for closure in options.get("variant_closures", []):
        problem["unavailability"].setdefault(closure["resource"], []).append(
            {"start": closure["start"], "end": closure["end"]})
    return record["uri"], problem, list(missing.values()), materials


def convert_times(problem, factor, unit):
    for job in problem["jobs"]:
        job["durations"] = {resource: duration * factor for resource, duration in job["durations"].items()}
        for field in ("release", "due", "deadline", "fixed_start"):
            if job[field] is not None:
                job[field] *= factor
    for field in ("unavailability", "recurring_unavailability"):
        for periods in problem[field].values():
            for period in periods:
                for key in ("start", "end", "every"):
                    if key in period:
                        period[key] *= factor
    for pool in problem.get("shared", []):
        for period in pool["unavailability"]:
            period["start"] *= factor
            period["end"] *= factor
    for rule in problem.get("setups", []):
        rule["duration"] *= factor
    problem["family_change"] *= factor
    if problem["horizon"] is not None:
        problem["horizon"] *= factor
    problem["unit"] = unit


def combine_capacity(combined, problems, origin):
    """The same people, tools, setups and opening hours serve every lot in the shared workshop."""
    pools = {}
    for problem in problems:
        for pool in problem.get("shared", []):
            known = pools.setdefault(pool["id"], {**pool, "unavailability": []})
            known["capacity"] = max(known["capacity"], pool["capacity"])
            known["unavailability"] += [period for period in pool["unavailability"] if period not in known["unavailability"]]
    needs, initial, weekly, holidays, calendar = {}, {}, {}, [], None
    for problem in problems:
        for pool, amount in problem.get("setup_needs", {}).items():
            needs[pool] = max(needs.get(pool, 0), amount)
        initial = {**problem.get("initial_family", {}), **initial}
        if problem.get("calendar"):
            calendar = calendar or problem["calendar"]["start"]
            weekly = {**problem["calendar"]["weekly"], **weekly}
            holidays += [day for day in problem["calendar"]["holidays"] if day not in holidays]
    rules = [rule for problem in problems for rule in problem.get("setups", [])]
    combined.update(shared=list(pools.values()), setups=[rule for index, rule in enumerate(rules) if rule not in rules[:index]],
                    setup_occupies=any(problem.get("setup_occupies") for problem in problems), setup_needs=needs, initial_family=initial,
                    calendar={"start": origin.isoformat() if origin else calendar, "weekly": weekly, "holidays": holidays} if calendar else None)


def dated_finish(origin, ticks, unit_seconds, requested_by):
    finish = lots.projected_time(origin, ticks, unit_seconds) if ticks is not None else None
    if finish is None:
        return {"finish_at": None, "on_time": None}
    target = datetime.combine(date.fromisoformat(requested_by), time.min) if requested_by else None
    on_time = finish - target <= timedelta(days=1) if target else None
    return {"finish_at": finish.isoformat(), "on_time": on_time}


def schedule(first_id: str, request: SharedWorkshop, *, reference: dict | None = None) -> dict:
    keys = list(dict.fromkeys(key for key in (first_id, request.other_id, *request.other_ids) if key))
    if len(keys) < 2:
        raise ValueError("Elige al menos dos lotes distintos.")
    if request.refresh_materials:
        with ThreadPoolExecutor(max_workers=min(4, len(keys))) as pool:
            prepared = list(pool.map(lambda key: load_preparation(key, True), keys))
    else:
        prepared = [load_preparation(key) for key in keys]
    units = [problem["unit"].strip().casefold() for _, problem, _, _ in prepared]
    seconds = [lots.UNIT_SECONDS.get(unit) for unit in units]
    if all(seconds):
        common = gcd(*seconds)
        unit = {1: "s", 60: "min", 3600: "h", 86400: "d"}[common]
        factors = [step // common for step in seconds]
    elif all(unit == units[0] for unit in units):
        unit, factors = prepared[0][1]["unit"], [1] * len(units)
    else:
        raise ValueError("Los lotes necesitan unidades de tiempo compatibles.")
    combined = {
        "name": request.name or " + ".join(problem["name"] for _, problem, _, _ in prepared), "unit": unit,
        "resources": list(dict.fromkeys(resource for _, problem, _, _ in prepared for resource in problem["resources"])),
        "unavailability": defaultdict(list), "recurring_unavailability": defaultdict(list),
        "objective": prepared[0][1]["objective"], "jobs": [],
        "additional_sources": [uri for uri, _, _, _ in prepared],
    }
    origin = request.planning_start
    if origin is not None:
        origin = origin.replace(microsecond=0)
    unit_seconds = lots.UNIT_SECONDS.get(unit.strip().casefold())
    groups, origins = [], {}
    for index, ((uri, problem, shortages, materials), factor) in enumerate(zip(prepared, factors), 1):
        convert_times(problem, factor, unit)
        requested_by = None
        if origin is not None and unit_seconds:
            _, requested_by = lots.apply_requested_date(problem, origin, unit_seconds)
        independent = service.run_problem(problem, request.seconds)["result"]
        for field in ("unavailability", "recurring_unavailability"):
            for resource, periods in problem[field].items():
                combined[field][resource].extend(periods)
        names = {job["id"]: f"{index} · {job['id']}" for job in problem["jobs"]}
        for job in problem["jobs"]:
            deadlines = [limit for limit in (problem["horizon"], job["deadline"]) if limit is not None]
            combined["jobs"].append({**job, "id": names[job["id"]], "material_lines": [], "material_line": None,
                                     "after": [names[parent] for parent in job["after"]],
                                     "deadline": min(deadlines) if deadlines else None})
            origins[names[job["id"]]] = {"lot_uri": uri, "job": job["id"], "locator": "job:" + job["id"]}
        groups.append({"uri": uri, "name": problem["name"], "project": problem["lot"]["project"],
                       "alone_status": independent["status"], "alone_finish": independent.get("makespan"),
                       "requested_by": requested_by,
                       "shortages": [{**row, "available_at": row["available_at"] * factor} for row in shortages]})
        if materials is not None:
            groups[-1]["material_update"] = materials
    combine_capacity(combined, [problem for _, problem, _, _ in prepared], origin)
    combined["family_change"] = max(problem["family_change"] for _, problem, _, _ in prepared)
    run = service.run_problem(combined, request.seconds)
    review = {"lots": groups, "jobs": origins}
    if origin is not None:
        review["planning_start"] = origin.isoformat()
        review["unit_seconds"] = unit_seconds
    if reference is not None:
        previous_finishes = {group["uri"]: group["shared_finish"] for group in reference["shared_workshop"]["lots"]}
        for group in groups:
            group["reference_finish"] = previous_finishes.get(group["uri"])
        review["comparison"] = {"base_id": reference["id"], "base_uri": reference["uri"], "reason": "refresh",
                                "reference_unit": reference["result"]["unit"]}
    return save_shared_run(run, review)


def recalculate(record_id: str, seconds: float = 10) -> dict:
    reference = service.load(record_id)
    review = reference.get("shared_workshop")
    if reference["kind"] != "run" or not review:
        raise KeyError(record_id)
    first, *others = (group["uri"].rsplit("/", 1)[-1] for group in review["lots"])
    request = SharedWorkshop(other_ids=others, planning_start=review.get("planning_start"), seconds=seconds,
                             refresh_materials=True)
    return schedule(first, request, reference=reference)


def save_shared_run(run, review):
    finish = defaultdict(list)
    for row in run["result"]["schedule"]:
        finish[review["jobs"][row["job"]]["lot_uri"]].append(row["end"])
    unit_seconds = review.get("unit_seconds")
    origin = datetime.fromisoformat(review["planning_start"]) if unit_seconds else None
    for group in review["lots"]:
        shared = max(finish[group["uri"]], default=None)
        alone = group["alone_finish"]
        group["shared_finish"] = shared
        group["delta"] = shared - alone if shared is not None and alone is not None else None
        if "comparison" in review:
            reference = group["reference_finish"]
            same_unit = review["comparison"].get("reference_unit", run["result"]["unit"]) == run["result"]["unit"]
            group["reference_delta"] = shared - reference if same_unit and shared is not None and reference is not None else None
        if origin is not None:
            group["calendar"] = {
                "alone": dated_finish(origin, alone, unit_seconds, group["requested_by"]),
                "shared": dated_finish(origin, shared, unit_seconds, group["requested_by"]),
            }
    return service.save("run", {**run, "shared_workshop": review})


def simulate_closure(record_id: str, request: SharedWorkshopVariant) -> dict:
    base = service.load(record_id)
    review = base.get("shared_workshop")
    if base["kind"] != "run" or not review:
        raise KeyError(record_id)
    problem = base["problem"]
    fixed = 0
    if request.cutoff is not None:
        if not base["result"]["schedule"]:
            raise ValueError("El corte requiere un cálculo base con asignaciones.")
        problem, fixed = service.replan_problem(base, request.cutoff)
    if request.resource not in problem["resources"]:
        raise ValueError("El recurso no pertenece a este cálculo conjunto.")
    interval = {"start": request.start, "end": request.end}
    problem["unavailability"].setdefault(request.resource, []).append(interval)
    problem["name"] = f"{base['name']} · {request.resource} {request.start}–{request.end}"
    for group in review["lots"]:
        group["reference_finish"] = group["shared_finish"]
    review["comparison"] = {"base_id": base["id"], "base_uri": base["uri"],
                            "closure": {"resource": request.resource, **interval}}
    if request.cutoff is not None:
        review["comparison"].update(cutoff=request.cutoff, fixed_jobs=fixed)
    return save_shared_run(service.run_problem(problem, request.seconds), review)


def require_participant(record_id: str, lot_id: str) -> None:
    run = service.load(record_id)
    lot_uri = service.record_uri("problem", lot_id)
    participants = (run.get("shared_workshop") or {}).get("lots", [])
    if not any(group["uri"] == lot_uri for group in participants):
        raise KeyError(lot_id)


def reserve_shortfall(record_id: str, lot_id: str, location: FamilyRef) -> dict:
    require_participant(record_id, lot_id)
    return handoffs.reserve(lot_id, location, only_missing=True)


def track_shortfall(record_id: str, lot_id: str, request: SharedWorkshopPurchase) -> dict:
    require_participant(record_id, lot_id)
    reference = request.order_ref.strip() or f"workshop-{record_id}-{lot_id}"
    return handoffs.track_purchases(lot_id, request.currency, reference, only_uncovered=True)


def latest_for_lot(record_id: str) -> dict | None:
    plan = lots.original_plan(record_id)
    with service.connect() as db:
        row = db.execute("""
            SELECT records.id, json_extract(records.body, '$.name'), records.created
            FROM records
            WHERE records.kind = 'run' AND EXISTS (
                SELECT 1 FROM json_each(records.body, '$.shared_workshop.lots') AS participant
                WHERE json_extract(participant.value, '$.uri') = ?
            )
            ORDER BY records.rowid DESC LIMIT 1
        """, (plan["uri"],)).fetchone()
    if row is None:
        return None
    key, name, created = row
    return {"id": key, "uri": service.record_uri("run", key), "name": name, "created": created}


def project_schedule_csv(run: dict, lot_uris: set[str]) -> str:
    review = run["shared_workshop"]
    names = {group["uri"]: group["name"] for group in review["lots"]}
    unit = run["result"]["unit"]
    unit_seconds = review.get("unit_seconds")
    origin = datetime.fromisoformat(review["planning_start"]) if unit_seconds else None
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["lot", "job", "resource", "start", "end", "unit", "start_at", "end_at", "source_uri", "schedule_uri"])
    for row in sorted(run["result"]["schedule"], key=lambda item: (item["resource"], item["start"], item["job"])):
        source = review["jobs"][row["job"]]
        if source["lot_uri"] not in lot_uris:
            continue
        start = lots.projected_time(origin, row["start"], unit_seconds) if origin is not None else None
        end = lots.projected_time(origin, row["end"], unit_seconds) if origin is not None else None
        writer.writerow([names[source["lot_uri"]], source["job"], row["resource"], row["start"], row["end"], unit,
                         start.isoformat() if start else None, end.isoformat() if end else None,
                         source["lot_uri"] + "#" + quote(source["locator"], safe=""),
                         run["uri"] + "#" + quote("job:" + row["job"], safe="")])
    return buffer.getvalue()


def calendar_data(record_id, record=None, lot_uris=None):
    run = record if record is not None else service.load(record_id)
    review = run.get("shared_workshop") or {}
    if not review.get("unit_seconds") or not all(
        (group.get("calendar") or {}).get("shared", {}).get("finish_at") for group in review["lots"]
    ):
        raise KeyError(record_id)
    origin = datetime.fromisoformat(review["planning_start"])
    titles = {group["uri"]: group["name"] for group in review["lots"]}
    references = {
        job: (titles[source["lot_uri"]] + " · " + source["job"],
              source["lot_uri"] + "#" + quote(source["locator"], safe=""))
        for job, source in review["jobs"].items()
    }
    included = {job for job, source in review["jobs"].items() if source["lot_uri"] in lot_uris} if lot_uris is not None else None
    content = lots.calendar_text(record_id, run, origin, review["unit_seconds"], include=included, references=references)
    return {"filename": "shared-workshop.ics", "calendar": content,
            "url": f"/api/records/{record_id}/shared-workshop/calendar.ics"}
