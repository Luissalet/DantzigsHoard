"""Compare two saved lots with independent and shared workshop capacity."""
from collections import defaultdict
from math import gcd

from . import handoffs, lots, service
from .models import Problem, SharedWorkshop


def load_preparation(key):
    record = lots.original_plan(key)
    draft = lots.working_draft(key)
    problem = draft["problem"] if draft else {name: value for name, value in record.items()
                                               if name not in ("id", "kind", "uri")}
    if any(not job["durations"] for job in problem["jobs"]):
        raise ValueError(f"{problem['name']}: completa y guarda las duraciones de sus pedidos.")
    options = draft or {}
    booked = handoffs.outgoing_for_plan(key, summary=True)["reserved"]
    missing, _ = lots.material_shortages(Problem.model_validate(problem).lot, {**booked, **options.get("available", {})})
    for line, shortage in missing.items():
        shortage["available_at"] = options.get("arrival_by_line", {}).get(line, options.get("available_at", 0))
    for job in problem["jobs"]:
        job["release"] = max([job["release"], *(row["available_at"] for row in lots.job_shortages(job, missing))])
    for closure in options.get("variant_closures", []):
        problem["unavailability"].setdefault(closure["resource"], []).append(
            {"start": closure["start"], "end": closure["end"]})
    return record["uri"], problem, list(missing.values())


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
    problem["family_change"] *= factor
    if problem["horizon"] is not None:
        problem["horizon"] *= factor
    problem["unit"] = unit


def schedule(first_id: str, request: SharedWorkshop) -> dict:
    if first_id == request.other_id:
        raise ValueError("Elige dos lotes distintos.")
    prepared = [load_preparation(key) for key in (first_id, request.other_id)]
    units = [problem["unit"].strip().casefold() for _, problem, _ in prepared]
    seconds = [lots.UNIT_SECONDS.get(unit) for unit in units]
    if all(seconds):
        common = gcd(*seconds)
        unit = {1: "s", 60: "min", 3600: "h", 86400: "d"}[common]
        factors = [step // common for step in seconds]
    elif units[0] == units[1]:
        unit, factors = prepared[0][1]["unit"], [1, 1]
    else:
        raise ValueError("Los lotes necesitan unidades de tiempo compatibles.")
    combined = {
        "name": request.name or " + ".join(problem["name"] for _, problem, _ in prepared), "unit": unit,
        "resources": list(dict.fromkeys(resource for _, problem, _ in prepared for resource in problem["resources"])),
        "unavailability": defaultdict(list), "recurring_unavailability": defaultdict(list),
        "objective": prepared[0][1]["objective"], "jobs": [],
        "additional_sources": [uri for uri, _, _ in prepared],
    }
    groups, origins = [], {}
    for index, ((uri, problem, shortages), factor) in enumerate(zip(prepared, factors), 1):
        convert_times(problem, factor, unit)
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
                       "shortages": [{**row, "available_at": row["available_at"] * factor} for row in shortages]})
    combined["family_change"] = max(problem["family_change"] for _, problem, _ in prepared)
    run = service.run_problem(combined, request.seconds)
    finish = defaultdict(list)
    for row in run["result"]["schedule"]:
        finish[origins[row["job"]]["lot_uri"]].append(row["end"])
    for group in groups:
        group["shared_finish"] = max(finish[group["uri"]], default=None)
        shared, alone = group["shared_finish"], group["alone_finish"]
        group["delta"] = shared - alone if shared is not None and alone is not None else None
    return service.save("run", {**run, "shared_workshop": {"lots": groups, "jobs": origins}})
