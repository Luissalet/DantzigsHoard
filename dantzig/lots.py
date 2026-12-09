"""Material requirements and capacity scenarios for workshop lots."""
from decimal import Decimal
import json

from . import service
from .models import LotComparison, LotDraft, Problem


def demand(quantity, count):
    return float(Decimal(str(quantity)) * count)


def working_draft(key: str, request: LotDraft | None = None) -> dict | None:
    plan = service.load(key)
    lot = plan.get("lot") or {}
    if plan["kind"] != "problem" or (lot.get("plan") or {}).get("uri") != plan["uri"]:
        raise KeyError(key)
    with service.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS lot_drafts (
            plan_id TEXT PRIMARY KEY, body TEXT NOT NULL
        )""")
        if request is None:
            row = db.execute("SELECT body FROM lot_drafts WHERE plan_id=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None
        problem = Problem.model_validate({**request.problem, "lot": lot}, context={"editable_lot": True})
        draft = {**request.model_dump(), "problem": problem.model_dump()}
        db.execute("""INSERT INTO lot_drafts(plan_id, body) VALUES(?, ?)
                      ON CONFLICT(plan_id) DO UPDATE SET body=excluded.body""",
                   (key, json.dumps(draft, ensure_ascii=False)))
        return draft


def compare(request: LotComparison) -> dict:
    lot = request.problem.lot
    if lot is None:
        raise ValueError("El plan no tiene una lista de materiales")

    original = request.problem.model_dump()
    missing = {}
    available_by_line = {}
    for part in lot.parts:
        required = demand(part.quantity, lot.quantity)
        available = request.available.get(part.line_id, required)
        available_by_line[part.line_id] = available
        shortfall = Decimal(str(required)) - Decimal(str(available))
        if shortfall > 0:
            missing[part.line_id] = {"line_id": part.line_id, "required": required, "available": available,
                                     "missing": float(shortfall), "unit": part.unit,
                                     "available_at": request.arrival_by_line.get(part.line_id, request.available_at),
                                     "part_ref": part.part_ref.model_dump(exclude_none=True)}

    variant_jobs, affected = [], []
    for job in original["jobs"]:
        lines = dict.fromkeys([job["material_line"], *job["material_lines"]])
        shortages = [missing[line] for line in lines if line in missing]
        if shortages:
            affected.extend({"job": job["id"], **line} for line in shortages)
            release = max(job["release"], *(line["available_at"] for line in shortages))
            job = {**job, "release": release}
        variant_jobs.append(job)

    before = service.run_problem(original, request.seconds)
    after = service.run_problem({**original, "jobs": variant_jobs}, request.seconds)
    baseline, partial = before["result"], after["result"]
    measurable = bool(baseline["schedule"] and partial["schedule"])
    review = {"unit": request.problem.unit, "available_at": request.available_at, "available": available_by_line,
              "arrival_by_line": request.arrival_by_line, "shortages": list(missing.values()), "affected": affected,
              "finish_delta": partial["makespan"] - baseline["makespan"] if measurable else None,
              "tardiness_delta": partial["weighted_tardiness"] - baseline["weighted_tardiness"] if measurable else None}
    left = service.save("run", before)
    right = service.save("run", after)
    return service.compare_runs(left["id"], right["id"], original["name"], lot_review=review)
