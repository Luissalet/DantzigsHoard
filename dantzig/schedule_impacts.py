"""Explain later completions using only the two recorded schedules and their constraints."""
from pydantic import ValidationError

from .calendars import change_time
from .models import Problem
from .solver import blocked_periods


def schedule_impacts(base: dict, variant: dict) -> dict:
    """Compare old slots with the variant, without making claims about alternative orders."""
    for run in (base, variant):
        result = run["result"]
        if not result.get("verified") or result.get("status") not in {"optimal", "feasible"}:
            return {"status": "unverified", "jobs": []}
    if base["problem"]["unit"] != variant["problem"]["unit"]:
        return {"status": "different_units", "jobs": []}
    try:
        problem = Problem.model_validate(variant["problem"])
    except ValidationError:
        # Older records may predate the current schema. Their original differences still stand.
        return {"status": "unverified", "jobs": []}
    original = {job["id"]: job for job in base["problem"]["jobs"]}
    jobs = {job.id: job for job in problem.jobs}
    before = {row["job"]: row for row in base["result"]["schedule"]}
    after = {row["job"]: row for row in variant["result"]["schedule"]}
    previous = {}
    closures = {}
    impacts = []
    for row in sorted(after.values(), key=lambda item: (item["start"], item["job"])):
        key, resource = row["job"], row["resource"]
        prior = previous.get(resource)
        previous[resource] = row
        old = before.get(key)
        if old is None or row["end"] <= old["end"]:
            continue
        job = jobs[key]
        start = old["start"]
        duration = row["end"] - row["start"]
        growth = duration - (old["end"] - start)
        blockers = []
        if row["start"] > start:
            if job.release > start:
                blockers.append({"kind": "release", "until": job.release})
            if job.fixed_start is not None:
                blockers.append({"kind": "fixed_start", "until": job.fixed_start})
            if old["resource"] == resource:
                if resource not in closures:
                    closures[resource] = blocked_periods(problem, resource, variant["result"]["makespan"])
                for left, right in closures[resource]:
                    # Intersect the actual old slot as well as the new processing time.
                    # A longer job might otherwise hit a closure that was already there.
                    if left < min(old["end"], start + duration) and start < right:
                        blockers.append({"kind": "closure", "resource": resource, "start": left, "until": right})
            for parent in dict.fromkeys(job.after):
                end = after[parent]["end"]
                if end > start:
                    inherited = parent in original[key].get("after", [])
                    blockers.append({"kind": "precedence" if inherited else "new_precedence",
                                     "job": parent, "until": end})
            if prior and old["resource"] == resource:
                parent = prior["job"]
                earlier = before.get(parent)
                gap = change_time(problem, resource, jobs[parent].family, job.family)
                # Only propagate a later finish in an unchanged relative order.
                # With a different sequence this is a bound for that sequence alone.
                if prior["end"] + gap == row["start"] and (gap or parent not in job.after):
                    inherited = (earlier is not None and earlier["resource"] == resource
                                 and earlier["end"] + gap <= start and prior["end"] > earlier["end"])
                    blockers.append({"kind": "resource" if inherited else "sequence",
                                     "job": parent, "resource": resource, "gap": gap, "until": row["start"]})
        direct = growth > 0 or any(b["kind"] in {"release", "fixed_start", "closure", "new_precedence"} for b in blockers)
        inherited = any(b["kind"] in {"precedence", "resource"} for b in blockers)
        cause = "mixed" if direct and inherited else "direct" if direct else "indirect" if inherited else "unattributed"
        bound = max((b["until"] for b in blockers), default=start)
        impacts.append({"job": key, "kind": cause, "blockers": blockers,
                        "base_finish": old["end"], "variant_finish": row["end"],
                        "finish_delta": row["end"] - old["end"], "duration_delta": growth,
                        "resource_changed": old["resource"] != resource,
                        "unexplained_wait": max(0, row["start"] - bound)})
    return {"status": "compared", "unit": problem.unit, "jobs": impacts}
